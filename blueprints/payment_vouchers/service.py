# blueprints/payment_vouchers/service.py
"""Boletas de pago: pagos a personas que no emiten factura (p. ej. meseros de
un evento). Cada boleta se imprime para firma y crea un Gasto vinculado."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from werkzeug.datastructures import MultiDict

from extensions.supabase import get_service_client
from utils.dates import local_today

# Categoría con la que las boletas entran en Gastos.
EXPENSE_CATEGORY = "Pago sin factura (boleta)"
DOC_TIPO = "Boleta de pago"

PAYMENT_METHODS = ["Efectivo", "Transferencia", "Cheque", "Depósito"]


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


def fmt_numero(numero: int | None) -> str:
    return f"BP-{int(numero or 0):05d}"


# ==========================
# Selects auxiliares
# ==========================
def list_events_for_select() -> list[dict]:
    sb = get_service_client()
    rows = (
        sb.table("events").select("id, name").order("start_at", desc=True)
        .limit(500).execute().data or []
    )
    return [{"id": e["id"], "name": e.get("name") or "—"} for e in rows]


# ==========================
# Lectura
# ==========================
def list_vouchers(desde: str | None = None, hasta: str | None = None) -> dict:
    sb = get_service_client()
    q = (
        sb.table("payment_vouchers").select("*")
        .order("numero", desc=True).limit(2000)
    )
    if desde:
        q = q.gte("fecha", desde)
    if hasta:
        q = q.lte("fecha", hasta)
    rows = q.execute().data or []

    # Nombres de evento para mostrar.
    ev = {e["id"]: e["name"] for e in list_events_for_select()}
    tot = {"monto": 0.0, "retencion": 0.0, "neto": 0.0, "count": 0}
    for r in rows:
        for k in ("monto", "retencion", "neto"):
            r[k] = _to_float(r.get(k))
        r["numero_fmt"] = fmt_numero(r.get("numero"))
        r["event_name"] = ev.get(r.get("event_id"))
        tot["count"] += 1
        tot["monto"] += r["monto"]
        tot["retencion"] += r["retencion"]
        tot["neto"] += r["neto"]
    for k in ("monto", "retencion", "neto"):
        tot[k] = _r2(tot[k])
    return {"vouchers": rows, "tot": tot}


def get_voucher(voucher_id: str) -> dict:
    sb = get_service_client()
    row = (
        sb.table("payment_vouchers").select("*")
        .eq("id", voucher_id).single().execute().data
    )
    if not row:
        raise ValueError("Boleta no encontrada.")
    for k in ("monto", "retencion", "neto"):
        row[k] = _to_float(row.get(k))
    row["numero_fmt"] = fmt_numero(row.get("numero"))
    return row


# ==========================
# Escritura
# ==========================
def _build_payload(form) -> dict:
    beneficiary_name = _clean(form.get("beneficiary_name"))
    if not beneficiary_name:
        raise ValueError("El nombre del beneficiario es obligatorio.")

    concepto = _clean(form.get("concepto"))
    if not concepto:
        raise ValueError("El concepto del pago es obligatorio.")

    monto = _r2(_to_float(form.get("monto")))
    if monto <= 0:
        raise ValueError("El monto debe ser mayor que cero.")

    retencion = _r2(_to_float(form.get("retencion")))
    if retencion < 0:
        raise ValueError("La retención no puede ser negativa.")
    if retencion > monto:
        raise ValueError("La retención no puede superar el monto.")

    return {
        "fecha": _norm_date(form.get("fecha")),
        "beneficiary_name": beneficiary_name,
        "beneficiary_id": _clean(form.get("beneficiary_id")),
        "concepto": concepto,
        "event_id": _clean(form.get("event_id")),
        "monto": monto,
        "retencion": retencion,
        "neto": _r2(monto - retencion),
        "metodo": _clean(form.get("metodo")),
        "notas": _clean(form.get("notas")),
    }


def _expense_form(payload: dict, numero_fmt: str) -> MultiDict:
    """Traduce una boleta a un formulario de Gasto para reutilizar create/update."""
    return MultiDict({
        "occurred_on": payload["fecha"],
        "supplier_name": payload["beneficiary_name"],
        "supplier_rtn": payload.get("beneficiary_id") or "",
        "doc_tipo": DOC_TIPO,
        "doc_numero": numero_fmt,
        "category": EXPENSE_CATEGORY,
        "description": payload["concepto"],
        "subtotal": f"{payload['monto']:.2f}",
        "isv": "0",
        "ret_isr": f"{payload['retencion']:.2f}",
        "ret_isv": "0",
        "method": payload.get("metodo") or "",
        "feed_finance": "1",
    })


def create_voucher(form, created_by: str | None = None) -> dict:
    from blueprints.expenses.service import create_expense

    sb = get_service_client()
    payload = _build_payload(form)
    payload["created_by"] = created_by or None
    row = sb.table("payment_vouchers").insert(payload).execute().data
    v = row[0] if isinstance(row, list) and row else row
    voucher_id = v["id"]
    numero_fmt = fmt_numero(v.get("numero"))

    # Registrar en Gastos (y, por la casilla, en Finanzas).
    exp = create_expense(_expense_form(payload, numero_fmt), created_by=created_by)
    sb.table("payment_vouchers").update({"expense_id": exp["id"]}).eq("id", voucher_id).execute()

    return {"id": voucher_id, "numero_fmt": numero_fmt, "beneficiary_name": payload["beneficiary_name"]}


def update_voucher(voucher_id: str, form, created_by: str | None = None) -> dict:
    from blueprints.expenses.service import create_expense, update_expense

    sb = get_service_client()
    current = get_voucher(voucher_id)
    payload = _build_payload(form)
    payload["updated_at"] = _now_iso()
    sb.table("payment_vouchers").update(payload).eq("id", voucher_id).execute()

    numero_fmt = fmt_numero(current.get("numero"))
    exp_form = _expense_form(payload, numero_fmt)
    expense_id = current.get("expense_id")
    if expense_id:
        try:
            update_expense(expense_id, exp_form, created_by=created_by)
        except Exception:
            # El gasto vinculado ya no existe: recrear.
            exp = create_expense(exp_form, created_by=created_by)
            sb.table("payment_vouchers").update({"expense_id": exp["id"]}).eq("id", voucher_id).execute()
    else:
        exp = create_expense(exp_form, created_by=created_by)
        sb.table("payment_vouchers").update({"expense_id": exp["id"]}).eq("id", voucher_id).execute()

    return {"id": voucher_id, "numero_fmt": numero_fmt, "beneficiary_name": payload["beneficiary_name"]}


def delete_voucher(voucher_id: str) -> dict:
    from blueprints.expenses.service import delete_expense

    sb = get_service_client()
    v = get_voucher(voucher_id)
    # Borrar el gasto vinculado (arrastra su egreso en Finanzas y comprobantes).
    if v.get("expense_id"):
        try:
            delete_expense(v["expense_id"])
        except Exception:
            pass
    sb.table("payment_vouchers").delete().eq("id", voucher_id).execute()
    return {"id": voucher_id, "numero_fmt": fmt_numero(v.get("numero")), "beneficiary_name": v.get("beneficiary_name")}
