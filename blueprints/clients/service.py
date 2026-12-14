# blueprints/clients/service.py
from __future__ import annotations

from extensions.supabase import get_service_client


CLIENT_FIELD_LABELS = {
    "name": "Nombre",
    "tax_id": "RTN",
    "phone": "Teléfono",
    "email": "Correo electrónico",
    "organization_id": "Organización",
    "is_eventual": "Cliente eventual",
    "street": "Dirección · Calle",
    "city": "Dirección · Ciudad",
    "state": "Dirección · Estado/Depto.",
    "zip": "Dirección · ZIP",
    "country": "Dirección · País",
}


def client_changes(before: dict | None, after: dict | None) -> list[dict]:
    """Devuelve los campos de cliente que realmente cambiaron."""
    before = before or {}
    after = after or {}
    before_address = before.get("billing_address") or {}
    after_address = after.get("billing_address") or {}
    changes: list[dict] = []

    for field, label in CLIENT_FIELD_LABELS.items():
        if field in before_address or field in after_address:
            old_value = before_address.get(field)
            new_value = after_address.get(field)
        else:
            old_value = before.get(field)
            new_value = after.get(field)

        old_value = old_value if old_value not in ("", None) else None
        new_value = new_value if new_value not in ("", None) else None
        if old_value != new_value:
            changes.append({"field": label, "before": old_value, "after": new_value})

    return changes


def list_clients():
    sb = get_service_client()
    res = sb.table("clients").select("*").order("created_at", desc=True).execute()
    return res.data or []


def get_client(client_id: str):
    sb = get_service_client()
    return sb.table("clients").select("*").eq("id", client_id).single().execute().data


def create_client(form: dict):
    address = {
        "street":  (form.get("street")  or "").strip(),
        "city":    (form.get("city")    or "").strip(),
        "state":   (form.get("state")   or "").strip(),
        "zip":     (form.get("zip")     or "").strip(),
        "country": (form.get("country") or "").strip(),
    }
    if not any(address.values()):
        address = None

    email = (form.get("email") or "").strip().lower() or None
    tax_id = (form.get("tax_id") or "").strip() or None

    payload = {
        "name": (form.get("name") or "").strip(),
        "tax_id": tax_id,
        "phone": (form.get("phone") or "").strip(),
        "email": email,
        "billing_address": address,
        "organization_id": (form.get("organization_id") or "").strip(),
        "is_eventual": bool(form.get("is_eventual")),
    }
    sb = get_service_client()
    res = sb.table("clients").insert(payload).execute()
    return (res.data or [None])[0]


def update_client(client_id: str, form: dict):
    address = {
        "street":  (form.get("street")  or "").strip(),
        "city":    (form.get("city")    or "").strip(),
        "state":   (form.get("state")   or "").strip(),
        "zip":     (form.get("zip")     or "").strip(),
        "country": (form.get("country") or "").strip(),
    }
    if not any(address.values()):
        address = None
        
    email = (form.get("email") or "").strip().lower() or None
    tax_id = (form.get("tax_id") or "").strip() or None

    payload = {
        "name": (form.get("name") or "").strip(),
        "tax_id": tax_id,
        "phone": (form.get("phone") or "").strip(),
        "email": email,
        "billing_address": address,
        "organization_id": (form.get("organization_id") or "").strip(),
        "is_eventual": bool(form.get("is_eventual")),
    }
    sb = get_service_client()
    res = sb.table("clients").update(payload).eq("id", client_id).execute()
    return (res.data or [None])[0]


def delete_client(client_id: str):
    sb = get_service_client()
    sb.table("clients").delete().eq("id", client_id).execute()
    return True
