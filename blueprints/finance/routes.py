from __future__ import annotations

from datetime import date

from flask import flash, redirect, render_template, request, session, url_for

from blueprints.finance import bp
from services.audit import log_action
from services.flash_errors import flash_exception
from services.session_user import role_required

from .service import (
    EXPENSE_CATEGORIES,
    INCOME_CATEGORIES,
    PAYMENT_METHODS,
    create_movement,
    delete_movement,
    get_movement,
    list_events_for_select,
    list_movements,
    update_movement,
)

# Roles con acceso al módulo de finanzas (developer siempre pasa).
FINANCE_ROLES = ("admin", "finance")


@bp.get("/")
@role_required(*FINANCE_ROLES)
def finance_list():
    direction = (request.args.get("direction") or "").strip().lower()
    if direction not in ("income", "expense"):
        direction = None
    data = list_movements(direction)
    return render_template(
        "finance/finance_list.html",
        direction=direction,
        income_categories=INCOME_CATEGORIES,
        expense_categories=EXPENSE_CATEGORIES,
        payment_methods=PAYMENT_METHODS,
        events=list_events_for_select(),
        today=date.today().isoformat(),
        **data,
    )


@bp.post("/")
@role_required(*FINANCE_ROLES)
def finance_create():
    try:
        mid = create_movement(request.form, created_by=session.get("user_id"))
        log_action("Finanzas", "Crear", summary="Registró un movimiento.", entity="movimiento", entity_id=mid)
        flash("Movimiento registrado.", "success")
    except Exception as e:
        flash_exception("No se pudo registrar el movimiento", e)
    return redirect(url_for("finance.finance_list"))


@bp.get("/<movement_id>/editar")
@role_required(*FINANCE_ROLES)
def finance_edit_get(movement_id: str):
    try:
        movement = get_movement(movement_id)
    except Exception as e:
        flash_exception("No se pudo abrir el movimiento", e)
        return redirect(url_for("finance.finance_list"))
    return render_template(
        "finance/finance_edit.html",
        movement=movement,
        income_categories=INCOME_CATEGORIES,
        expense_categories=EXPENSE_CATEGORIES,
        payment_methods=PAYMENT_METHODS,
        events=list_events_for_select(),
    )


@bp.post("/<movement_id>/editar")
@role_required(*FINANCE_ROLES)
def finance_edit_post(movement_id: str):
    try:
        update_movement(movement_id, request.form)
        log_action("Finanzas", "Editar", summary="Editó un movimiento.", entity="movimiento", entity_id=movement_id)
        flash("Movimiento actualizado.", "success")
        return redirect(url_for("finance.finance_list"))
    except Exception as e:
        flash_exception("No se pudo actualizar el movimiento", e)
        return redirect(url_for("finance.finance_edit_get", movement_id=movement_id))


@bp.post("/<movement_id>/eliminar")
@role_required(*FINANCE_ROLES)
def finance_delete(movement_id: str):
    try:
        delete_movement(movement_id)
        log_action("Finanzas", "Eliminar", summary="Eliminó un movimiento.", entity="movimiento", entity_id=movement_id)
        flash("Movimiento eliminado.", "success")
    except Exception as e:
        flash_exception("No se pudo eliminar el movimiento", e)
    return redirect(url_for("finance.finance_list"))
