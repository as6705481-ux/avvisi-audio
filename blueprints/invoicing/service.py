# blueprints/invoicing/service.py
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from extensions.supabase import get_service_client
from utils.dates import local_today
from utils.num_letras import numero_a_letras

ISV_15 = 0.15
ISV_18 = 0.18
VALID_ISV = {"exento", "15", "18"}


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


def _r2(x: float) -> float:
    return round(float(x or 0), 2)


# ==========================
# Emisor
# ==========================
def get_emisor() -> dict:
    sb = get_service_client()
    rows = sb.table("fiscal_emisor").select("*").limit(1).execute().data or []
    return rows[0] if rows else {}


def update_emisor(form) -> bool:
    sb = get_service_client()
    emisor = get_emisor()
    payload = {
        "rtn": (form.get("rtn") or "").strip(),
        "razon_social": (form.get("razon_social") or "").strip(),
        "nombre_comercial": _clean(form.get("nombre_comercial")),
        "direccion": _clean(form.get("direccion")),
        "telefono": _clean(form.get("telefono")),
        "correo": _clean(form.get("correo")),
        "leyenda": _clean(form.get("leyenda")) or "La factura es beneficio de todos, ¡exíjala!",
        "updated_at": _now_iso(),
    }
    if not payload["rtn"] or not payload["razon_social"]:
        raise ValueError("RTN y razón social son obligatorios.")
    if emisor.get("id"):
        sb.table("fiscal_emisor").update(payload).eq("id", emisor["id"]).execute()
    else:
        sb.table("fiscal_emisor").insert(payload).execute()
    return True


