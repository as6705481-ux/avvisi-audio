from __future__ import annotations

from flask import flash, redirect, render_template, request, session, url_for

from blueprints.expenses import bp
from services.audit import log_action
from services.flash_errors import flash_exception
from services.session_user import role_required
from utils.dates import local_today

from .service import (
    CATEGORIES,
    DOC_TYPES,
    ISV_RATES,
    MAX_FILES,
    PAYMENT_METHODS,
    create_expense,
    delete_attachment,
    delete_expense,
    get_expense,
    list_attachments,
    list_expenses,
    list_suppliers_for_select,
    save_attachments,
    update_expense,
)

# Roles con acceso al módulo de gastos (developer siempre pasa).
EXPENSE_ROLES = ("admin", "finance")


def _filters():
    category = (request.args.get("category") or "").strip() or None
    supplier_id = (request.args.get("supplier_id") or "").strip() or None
    desde = (request.args.get("desde") or "").strip() or None
    hasta = (request.args.get("hasta") or "").strip() or None
    return category, supplier_id, desde, hasta


@bp.get("/")
@role_required(*EXPENSE_ROLES)
def expenses_list():
    category, supplier_id, desde, hasta = _filters()
    data = list_expenses(category, supplier_id, desde, hasta)
    return render_template(
        "expenses/expenses_list.html",
        categories=CATEGORIES,
        suppliers=list_suppliers_for_select(),
        f_category=category,
        f_supplier=supplier_id,
        f_desde=desde,
        f_hasta=hasta,
        **data,
    )


def _form_ctx(expense: dict | None, attachments=None):
    return {
        "expense": expense or {},
        "attachments": attachments or [],
        "max_files": MAX_FILES,
        "suppliers": list_suppliers_for_select(),
        "categories": CATEGORIES,
        "doc_types": DOC_TYPES,
        "payment_methods": PAYMENT_METHODS,
        "isv_rates": ISV_RATES,
        "today": local_today().isoformat(),
    }


@bp.get("/nuevo")
@role_required(*EXPENSE_ROLES)
def expense_new_get():
    return render_template("expenses/expense_edit.html", is_new=True, **_form_ctx(None))


@bp.post("/nuevo")
@role_required(*EXPENSE_ROLES)
def expense_new_post():
    try:
        out = create_expense(request.form, created_by=session.get("user_id"))
        log_action(
            "Gastos", "Crear",
            summary=f"Registró un gasto de {out.get('supplier_name')} por L {out.get('total'):,.2f}.",
            entity="gasto", entity_id=out.get("id"),
        )
        _try_save_comprobantes(out.get("id"))
        flash("Gasto registrado.", "success")
        return redirect(url_for("expenses.expenses_list"))
    except Exception as e:
        flash_exception("No se pudo registrar el gasto", e)
        return redirect(url_for("expenses.expense_new_get"))


def _try_save_comprobantes(expense_id: str | None) -> None:
    """Sube los comprobantes del formulario. Nunca tumba el guardado del gasto:
    si algún archivo falla, lo avisa pero el gasto ya quedó registrado."""
    if not expense_id:
        return
    files = request.files.getlist("comprobantes")
    if not files or all(not (f and f.filename) for f in files):
        return
    try:
        n = save_attachments(expense_id, files, uploaded_by=session.get("user_id"))
        if n:
            log_action(
                "Gastos", "Editar",
                summary=f"Adjuntó {n} comprobante(s) al gasto.",
                entity="gasto", entity_id=expense_id,
            )
    except Exception as e:
        flash_exception("El gasto se guardó, pero algún comprobante no se pudo subir", e)


@bp.get("/<expense_id>/editar")
@role_required(*EXPENSE_ROLES)
def expense_edit_get(expense_id: str):
    try:
        expense = get_expense(expense_id)
    except Exception as e:
        flash_exception("No se pudo abrir el gasto", e)
        return redirect(url_for("expenses.expenses_list"))
    # ¿Tiene egreso vinculado en Finanzas? Para marcar la casilla por defecto.
    from extensions.supabase import get_service_client
    linked = (
        get_service_client().table("finance_movements")
        .select("id").eq("expense_id", expense_id).limit(1).execute().data
    )
    expense["_feeds_finance"] = bool(linked)
    return render_template(
        "expenses/expense_edit.html", is_new=False,
        **_form_ctx(expense, attachments=list_attachments(expense_id)),
    )


@bp.post("/<expense_id>/editar")
@role_required(*EXPENSE_ROLES)
def expense_edit_post(expense_id: str):
    try:
        out = update_expense(expense_id, request.form, created_by=session.get("user_id"))
        log_action(
            "Gastos", "Editar",
            summary=f"Editó el gasto de {out.get('supplier_name')} (L {out.get('total'):,.2f}).",
            entity="gasto", entity_id=expense_id,
        )
        _try_save_comprobantes(expense_id)
        flash("Gasto actualizado.", "success")
        return redirect(url_for("expenses.expenses_list"))
    except Exception as e:
        flash_exception("No se pudo actualizar el gasto", e)
        return redirect(url_for("expenses.expense_edit_get", expense_id=expense_id))


@bp.post("/<expense_id>/comprobantes/<attachment_id>/eliminar")
@role_required(*EXPENSE_ROLES)
def attachment_delete(expense_id: str, attachment_id: str):
    try:
        delete_attachment(attachment_id)
        log_action(
            "Gastos", "Editar",
            summary="Eliminó un comprobante del gasto.",
            entity="gasto", entity_id=expense_id,
        )
        flash("Comprobante eliminado.", "success")
    except Exception as e:
        flash_exception("No se pudo eliminar el comprobante", e)
    return redirect(url_for("expenses.expense_edit_get", expense_id=expense_id))


@bp.post("/<expense_id>/eliminar")
@role_required(*EXPENSE_ROLES)
def expense_delete(expense_id: str):
    try:
        out = delete_expense(expense_id)
        log_action(
            "Gastos", "Eliminar",
            summary=f"Eliminó el gasto de {out.get('supplier_name')}.",
            entity="gasto", entity_id=expense_id,
        )
        flash("Gasto eliminado.", "success")
    except Exception as e:
        flash_exception("No se pudo eliminar el gasto", e)
    return redirect(url_for("expenses.expenses_list"))
