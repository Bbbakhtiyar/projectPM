from flask import Blueprint, render_template, session, redirect, url_for
from app.plan_config import PLAN_LIMITS
from app.utils.auth import login_required, admin_required
from app.utils.plan_access import get_user_limits, require_feature, sync_session_plan

bp = Blueprint("main", __name__)


def _template_plan_context():
    user = session.get("user") or {}
    user = sync_session_plan(user) or {}
    session["user"] = user
    return {
        "user_plan": user.get("plan", "pro"),
        "user_limits": get_user_limits(user),
        "plan_catalog": PLAN_LIMITS,
        "is_admin_user": bool(user.get("is_admin", False)),
    }


@bp.route("/")
@login_required
def index():
    return render_template("index.html", **_template_plan_context())


@bp.route("/analytics")
@login_required
@require_feature("can_see_analytics")
def analytics_page():
    return render_template("analytics.html", **_template_plan_context())


@bp.route("/users")
@login_required
@admin_required
def users_page():
    return render_template("users.html", **_template_plan_context())


@bp.route("/pricing")
@login_required
def pricing_page():
    return redirect(url_for("main.index") + "#pricing")
