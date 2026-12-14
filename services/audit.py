# services/audit.py
"""Bitácora de auditoría: registro central de acciones de los usuarios."""
from __future__ import annotations

from typing import Any

from extensions.supabase import get_service_client

# Catálogos para los filtros (se combinan con lo que exista en la BD).
MODULES = [
    "Acceso", "Facturación", "Finanzas", "Cotizaciones",
    "Clientes", "Contactos", "Eventos", "Productos",
    "Proveedores", "Planilla", "Usuarios",
]
ACTIONS = [
    "Iniciar sesión", "Crear", "Editar", "Eliminar",
    "Emitir factura", "Anular", "Cambiar estado", "Duplicar",
    "Importar", "Restaurar", "Configurar",
]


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

        payload = {
            "user_id": session.get("user_id") or None,
            "user_name": session.get("user_name") or "—",
            "user_role": session.get("user_role") or None,
            "module": module,
            "action": action,
            "entity": entity,
            "entity_id": str(entity_id) if entity_id else None,
            "summary": summary,
            "details": details,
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
        "id, created_at, user_name, user_role, module, action, entity, entity_id, summary"
    ).order("created_at", desc=True).limit(limit)

    if desde:
        q = q.gte("created_at", f"{desde}T00:00:00")
    if hasta:
        q = q.lte("created_at", f"{hasta}T23:59:59")
    if user_id:
        q = q.eq("user_id", user_id)
    if module:
        q = q.eq("module", module)
    if action:
        q = q.eq("action", action)

    return q.execute().data or []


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
