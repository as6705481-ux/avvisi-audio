from flask import Blueprint

bp = Blueprint("payment_vouchers", __name__, url_prefix="/boletas")

from . import routes  # noqa: E402,F401
