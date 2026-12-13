# blueprints/finance/service.py
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from extensions.supabase import get_service_client

# ==========================
# Constantes
# ==========================
VALID_DIRECTIONS = {"income", "expense"}

# Sugerencias de categorías (campo libre; el usuario puede escribir otras).
INCOME_CATEGORIES = [
    "Cotización / Evento",
    "Anticipo",
    "Alquiler de equipo",
    "Venta",
    "Otro ingreso",
]
EXPENSE_CATEGORIES = [
    "Compra de equipo",
    "Alquiler a terceros",
    "Transporte",
    "Combustible",
    "Viáticos",
    "Servicios (luz, agua, internet)",
    "Mantenimiento",
    "Impuestos",
    "Comisiones",
    "Otro gasto",
]

# Métodos de pago sugeridos (campo libre).
PAYMENT_METHODS = [
    "Efectivo",
    "Transferencia",
    "Cheque",
    "Tarjeta",
    "Depósito",
]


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


def _norm_date(x: Any) -> str:
    """Devuelve YYYY-MM-DD; si viene vacío usa hoy."""
    s = (str(x).strip() if x is not None else "")
    if not s:
        return date.today().isoformat()
    return s[:10]


# ==========================
# Consultas
# ==========================
def _event_names() -> dict[str, str]:
    sb = get_service_client()
    rows = (
        sb.table("events")
        .select("id, name")
        .order("start_at", desc=True)
        .limit(500)
        .execute()
        .data
        or []
    )
    return {e["id"]: (e.get("name") or "—") for e in rows}


def list_events_for_select() -> list[dict]:
    sb = get_service_client()
    rows = (
        sb.table("events")
        .select("id, name")
        .order("start_at", desc=True)
        .limit(500)
        .execute()
        .data
        or []
    )
    return [{"id": e["id"], "name": e.get("name") or "—"} for e in rows]


def list_movements(direction: str | None = None) -> dict:
    """Lista de movimientos (más recientes primero) con totales agregados."""
    sb = get_service_client()
    q = (
        sb.table("finance_movements")
        .select("id, occurred_on, direction, category, description, amount, method, event_id, created_at")
        .order("occurred_on", desc=True)
        .order("created_at", desc=True)
        .limit(1000)
    )
    if direction in VALID_DIRECTIONS:
        q = q.eq("direction", direction)

    rows = q.execute().data or []

    ev_names = _event_names()
    total_income = 0.0
    total_expense = 0.0
    for r in rows:
        r["amount"] = _to_float(r.get("amount"))
        r["event_name"] = ev_names.get(r.get("event_id")) if r.get("event_id") else None
        if r.get("direction") == "income":
            total_income += r["amount"]
        else:
            total_expense += r["amount"]

    return {
        "movements": rows,
        "total_income": round(total_income, 2),
        "total_expense": round(total_expense, 2),
        "balance": round(total_income - total_expense, 2),
    }


def get_movement(movement_id: str) -> dict:
    sb = get_service_client()
    row = (
        sb.table("finance_movements")
        .select("*")
        .eq("id", movement_id)
        .single()
        .execute()
        .data
    )
    if not row:
        raise ValueError("Movimiento no encontrado.")
    row["amount"] = _to_float(row.get("amount"))
    return row


# ==========================
# Escritura
# ==========================
def _build_payload(form) -> dict:
    direction = (form.get("direction") or "").strip().lower()
    if direction not in VALID_DIRECTIONS:
        raise ValueError("El tipo debe ser ingreso o egreso.")

    category = (form.get("category") or "").strip()
    if not category:
        raise ValueError("La categoría es obligatoria.")

    amount = _to_float(form.get("amount"))
    if amount <= 0:
        raise ValueError("El monto debe ser mayor que cero.")

    return {
        "occurred_on": _norm_date(form.get("occurred_on")),
        "direction": direction,
        "category": category,
        "description": _clean(form.get("description")),
        "amount": amount,
        "method": _clean(form.get("method")),
        "event_id": _clean(form.get("event_id")),
    }


def create_movement(form, created_by: str | None = None) -> str:
    sb = get_service_client()
    payload = _build_payload(form)
    payload["created_by"] = created_by or None
    row = sb.table("finance_movements").insert(payload).execute().data
    return row[0]["id"]


def update_movement(movement_id: str, form) -> bool:
    sb = get_service_client()
    payload = _build_payload(form)
    payload["updated_at"] = _now_iso()
    sb.table("finance_movements").update(payload).eq("id", movement_id).execute()
    return True


def delete_movement(movement_id: str) -> bool:
    sb = get_service_client()
    sb.table("finance_movements").delete().eq("id", movement_id).execute()
    return True
