# services/audit.py
"""Bitácora de auditoría: registro central de acciones de los usuarios."""
from __future__ import annotations

from datetime import datetime, timedelta
from ipaddress import ip_address
from typing import Any

import pytz

from config import Settings
from extensions.supabase import get_service_client
from utils.dates import tzinfo

# Catálogos para los filtros (se combinan con lo que exista en la BD).
MODULES = [
    "Acceso", "Facturación", "Finanzas", "Gastos", "Boletas", "Cotizaciones",
    "Clientes", "Contactos", "Eventos", "Productos",
    "Proveedores", "Planilla", "Usuarios",
]
ACTIONS = [
    "Iniciar sesión", "Crear", "Editar", "Eliminar",
    "Emitir factura", "Anular", "Cambiar estado", "Duplicar",
    "Importar", "Restaurar", "Configurar",
]

_AUDIT_TZ = tzinfo(Settings().tz_default)


def _local_day_start_utc(value: str, day_offset: int = 0) -> str:
    """Convierte el inicio de un dia local a su instante equivalente en UTC."""
    local_day = datetime.strptime(value, "%Y-%m-%d") + timedelta(days=day_offset)
    return _AUDIT_TZ.localize(local_day).astimezone(pytz.UTC).isoformat()


def _request_ip() -> str | None:
    """Obtiene una IP valida del cliente durante una peticion HTTP."""
    try:
        from flask import has_request_context, request

        if not has_request_context():
            return None

        candidates: list[str] = []
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            candidates.extend(part.strip() for part in forwarded.split(","))
        if request.remote_addr:
            candidates.append(request.remote_addr.strip())

        for candidate in candidates:
            try:
                return str(ip_address(candidate))
            except ValueError:
                continue
    except Exception:
        pass
    return None


def log_action(
    module: str,
    action: str,
    summary: str | None = None,
    entity: str | None = None,
    entity_id: str | None = None,
    details: dict | None = None,
) -> None:
    """Registra una acción en la bitácora. Nunca interrumpe la petición si falla."""
    try:
        from flask import session

        audit_details = dict(details or {})
        audit_details["ip_address"] = _request_ip()

        payload = {
            "user_id": session.get("user_id") or None,
            "user_name": session.get("user_name") or "—",
            "user_role": session.get("user_role") or None,
            "module": module,
            "action": action,
            "entity": entity,
            "entity_id": str(entity_id) if entity_id else None,
            "summary": summary,
            "details": audit_details,
        }
        get_service_client().table("audit_log").insert(payload).execute()
    except Exception:
        # La auditoría no debe romper la operación principal.
        pass


def list_audit(
    desde: str | None = None,
    hasta: str | None = None,
    user_id: str | None = None,
    module: str | None = None,
    action: str | None = None,
    limit: int = 2000,
) -> list[dict]:
    sb = get_service_client()
    q = sb.table("audit_log").select(
        "id, created_at, user_name, user_role, module, action, entity, entity_id, summary, details"
    ).order("created_at", desc=True).limit(limit)

    if desde:
        q = q.gte("created_at", _local_day_start_utc(desde))
    if hasta:
        q = q.lt("created_at", _local_day_start_utc(hasta, day_offset=1))
    if user_id:
        q = q.eq("user_id", user_id)
    if module:
        q = q.eq("module", module)
    if action:
        q = q.eq("action", action)

    rows = q.execute().data or []
    for row in rows:
        details = row.get("details")
        row["ip_address"] = details.get("ip_address") if isinstance(details, dict) else None
    return rows


def audit_users() -> list[dict]:
    """Usuarios que aparecen en la bitácora (para el filtro)."""
    sb = get_service_client()
    rows = (
        sb.table("audit_log")
        .select("user_id, user_name")
        .not_.is_("user_id", "null")
        .limit(5000)
        .execute()
        .data
        or []
    )
    seen: dict[str, str] = {}
    for r in rows:
        uid = r.get("user_id")
        if uid and uid not in seen:
            seen[uid] = r.get("user_name") or "—"
    return sorted(
        [{"id": k, "name": v} for k, v in seen.items()],
        key=lambda u: u["name"].lower(),
    )
