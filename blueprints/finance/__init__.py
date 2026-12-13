from flask import Blueprint

bp = Blueprint("finance", __name__, url_prefix="/finanzas")

from . import routes  # noqa: E402,F401