# ==========================
# CAI
# ==========================
def list_cais() -> list[dict]:
    sb = get_service_client()
    rows = (
        sb.table("fiscal_cai")
        .select("*")
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    for c in rows:
        c["emitidas"] = max(0, (c.get("siguiente") or c["rango_desde"]) - c["rango_desde"])
        c["disponibles"] = max(0, c["rango_hasta"] - (c.get("siguiente") or c["rango_desde"]) + 1)
        c["total_rango"] = c["rango_hasta"] - c["rango_desde"] + 1
        c["vencido"] = str(c.get("fecha_limite") or "")[:10] < local_today().isoformat()
    return rows


def _pad_digits(value: Any, width: int, default: str) -> str:
    """Normaliza a dígitos y rellena con ceros a la izquierda (p. ej. '3' → '003')."""
    raw = "".join(ch for ch in str(value or "").strip() if ch.isdigit())
    return (raw or default).zfill(width)


def create_cai(form) -> dict:
    """Registra una nueva autorización CAI del SAR. El correlativo arranca en
    'rango_desde' (siguiente), de modo que la primera factura use ese número."""
    sb = get_service_client()

    cai = (form.get("cai") or "").strip().upper()
    if not cai:
        raise ValueError("El código CAI es obligatorio.")

    establecimiento = _pad_digits(form.get("establecimiento"), 3, "000")
    punto_emision = _pad_digits(form.get("punto_emision"), 3, "001")
    tipo_documento = _pad_digits(form.get("tipo_documento"), 2, "01")

    try:
        rango_desde = int(str(form.get("rango_desde") or "").strip())
        rango_hasta = int(str(form.get("rango_hasta") or "").strip())
    except (TypeError, ValueError):
        raise ValueError("El rango inicial y el final deben ser números enteros.")
    if rango_desde < 1:
        raise ValueError("El rango inicial debe ser 1 o mayor.")
    if rango_hasta < rango_desde:
        raise ValueError("El rango final no puede ser menor que el inicial.")

    fecha_limite = (form.get("fecha_limite") or "").strip()
    if not fecha_limite:
        raise ValueError("La fecha límite de emisión es obligatoria.")
    try:
        datetime.strptime(fecha_limite, "%Y-%m-%d")
    except ValueError:
        raise ValueError("La fecha límite no tiene un formato de fecha válido.")

    dup = sb.table("fiscal_cai").select("id").eq("cai", cai).limit(1).execute().data or []
    if dup:
        raise ValueError("Ya existe una autorización con ese código CAI.")

    payload = {
        "cai": cai,
        "establecimiento": establecimiento,
        "punto_emision": punto_emision,
        "tipo_documento": tipo_documento,
        "rango_desde": rango_desde,
        "rango_hasta": rango_hasta,
        "siguiente": rango_desde,
        "fecha_limite": fecha_limite,
        "activo": True,
        "notas": _clean(form.get("notas")),
    }
    row = sb.table("fiscal_cai").insert(payload).execute().data
    out = row[0] if isinstance(row, list) and row else (row or payload)
    return out


def get_active_cai() -> dict | None:
    """CAI activo, vigente y con correlativos disponibles (el más reciente)."""
    sb = get_service_client()
    rows = (
        sb.table("fiscal_cai")
        .select("*")
        .eq("activo", True)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    today = local_today().isoformat()
    for c in rows:
        vigente = str(c.get("fecha_limite") or "")[:10] >= today
        disponible = (c.get("siguiente") or c["rango_desde"]) <= c["rango_hasta"]
        if vigente and disponible:
            c["disponibles"] = c["rango_hasta"] - c["siguiente"] + 1
            return c
    return None


# ==========================
# Facturas
# ==========================
def list_invoices(estado: str | None = None) -> dict:
    sb = get_service_client()
    q = (
        sb.table("fiscal_invoices")
        .select("id, numero_completo, fecha_emision, cliente, total, estado, created_at")
        .order("correlativo", desc=True)
        .limit(1000)
    )
    if estado in ("emitida", "anulada"):
        q = q.eq("estado", estado)
    rows = q.execute().data or []

    total_facturado = 0.0
    for r in rows:
        r["total"] = _to_float(r.get("total"))
        r["cliente_nombre"] = (r.get("cliente") or {}).get("nombre") or "—"
        if r.get("estado") == "emitida":
            total_facturado += r["total"]
    return {
        "invoices": rows,
        "total_facturado": _r2(total_facturado),
        "count": len(rows),
    }


def libro_ventas(desde: str | None = None, hasta: str | None = None) -> dict:
    """Libro de ventas: facturas del período con desglose fiscal y totales."""
    sb = get_service_client()
    q = (
        sb.table("fiscal_invoices")
        .select(
            "id, numero_completo, fecha_emision, cliente, estado, "
            "importe_exento, importe_gravado_15, importe_gravado_18, isv_15, isv_18, total"
        )
        .order("correlativo")
        .limit(5000)
    )
    if desde:
        q = q.gte("fecha_emision", desde)
    if hasta:
        q = q.lte("fecha_emision", hasta)
    rows = q.execute().data or []

    tot = {
        "exento": 0.0, "gravado_15": 0.0, "gravado_18": 0.0,
        "isv_15": 0.0, "isv_18": 0.0, "total": 0.0, "count": 0, "anuladas": 0,
    }
    for r in rows:
        r["cliente_nombre"] = (r.get("cliente") or {}).get("nombre") or "—"
        r["cliente_rtn"] = (r.get("cliente") or {}).get("rtn") or "—"
        for k in ("importe_exento", "importe_gravado_15", "importe_gravado_18", "isv_15", "isv_18", "total"):
            r[k] = _to_float(r.get(k))
        if r.get("estado") == "anulada":
            tot["anuladas"] += 1
            continue
        tot["count"] += 1
        tot["exento"] += r["importe_exento"]
        tot["gravado_15"] += r["importe_gravado_15"]
        tot["gravado_18"] += r["importe_gravado_18"]
        tot["isv_15"] += r["isv_15"]
        tot["isv_18"] += r["isv_18"]
        tot["total"] += r["total"]
    for k in ("exento", "gravado_15", "gravado_18", "isv_15", "isv_18", "total"):
        tot[k] = _r2(tot[k])
    return {"rows": rows, "tot": tot}


def get_invoice(invoice_id: str) -> dict:
    sb = get_service_client()
    row = (
        sb.table("fiscal_invoices")
        .select("*")
        .eq("id", invoice_id)
        .single()
        .execute()
        .data
    )
    if not row:
        raise ValueError("Factura no encontrada.")
    return row


def anular_invoice(invoice_id: str, motivo: str) -> bool:
    sb = get_service_client()
    inv = get_invoice(invoice_id)
    if inv.get("estado") == "anulada":
        raise ValueError("La factura ya está anulada.")
    sb.table("fiscal_invoices").update(
        {
            "estado": "anulada",
            "motivo_anulacion": _clean(motivo),
            "anulada_at": _now_iso(),
        }
    ).eq("id", invoice_id).execute()
    return True


# ==========================
# Prefill desde cliente / cotización
# ==========================
def _client_snapshot(client_id: str | None) -> dict:
    if not client_id:
        return {}
    sb = get_service_client()
    c = (
        sb.table("clients")
        .select("id, name, tax_id, email, phone, billing_address")
        .eq("id", client_id)
        .single()
        .execute()
        .data
    )
    if not c:
        return {}
    addr = c.get("billing_address") or {}
    if isinstance(addr, dict):
        direccion = ", ".join(
            str(addr[k]) for k in ("line1", "line2", "city", "state", "country")
            if addr.get(k)
        )
    else:
        direccion = str(addr or "")
    return {
        "nombre": c.get("name") or "",
        "rtn": c.get("tax_id") or "",
        "correo": c.get("email") or "",
        "telefono": c.get("phone") or "",
        "direccion": direccion,
    }


def list_clients_for_select() -> list[dict]:
    sb = get_service_client()
    rows = (
        sb.table("clients")
        .select("id, name, tax_id")
        .order("name")
        .limit(2000)
        .execute()
        .data
        or []
    )
    return [{"id": r["id"], "name": r.get("name") or "—", "tax_id": r.get("tax_id") or ""} for r in rows]


def _default_isv_from_rate(tax_rate: Any) -> str:
    """Traduce la tasa de la cotización al tipo de ISV por línea."""
    rate = _to_float(tax_rate)
    if rate >= 17.5:
        return "18"
    if rate <= 0.0001:
        return "exento"
    return "15"


def prefill_from_quote(quotation_id: str) -> dict:
    """Devuelve cliente + líneas a partir de una cotización, para precargar el formulario.
    Soporta cotizaciones por línea y por paquete (precio plano)."""
    sb = get_service_client()
    q = (
        sb.table("quotations")
        .select("id, quote_number, client_id, tax_rate, pricing_mode, flat_total, flat_concept")
        .eq("id", quotation_id)
        .single()
        .execute()
        .data
    )
    if not q:
        raise ValueError("Cotización no encontrada.")

    default_isv = _default_isv_from_rate(q.get("tax_rate"))
    lineas = []

    if (q.get("pricing_mode") or "").strip().lower() == "flat":
        # Cotización por paquete: una sola línea con el concepto y el monto plano.
        concepto = (q.get("flat_concept") or "").replace("\r\n", "\n").strip()
        concepto = " / ".join(
            p.strip() for p in concepto.split("\n") if p.strip()
        ) or "Paquete de servicios"
        lineas.append(
            {
                "cantidad": 1,
                "descripcion": concepto,
                "precio": _to_float(q.get("flat_total")),
                "descuento": 0.0,
                "isv": default_isv,
            }
        )
    else:
        items = (
            sb.table("quotation_items")
            .select("custom_name, description, quantity, unit_price, discount_pct, line_subtotal, sort_order")
            .eq("quotation_id", quotation_id)
            .order("sort_order")
            .execute()
            .data
            or []
        )
        for it in items:
            qty = _to_float(it.get("quantity"), 1)
            price = _to_float(it.get("unit_price"))
            disc_pct = _to_float(it.get("discount_pct"))
            desc_monto = _r2(qty * price * disc_pct / 100.0) if disc_pct else 0.0
            nombre = (it.get("custom_name") or it.get("description") or "").strip()
            if not nombre and not price:
                continue
            lineas.append(
                {
                    "cantidad": qty,
                    "descripcion": nombre or "—",
                    "precio": price,
                    "descuento": desc_monto,
                    "isv": default_isv,
                }
            )

    return {
        "client_id": q.get("client_id"),
        "cliente": _client_snapshot(q.get("client_id")),
        "quote_number": q.get("quote_number"),
        "lineas": lineas,
    }


# ==========================
# Cálculo + emisión
# ==========================
def _parse_lines(form) -> list[dict]:
    cantidades = form.getlist("line_cantidad")
    descripciones = form.getlist("line_descripcion")
    precios = form.getlist("line_precio")
    descuentos = form.getlist("line_descuento")
    isvs = form.getlist("line_isv")

    lineas = []
    for i in range(len(descripciones)):
        desc = (descripciones[i] or "").strip()
        qty = _to_float(cantidades[i] if i < len(cantidades) else 0)
        price = _to_float(precios[i] if i < len(precios) else 0)
        descu = _to_float(descuentos[i] if i < len(descuentos) else 0)
        isv = (isvs[i] if i < len(isvs) else "15").strip()
        if isv not in VALID_ISV:
            isv = "15"
        if not desc and qty * price == 0:
            continue
        if not desc:
            raise ValueError("Cada línea con monto necesita una descripción.")
        if qty <= 0:
            raise ValueError(f"La cantidad de «{desc}» debe ser mayor que cero.")
        bruto = _r2(qty * price)
        if descu < 0 or descu > bruto:
            raise ValueError(f"El descuento de «{desc}» no puede superar el importe de la línea.")
        importe = _r2(bruto - descu)
        lineas.append(
            {
                "cantidad": qty,
                "descripcion": desc,
                "precio": price,
                "bruto": bruto,
                "descuento": _r2(descu),
                "isv": isv,
                "importe": importe,
            }
        )
    if not lineas:
        raise ValueError("La factura debe tener al menos una línea.")
    return lineas


def _totales(lineas: list[dict]) -> dict:
    subtotal = descuento_total = exento = grav15 = grav18 = 0.0
    for l in lineas:
        subtotal += l["bruto"]
        descuento_total += l["descuento"]
        if l["isv"] == "exento":
            exento += l["importe"]
        elif l["isv"] == "18":
            grav18 += l["importe"]
        else:
            grav15 += l["importe"]
    isv15 = _r2(grav15 * ISV_15)
    isv18 = _r2(grav18 * ISV_18)
    total = _r2(exento + grav15 + grav18 + isv15 + isv18)
    return {
        "subtotal": _r2(subtotal),
        "descuento_total": _r2(descuento_total),
        "importe_exento": _r2(exento),
        "importe_gravado_15": _r2(grav15),
        "importe_gravado_18": _r2(grav18),
        "isv_15": isv15,
        "isv_18": isv18,
        "total": total,
    }


def _cliente_from_form(form) -> dict:
    client_id = _clean(form.get("client_id"))
    base = _client_snapshot(client_id) if client_id else {}
    # Permitir sobrescribir/completar manualmente
    for key, field in (
        ("nombre", "cliente_nombre"),
        ("rtn", "cliente_rtn"),
        ("direccion", "cliente_direccion"),
        ("correo", "cliente_correo"),
        ("telefono", "cliente_telefono"),
    ):
        val = _clean(form.get(field))
        if val is not None:
            base[key] = val
        base.setdefault(key, "")
    if not base.get("nombre"):
        raise ValueError("El nombre del cliente es obligatorio.")
    return base


def preview_invoice(form) -> dict:
    """Arma la factura tal como quedará, SIN emitir ni consumir correlativo.
    Devuelve {'inv': <dict para el documento>, 'raw': <valores para re-enviar>}."""
    cai = get_active_cai()
    if not cai:
        raise ValueError(
            "No hay un CAI activo, vigente y con correlativos disponibles. "
            "Revisa la configuración de facturación."
        )
    lineas = _parse_lines(form)
    tot = _totales(lineas)
    cliente = _cliente_from_form(form)
    emisor = get_emisor()
    if not emisor:
        raise ValueError("Faltan los datos del emisor. Configúralos antes de facturar.")

    est, punto, tipo = cai["establecimiento"], cai["punto_emision"], cai["tipo_documento"]
    corr = cai["siguiente"]
    numero = f"{est}-{punto}-{tipo}-{corr:08d}"
    rango = (
        f"{est}-{punto}-{tipo}-{cai['rango_desde']:08d} al "
        f"{est}-{punto}-{tipo}-{cai['rango_hasta']:08d}"
    )

    inv = {
        "id": "preview",
        "estado": "emitida",
        "numero_completo": numero,
        "correlativo": corr,
        "cai": cai["cai"],
        "rango_autorizado": rango,
        "fecha_limite_emision": str(cai["fecha_limite"])[:10],
        "fecha_emision": _clean(form.get("fecha_emision")) or local_today().isoformat(),
        "emisor": {
            "razon_social": emisor.get("razon_social"),
            "nombre_comercial": emisor.get("nombre_comercial"),
            "rtn": emisor.get("rtn"),
            "direccion": emisor.get("direccion"),
            "telefono": emisor.get("telefono"),
            "correo": emisor.get("correo"),
            "leyenda": emisor.get("leyenda"),
        },
        "cliente": cliente,
        "lineas": lineas,
        "total_en_letras": numero_a_letras(tot["total"]),
        "notas": _clean(form.get("notas")),
        "motivo_anulacion": None,
        **tot,
    }

    raw = {
        "fecha_emision": inv["fecha_emision"],
        "client_id": _clean(form.get("client_id")) or "",
        "quotation_id": _clean(form.get("quotation_id")) or "",
        "notas": inv["notas"] or "",
        "cliente_nombre": cliente.get("nombre", ""),
        "cliente_rtn": cliente.get("rtn", ""),
        "cliente_direccion": cliente.get("direccion", ""),
        "cliente_correo": cliente.get("correo", ""),
        "cliente_telefono": cliente.get("telefono", ""),
        "lineas": [
            {
                "cantidad": l["cantidad"],
                "descripcion": l["descripcion"],
                "precio": l["precio"],
                "descuento": l["descuento"],
                "isv": l["isv"],
            }
            for l in lineas
        ],
    }
    return {"inv": inv, "raw": raw}


def create_invoice(form, created_by: str | None = None) -> dict:
    """Valida, calcula y emite la factura de forma atómica. Devuelve {id, numero_completo}."""
    sb = get_service_client()

    cai = get_active_cai()
    if not cai:
        raise ValueError(
            "No hay un CAI activo, vigente y con correlativos disponibles. "
            "Revisa la configuración de facturación."
        )

    lineas = _parse_lines(form)
    tot = _totales(lineas)
    cliente = _cliente_from_form(form)
    emisor = get_emisor()
    if not emisor:
        raise ValueError("Faltan los datos del emisor. Configúralos antes de facturar.")

    data = {
        "fecha_emision": _clean(form.get("fecha_emision")) or local_today().isoformat(),
        "emisor": {
            "rtn": emisor.get("rtn"),
            "razon_social": emisor.get("razon_social"),
            "nombre_comercial": emisor.get("nombre_comercial"),
            "direccion": emisor.get("direccion"),
            "telefono": emisor.get("telefono"),
            "correo": emisor.get("correo"),
            "leyenda": emisor.get("leyenda"),
        },
        "cliente": cliente,
        "client_id": _clean(form.get("client_id")),
        "quotation_id": _clean(form.get("quotation_id")),
        "lineas": lineas,
        "total_en_letras": numero_a_letras(tot["total"]),
        "notas": _clean(form.get("notas")),
        "created_by": created_by,
        **tot,
    }

    res = sb.rpc("emit_fiscal_invoice", {"p_cai_id": cai["id"], "p_data": data}).execute()
    out = res.data
    if isinstance(out, list):
        out = out[0] if out else {}
    if not out or not out.get("id"):
        raise ValueError("No se pudo emitir la factura.")

    # Al facturar con éxito, la cotización queda "convertida" (opción A).
    quote_id = data.get("quotation_id")
    out["quotation_id"] = quote_id
    if quote_id:
        out["quote_converted"] = _mark_quote_converted(quote_id, created_by)
    return out


def _mark_quote_converted(quote_id: str, actor: str | None) -> bool:
    """Marca la cotización como 'converted' tras facturarla (best-effort: nunca
    rompe la emisión de la factura). Registra el cambio en el historial."""
    try:
        sb = get_service_client()
        q = sb.table("quotations").select("status").eq("id", quote_id).single().execute().data
        old = (q.get("status") or "").strip().lower() if q else ""
        if old in ("converted", "void", "cancelled"):
            return False  # ya cerrada; no la tocamos
        now = _now_iso()
        sb.table("quotations").update({"status": "converted", "updated_at": now}).eq("id", quote_id).execute()
        try:
            sb.table("quotation_status_history").insert({
                "quotation_id": quote_id,
                "old_status": old or None,
                "new_status": "converted",
                "changed_by": actor,
                "note": "Convertida al emitir factura",
            }).execute()
        except Exception:
            pass
        return True
    except Exception:
        return False
