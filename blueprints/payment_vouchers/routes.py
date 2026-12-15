from __future__ import annotations

from flask import flash, redirect, render_template, request, session, url_for

from blueprints.payment_vouchers import bp
from services.audit import log_action
from services.flash_errors import flash_exception
from services.session_user import role_required
from utils.dates import local_today
from utils.num_letras import numero_a_letras

from .service import (
    PAYMENT_METHODS,
    create_voucher,
    delete_voucher,
    get_voucher,
    list_events_for_select,
    list_vouchers,
    update_voucher,
)

# Roles con acceso (developer siempre pasa).
VOUCHER_ROLES = ("admin", "finance")


@bp.get("/")
@role_required(*VOUCHER_ROLES)
def vouchers_list():
    desde = (request.args.get("desde") or "").strip() or None
    hasta = (request.args.get("hasta") or "").strip() or None
    data = list_vouchers(desde, hasta)
    return render_template(
        "payment_vouchers/vouchers_list.html",
        f_desde=desde, f_hasta=hasta, **data,
    )


def _form_ctx(voucher: dict | None):
    return {
        "voucher": voucher or {},
        "events": list_events_for_select(),
        "payment_methods": PAYMENT_METHODS,
        "today": local_today().isoformat(),
    }


@bp.get("/nueva")
@role_required(*VOUCHER_ROLES)
def voucher_new_get():
    return render_template("payment_vouchers/voucher_edit.html", is_new=True, **_form_ctx(None))


@bp.post("/nueva")
@role_required(*VOUCHER_ROLES)
def voucher_new_post():
    try:
        out = create_voucher(request.form, created_by=session.get("user_id"))
        log_action(
            "Boletas", "Crear",
            summary=f"Emitió la boleta {out.get('numero_fmt')} a {out.get('beneficiary_name')}.",
            entity="boleta", entity_id=out.get("id"),
        )
        flash(f"Boleta {out.get('numero_fmt')} registrada.", "success")
        return redirect(url_for("payment_vouchers.voucher_print", voucher_id=out["id"]))
    except Exception as e:
        flash_exception("No se pudo registrar la boleta", e)
        return redirect(url_for("payment_vouchers.voucher_new_get"))


@bp.get("/<voucher_id>/editar")
@role_required(*VOUCHER_ROLES)
def voucher_edit_get(voucher_id: str):
    try:
        voucher = get_voucher(voucher_id)
    except Exception as e:
        flash_exception("No se pudo abrir la boleta", e)
        return redirect(url_for("payment_vouchers.vouchers_list"))
    return render_template("payment_vouchers/voucher_edit.html", is_new=False, **_form_ctx(voucher))


@bp.post("/<voucher_id>/editar")
@role_required(*VOUCHER_ROLES)
def voucher_edit_post(voucher_id: str):
    try:
        out = update_voucher(voucher_id, request.form, created_by=session.get("user_id"))
        log_action(
            "Boletas", "Editar",
            summary=f"Editó la boleta {out.get('numero_fmt')} de {out.get('beneficiary_name')}.",
            entity="boleta", entity_id=voucher_id,
        )
        flash("Boleta actualizada.", "success")
        return redirect(url_for("payment_vouchers.vouchers_list"))
    except Exception as e:
        flash_exception("No se pudo actualizar la boleta", e)
        return redirect(url_for("payment_vouchers.voucher_edit_get", voucher_id=voucher_id))


@bp.post("/<voucher_id>/eliminar")
@role_required(*VOUCHER_ROLES)
def voucher_delete(voucher_id: str):
    try:
        out = delete_voucher(voucher_id)
        log_action(
            "Boletas", "Eliminar",
            summary=f"Eliminó la boleta {out.get('numero_fmt')} de {out.get('beneficiary_name')}.",
            entity="boleta", entity_id=voucher_id,
        )
        flash("Boleta eliminada.", "success")
    except Exception as e:
        flash_exception("No se pudo eliminar la boleta", e)
    return redirect(url_for("payment_vouchers.vouchers_list"))


@bp.get("/<voucher_id>/imprimir")
@role_required(*VOUCHER_ROLES)
def voucher_print(voucher_id: str):
    from blueprints.invoicing.service import get_emisor
    try:
        voucher = get_voucher(voucher_id)
    except Exception as e:
        flash_exception("No se pudo abrir la boleta", e)
        return redirect(url_for("payment_vouchers.vouchers_list"))
    ev = {e["id"]: e["name"] for e in list_events_for_select()}
    voucher["event_name"] = ev.get(voucher.get("event_id"))
    return render_template(
        "payment_vouchers/voucher_print.html",
        v=voucher,
        emisor=get_emisor(),
        neto_letras=numero_a_letras(voucher.get("neto") or 0),
    )
