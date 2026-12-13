from flask import Blueprint

bp = Blueprint("invoicing", __name__, url_prefix="/facturacion")

from . import routes  # noqa: E402,F401
