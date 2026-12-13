from __future__ import annotations

from datetime import date

from flask import flash, redirect, render_template, request, session, url_for

from blueprints.invoicing import bp
from services.flash_errors import flash_exception
from services.session_user import role_required

from .service import (
    anular_invoice,
    create_invoice,
    get_active_cai,
    get_emisor,
    get_invoice,
    list_cais,
    list_clients_for_select,
    list_invoices,
    prefill_from_quote,
    preview_invoice,
    update_emisor,
)

# Roles con acceso a facturación (developer siempre pasa).
INVOICE_ROLES = ("admin", "finance")


@bp.get("/")
@role_required(*INVOICE_ROLES)
def invoices_list():
    estado = (request.args.get("estado") or "").strip().lower()
    if estado not in ("emitida", "anulada"):
        estado = None
    data = list_invoices(estado)
    return render_template(
        "invoicing/invoices_list.html",
        estado=estado,
        active_cai=get_active_cai(),
        **data,
    )


@bp.get("/nueva")
@role_required(*INVOICE_ROLES)
def invoice_new_get():
    active_cai = get_active_cai()
    prefill = {"client_id": None, "cliente": {}, "lineas": [], "quote_number": None}
    quotation_id = (request.args.get("quote") or "").strip() or None
    if quotation_id:
        try:
            prefill = prefill_from_quote(quotation_id)
        except Exception as e:
            flash_exception("No se pudo precargar la cotización", e)
            quotation_id = None
    return render_template(
        "invoicing/invoice_new.html",
        active_cai=active_cai,
        emisor=get_emisor(),
        clients=list_clients_for_select(),
        prefill=prefill,
        quotation_id=quotation_id,
        today=date.today().isoformat(),
    )


@bp.post("/preview")
@role_required(*INVOICE_ROLES)
def invoice_preview_post():
    try:
        data = preview_invoice(request.form)
    except Exception as e:
        flash_exception("No se pudo generar la vista previa", e)
        return redirect(url_for("invoicing.invoice_new_get"))
    return render_template(
        "invoicing/invoice_preview.html",
        inv=data["inv"],
        raw=data["raw"],
    )


@bp.post("/nueva")
@role_required(*INVOICE_ROLES)
def invoice_new_post():
    try:
        out = create_invoice(request.form, created_by=session.get("user_id"))
        flash(f"Factura {out.get('numero_completo')} emitida.", "success")
        return redirect(url_for("invoicing.invoice_detail", invoice_id=out["id"]))
    except Exception as e:
        flash_exception("No se pudo emitir la factura", e)
        return redirect(url_for("invoicing.invoice_new_get"))


@bp.get("/<invoice_id>")
@role_required(*INVOICE_ROLES)
def invoice_detail(invoice_id: str):
    try:
        invoice = get_invoice(invoice_id)
    except Exception as e:
        flash_exception("No se pudo abrir la factura", e)
        return redirect(url_for("invoicing.invoices_list"))
    return render_template("invoicing/invoice_detail.html", inv=invoice)


@bp.get("/<invoice_id>/imprimir")
@role_required(*INVOICE_ROLES)
def invoice_print(invoice_id: str):
    try:
        invoice = get_invoice(invoice_id)
    except Exception as e:
        flash_exception("No se pudo abrir la factura", e)
        return redirect(url_for("invoicing.invoices_list"))
    return render_template("invoicing/invoice_print.html", inv=invoice)


@bp.post("/<invoice_id>/anular")
@role_required(*INVOICE_ROLES)
def invoice_anular(invoice_id: str):
    try:
        anular_invoice(invoice_id, request.form.get("motivo"))
        flash("Factura anulada.", "success")
    except Exception as e:
        flash_exception("No se pudo anular la factura", e)
    return redirect(url_for("invoicing.invoice_detail", invoice_id=invoice_id))


# ---- Configuración (emisor + CAI) ----
@bp.get("/config")
@role_required(*INVOICE_ROLES)
def config_get():
    return render_template(
        "invoicing/invoice_config.html",
        emisor=get_emisor(),
        cais=list_cais(),
    )


@bp.post("/config/emisor")
@role_required(*INVOICE_ROLES)
def config_emisor_post():
    try:
        update_emisor(request.form)
        flash("Datos del emisor actualizados.", "success")
    except Exception as e:
        flash_exception("No se pudieron actualizar los datos del emisor", e)
    return redirect(url_for("invoicing.config_get"))
