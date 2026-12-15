# blueprints/expenses/service.py
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Any

from werkzeug.utils import secure_filename

from extensions.supabase import get_service_client
from utils.dates import local_today

# ==========================
# Comprobantes (Supabase Storage)
# ==========================
BUCKET = "comprobantes"
MAX_FILES = 10
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_EXT = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic",
    ".pdf", ".doc", ".docx",
}

# ==========================
# Constantes
# ==========================
DOC_TYPES = [
    "Factura",
    "Factura (proveedor)",
    "Recibo",
    "Comprobante",
    "Importación",
    "Otro",
]

# Sugerencias de categorías de gasto (campo libre).
CATEGORIES = [
    "Compra de equipo",
    "Alquiler a terceros",
    "Transporte",
    "Combustible",
    "Viáticos",
    "Servicios (luz, agua, internet)",
    "Mantenimiento",
    "Honorarios profesionales",
    "Impuestos",
    "Comisiones",
    "Otro gasto",
]

PAYMENT_METHODS = [
    "Efectivo",
    "Transferencia",
    "Cheque",
    "Tarjeta",
    "Depósito",
]

# Tasas de ISV sugeridas para el cálculo en el formulario (el monto es editable).
ISV_RATES = {"exento": 0.0, "15": 0.15, "18": 0.18}


# ==========================
# Helpers
# ==========================
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_float(x: Any, default: float = 0.0) -> float:
    try:
        return float(str(x).replace(",", "").strip())
    except Exception:
        return default


def _clean(x: Any) -> str | None:
    s = (str(x).strip() if x is not None else "")
    return s or None


def _r2(x: float) -> float:
    return round(float(x or 0), 2)


def _norm_date(x: Any) -> str:
    s = (str(x).strip() if x is not None else "")
    return s or local_today().isoformat()


def _truthy(x: Any) -> bool:
    return str(x).strip().lower() in ("1", "true", "on", "yes", "sí", "si")


# ==========================
# Selects auxiliares
# ==========================
def list_suppliers_for_select() -> list[dict]:
    sb = get_service_client()
    rows = (
        sb.table("suppliers")
        .select("id, name, tax_id, active")
        .order("name")
        .limit(2000)
        .execute()
        .data
        or []
    )
    return [
        {"id": r["id"], "name": r.get("name") or "—", "tax_id": r.get("tax_id") or ""}
        for r in rows
        if r.get("active", True)
    ]


# ==========================
# Lectura
# ==========================
def list_expenses(
    category: str | None = None,
    supplier_id: str | None = None,
    desde: str | None = None,
    hasta: str | None = None,
) -> dict:
    sb = get_service_client()
    q = (
        sb.table("expenses")
        .select("*")
        .order("occurred_on", desc=True)
        .order("created_at", desc=True)
        .limit(2000)
    )
    if category:
        q = q.eq("category", category)
    if supplier_id:
        q = q.eq("supplier_id", supplier_id)
    if desde:
        q = q.gte("occurred_on", desde)
    if hasta:
        q = q.lte("occurred_on", hasta)
    rows = q.execute().data or []

    tot = {"total": 0.0, "isv": 0.0, "retenciones": 0.0, "neto": 0.0, "count": 0}
    for r in rows:
        for k in ("subtotal", "isv", "total", "ret_isr", "ret_isv", "total_pagado"):
            r[k] = _to_float(r.get(k))
        r["retenciones"] = _r2(r["ret_isr"] + r["ret_isv"])
        tot["count"] += 1
        tot["total"] += r["total"]
        tot["isv"] += r["isv"]
        tot["retenciones"] += r["retenciones"]
        tot["neto"] += r["total_pagado"]
    for k in ("total", "isv", "retenciones", "neto"):
        tot[k] = _r2(tot[k])
    return {"expenses": rows, "tot": tot}


def get_expense(expense_id: str) -> dict:
    sb = get_service_client()
    row = (
        sb.table("expenses")
        .select("*")
        .eq("id", expense_id)
        .single()
        .execute()
        .data
    )
    if not row:
        raise ValueError("Gasto no encontrado.")
    for k in ("subtotal", "isv", "total", "ret_isr", "ret_isv", "total_pagado"):
        row[k] = _to_float(row.get(k))
    return row


# ==========================
# Escritura
# ==========================
def _supplier_snapshot(supplier_id: str | None) -> dict:
    if not supplier_id:
        return {}
    sb = get_service_client()
    s = (
        sb.table("suppliers")
        .select("name, tax_id")
        .eq("id", supplier_id)
        .single()
        .execute()
        .data
    )
    if not s:
        return {}
    return {"name": s.get("name") or "", "rtn": s.get("tax_id") or ""}


