from flask import Blueprint, render_template
from app.utils.auth import login_required, admin_required

bp = Blueprint("main", __name__)


@bp.route("/")
@login_required
def index():
    return render_template("index.html")


@bp.route("/analytics")
@login_required
@admin_required
def analytics_page():
    return render_template("analytics.html")


@bp.route("/users")
@login_required
@admin_required
def users_page():
    return render_template("users.html")
