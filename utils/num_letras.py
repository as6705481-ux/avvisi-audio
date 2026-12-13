# utils/num_letras.py
"""Convierte un número a letras en español (para el total de la factura)."""
from __future__ import annotations

_UNIDADES = [
    "", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve",
    "diez", "once", "doce", "trece", "catorce", "quince", "dieciséis",
    "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiuno", "veintidós",
    "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete",
    "veintiocho", "veintinueve",
]
_DECENAS = [
    "", "", "", "treinta", "cuarenta", "cincuenta", "sesenta", "setenta",
    "ochenta", "noventa",
]
_CENTENAS = [
    "", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos",
    "seiscientos", "setecientos", "ochocientos", "novecientos",
]


def _hasta_99(n: int) -> str:
    if n < 30:
        return _UNIDADES[n]
    d, u = divmod(n, 10)
    if u == 0:
        return _DECENAS[d]
    return f"{_DECENAS[d]} y {_UNIDADES[u]}"


def _hasta_999(n: int) -> str:
    if n == 100:
        return "cien"
    c, r = divmod(n, 100)
    pref = _CENTENAS[c]
    if r == 0:
        return pref
    return f"{pref} {_hasta_99(r)}".strip()


def _hasta_999999(n: int) -> str:
    if n < 1000:
        return _hasta_999(n)
    miles, resto = divmod(n, 1000)
    if miles == 1:
        pref = "mil"
    else:
        pref = f"{_hasta_999(miles)} mil"
    if resto == 0:
        return pref
    return f"{pref} {_hasta_999(resto)}"


def _entero_a_letras(n: int) -> str:
    if n == 0:
        return "cero"
    if n < 1_000_000:
        return _hasta_999999(n)
    millones, resto = divmod(n, 1_000_000)
    if millones == 1:
        pref = "un millón"
    else:
        pref = f"{_hasta_999999(millones)} millones"
    if resto == 0:
        return pref
    return f"{pref} {_hasta_999999(resto)}"


def numero_a_letras(valor: float, moneda: str = "LEMPIRAS") -> str:
    """Ej: 1234.50 -> 'UN MIL DOSCIENTOS TREINTA Y CUATRO LEMPIRAS CON 50/100'."""
    try:
        valor = float(valor)
    except Exception:
        valor = 0.0
    negativo = valor < 0
    valor = abs(valor)
    entero = int(valor)
    centavos = int(round((valor - entero) * 100))
    if centavos == 100:  # redondeo hacia arriba
        entero += 1
        centavos = 0

    letras = _entero_a_letras(entero).upper()
    texto = f"{letras} {moneda} CON {centavos:02d}/100"
    if negativo:
        texto = "MENOS " + texto
    return texto