def _build_payload(form) -> dict:
    supplier_id = _clean(form.get("supplier_id"))
    snap = _supplier_snapshot(supplier_id) if supplier_id else {}

    # El nombre del proveedor puede venir del select o escribirse a mano.
    supplier_name = _clean(form.get("supplier_name")) or snap.get("name")
    if not supplier_name:
        raise ValueError("El proveedor es obligatorio.")
    supplier_rtn = _clean(form.get("supplier_rtn")) or snap.get("rtn")

    category = (form.get("category") or "").strip()
    if not category:
        raise ValueError("La categoría es obligatoria.")

    subtotal = _r2(_to_float(form.get("subtotal")))
    isv = _r2(_to_float(form.get("isv")))
    ret_isr = _r2(_to_float(form.get("ret_isr")))
    ret_isv = _r2(_to_float(form.get("ret_isv")))

    if subtotal < 0 or isv < 0 or ret_isr < 0 or ret_isv < 0:
        raise ValueError("Los montos no pueden ser negativos.")

    total = _r2(subtotal + isv)
    if total <= 0:
        raise ValueError("El total del gasto debe ser mayor que cero.")

    retenciones = _r2(ret_isr + ret_isv)
    if retenciones > total:
        raise ValueError("Las retenciones no pueden superar el total del documento.")

    total_pagado = _r2(total - retenciones)

    return {
        "occurred_on": _norm_date(form.get("occurred_on")),
        "supplier_id": supplier_id,
        "supplier_name": supplier_name,
        "supplier_rtn": supplier_rtn,
        "doc_tipo": _clean(form.get("doc_tipo")) or "Factura",
        "doc_numero": _clean(form.get("doc_numero")),
        "category": category,
        "description": _clean(form.get("description")),
        "subtotal": subtotal,
        "isv": isv,
        "total": total,
        "ret_isr": ret_isr,
        "ret_isv": ret_isv,
        "total_pagado": total_pagado,
        "method": _clean(form.get("method")),
        "notas": _clean(form.get("notas")),
    }


def _finance_payload_from_expense(exp: dict, created_by: str | None) -> dict:
    """Egreso de Finanzas equivalente a un gasto (neto efectivamente pagado)."""
    doc = (exp.get("doc_numero") or "").strip()
    desc = f"Gasto: {exp.get('supplier_name') or ''}".strip()
    if doc:
        desc = f"{desc} ({exp.get('doc_tipo') or 'Doc'} {doc})"
    return {
        "occurred_on": exp["occurred_on"],
        "direction": "expense",
        "category": exp["category"],
        "description": desc or None,
        "amount": exp["total_pagado"],
        "method": exp.get("method"),
        "event_id": None,
        "created_by": created_by or None,
    }


