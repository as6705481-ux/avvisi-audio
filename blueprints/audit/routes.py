from __future__ import annotations

from datetime import datetime, timedelta

from flask import render_template, request

from blueprints.audit import bp
from config import Settings
from services.audit import ACTIONS, MODULES, audit_users, list_audit
from services.session_user import role_required
from utils.dates import tzinfo


def _filters():
    hoy = datetime.now(tzinfo(Settings().tz_default)).date()
    desde = (request.args.get("desde") or "").strip() or (hoy - timedelta(days=30)).isoformat()
    hasta = (request.args.get("hasta") or "").strip() or hoy.isoformat()
    user_id = (request.args.get("user_id") or "").strip() or None
    module = (request.args.get("module") or "").strip() or None
    action = (request.args.get("action") or "").strip() or None
    return desde, hasta, user_id, module, action


@bp.get("/")
@role_required("admin")
def audit_list():
    desde, hasta, user_id, module, action = _filters()
    rows = list_audit(desde, hasta, user_id, module, action)
    return render_template(
        "audit/audit_log.html",
        rows=rows,
        desde=desde, hasta=hasta,
        sel_user=user_id, sel_module=module, sel_action=action,
        users=audit_users(), modules=MODULES, actions=ACTIONS,
    )


@bp.get("/imprimir")
@role_required("admin")
def audit_print():
    desde, hasta, user_id, module, action = _filters()
    rows = list_audit(desde, hasta, user_id, module, action)
    # Nombre del usuario filtrado (para el encabezado del reporte)
    user_name = None
    if user_id:
        user_name = next((u["name"] for u in audit_users() if u["id"] == user_id), None)
    return render_template(
        "audit/audit_log_print.html",
        rows=rows, desde=desde, hasta=hasta,
        sel_module=module, sel_action=action, sel_user_name=user_name,
    )
