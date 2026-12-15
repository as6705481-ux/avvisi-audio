from __future__ import annotations

from flask import flash, redirect, render_template, request, session, url_for

from blueprints.invoicing import bp
from services.audit import log_action
from services.flash_errors import flash_exception
from services.session_user import role_required
from utils.dates import local_today

from .service import (
    anular_invoice,
    create_cai,
    create_invoice,
    get_active_cai,
    get_emisor,
    get_invoice,
    libro_ventas,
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
        today=local_today().isoformat(),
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
        log_action(
            "Facturación", "Emitir factura",
            summary=f"Factura {out.get('numero_completo')} emitida.",
            entity="factura", entity_id=out.get("id"),
        )
        if out.get("quote_converted") and out.get("quotation_id"):
            log_action(
                "Cotizaciones", "Cambiar estado",
                summary=f"Cotización convertida al emitir la factura {out.get('numero_completo')}.",
                entity="cotizacion", entity_id=out.get("quotation_id"),
            )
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
        motivo = request.form.get("motivo")
        anular_invoice(invoice_id, motivo)
        log_action(
            "Facturación", "Anular",
            summary=f"Factura anulada. Motivo: {motivo or '—'}",
            entity="factura", entity_id=invoice_id,
        )
        flash("Factura anulada.", "success")
    except Exception as e:
        flash_exception("No se pudo anular la factura", e)
    return redirect(url_for("invoicing.invoice_detail", invoice_id=invoice_id))


# ---- Libro de ventas ----
def _libro_range():
    from datetime import timedelta
    hoy = local_today()
    desde = (request.args.get("desde") or "").strip() or hoy.replace(day=1).isoformat()
    hasta = (request.args.get("hasta") or "").strip() or hoy.isoformat()
    return desde, hasta


@bp.get("/libro")
@role_required(*INVOICE_ROLES)
def libro_get():
    desde, hasta = _libro_range()
    data = libro_ventas(desde, hasta)
    return render_template("invoicing/libro_ventas.html", desde=desde, hasta=hasta, **data)


@bp.get("/libro/imprimir")
@role_required(*INVOICE_ROLES)
def libro_print():
    desde, hasta = _libro_range()
    data = libro_ventas(desde, hasta)
    return render_template("invoicing/libro_ventas_print.html", desde=desde, hasta=hasta,
                           emisor=get_emisor(), **data)


# ---- Configuración (emisor + CAI) ----
@bp.get("/config")
@role_required(*INVOICE_ROLES)
def config_get():
    cais = list_cais()
    last = cais[0] if cais else {}
    cai_defaults = {
        "establecimiento": last.get("establecimiento") or "000",
        "punto_emision": last.get("punto_emision") or "001",
        "tipo_documento": last.get("tipo_documento") or "01",
        "rango_desde": (last.get("rango_hasta") + 1) if last.get("rango_hasta") else 1,
    }
    return render_template(
        "invoicing/invoice_config.html",
        emisor=get_emisor(),
        cais=cais,
        cai_defaults=cai_defaults,
    )


@bp.post("/config/cai")
@role_required(*INVOICE_ROLES)
def config_cai_post():
    try:
        cai = create_cai(request.form)
        log_action(
            "Facturación", "Configurar",
            summary=(
                f"Registró la autorización CAI {cai.get('cai')} "
                f"(rango {cai.get('rango_desde')}–{cai.get('rango_hasta')})."
            ),
            entity="cai", entity_id=cai.get("id"),
        )
        flash("Autorización CAI registrada.", "success")
    except Exception as e:
        flash_exception("No se pudo registrar la autorización CAI", e)
    return redirect(url_for("invoicing.config_get"))


@bp.post("/config/emisor")
@role_required(*INVOICE_ROLES)
def config_emisor_post():
    try:
        update_emisor(request.form)
        log_action("Facturación", "Configurar", summary="Actualizó los datos del emisor.", entity="emisor")
        flash("Datos del emisor actualizados.", "success")
    except Exception as e:
        flash_exception("No se pudieron actualizar los datos del emisor", e)
    return redirect(url_for("invoicing.config_get"))