def _get_linked_movement_id(sb, expense_id: str) -> str | None:
    rows = (
        sb.table("finance_movements")
        .select("id")
        .eq("expense_id", expense_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    return rows[0]["id"] if rows else None


def _sync_finance_movement(sb, expense_id: str, payload: dict, feed: bool, created_by: str | None) -> None:
    """Mantiene (crea / actualiza / elimina) el egreso de Finanzas vinculado al gasto."""
    linked_id = _get_linked_movement_id(sb, expense_id)
    if feed:
        mov = _finance_payload_from_expense({**payload, "id": expense_id}, created_by)
        if linked_id:
            mov["updated_at"] = _now_iso()
            sb.table("finance_movements").update(mov).eq("id", linked_id).execute()
        else:
            mov["expense_id"] = expense_id
            sb.table("finance_movements").insert(mov).execute()
    elif linked_id:
        sb.table("finance_movements").delete().eq("id", linked_id).execute()


def create_expense(form, created_by: str | None = None) -> dict:
    sb = get_service_client()
    payload = _build_payload(form)
    payload["created_by"] = created_by or None
    row = sb.table("expenses").insert(payload).execute().data
    exp = row[0] if isinstance(row, list) and row else row
    expense_id = exp["id"]

    if _truthy(form.get("feed_finance")):
        _sync_finance_movement(sb, expense_id, {**payload, "id": expense_id}, True, created_by)

    return {"id": expense_id, "supplier_name": payload["supplier_name"], "total": payload["total"]}


def update_expense(expense_id: str, form, created_by: str | None = None) -> dict:
    sb = get_service_client()
    # Confirma que existe (lanza si no).
    get_expense(expense_id)
    payload = _build_payload(form)
    payload["updated_at"] = _now_iso()
    sb.table("expenses").update(payload).eq("id", expense_id).execute()

    _sync_finance_movement(
        sb, expense_id, {**payload, "id": expense_id}, _truthy(form.get("feed_finance")), created_by
    )
    return {"id": expense_id, "supplier_name": payload["supplier_name"], "total": payload["total"]}


def delete_expense(expense_id: str) -> dict:
    sb = get_service_client()
    exp = get_expense(expense_id)
    # Borrar primero los archivos de Storage (las filas se van por cascade, los
    # objetos del bucket no, así que hay que quitarlos a mano).
    try:
        atts = (
            sb.table("expense_attachments").select("storage_path")
            .eq("expense_id", expense_id).execute().data or []
        )
        paths = [a["storage_path"] for a in atts if a.get("storage_path")]
        if paths:
            sb.storage.from_(BUCKET).remove(paths)
    except Exception:
        pass
    # El egreso vinculado en Finanzas se elimina en cascada (FK on delete cascade).
    sb.table("expenses").delete().eq("id", expense_id).execute()
    return {"id": expense_id, "supplier_name": exp.get("supplier_name")}


# ==========================
# Comprobantes: subir / listar / borrar
# ==========================
def _signed_url(sb, path: str, expires_in: int = 3600) -> str | None:
    try:
        res = sb.storage.from_(BUCKET).create_signed_url(path, expires_in)
        return res.get("signedURL") or res.get("signedUrl") or res.get("signed_url")
    except Exception:
        return None


def list_attachments(expense_id: str) -> list[dict]:
    sb = get_service_client()
    rows = (
        sb.table("expense_attachments")
        .select("*")
        .eq("expense_id", expense_id)
        .order("created_at")
        .execute()
        .data
        or []
    )
    for r in rows:
        r["url"] = _signed_url(sb, r["storage_path"])
        r["is_image"] = (r.get("content_type") or "").startswith("image/")
        r["size_kb"] = round((r.get("size_bytes") or 0) / 1024, 1)
    return rows


def count_attachments(expense_id: str) -> int:
    sb = get_service_client()
    res = (
        sb.table("expense_attachments")
        .select("id", count="exact")
        .eq("expense_id", expense_id)
        .execute()
    )
    return res.count or 0


def save_attachments(expense_id: str, files, uploaded_by: str | None = None) -> int:
    """Sube comprobantes (FileStorage de Werkzeug) al bucket y guarda sus metadatos.
    Valida cantidad (≤10 por gasto), tamaño (≤10 MB) y extensión."""
    sb = get_service_client()
    current = count_attachments(expense_id)
    saved = 0

    for fs in files or []:
        if not fs or not getattr(fs, "filename", ""):
            continue
        filename = fs.filename
        ext = os.path.splitext(filename)[1].lower()
        if ext not in ALLOWED_EXT:
            raise ValueError(f"Tipo de archivo no permitido: «{filename}». Usá imagen, PDF o Word.")

        data = fs.read()
        if not data:
            continue
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"«{filename}» supera el límite de 10 MB.")
        if current + saved >= MAX_FILES:
            raise ValueError("Máximo 10 comprobantes por gasto.")

        content_type = getattr(fs, "mimetype", None) or "application/octet-stream"
        safe = secure_filename(filename) or f"archivo{ext}"
        path = f"{expense_id}/{uuid.uuid4().hex}_{safe}"

        sb.storage.from_(BUCKET).upload(
            path, data, {"content-type": content_type, "upsert": "false"}
        )
        sb.table("expense_attachments").insert({
            "expense_id": expense_id,
            "storage_path": path,
            "filename": filename,
            "content_type": content_type,
            "size_bytes": len(data),
            "uploaded_by": uploaded_by or None,
        }).execute()
        saved += 1

    return saved


def delete_attachment(attachment_id: str) -> str | None:
    """Borra un comprobante (del bucket y de la tabla). Devuelve el expense_id."""
    sb = get_service_client()
    row = (
        sb.table("expense_attachments").select("*")
        .eq("id", attachment_id).single().execute().data
    )
    if not row:
        return None
    try:
        sb.storage.from_(BUCKET).remove([row["storage_path"]])
    except Exception:
        pass
    sb.table("expense_attachments").delete().eq("id", attachment_id).execute()
    return row.get("expense_id")
