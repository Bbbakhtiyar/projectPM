from functools import wraps
from flask import jsonify, session

from app import config
from app.plan_config import PLAN_LIMITS, PLAN_ORDER
from app.models import database


def get_plan(plan_name):
    if plan_name in PLAN_LIMITS:
        return plan_name
    return config.Config.DEFAULT_PLAN


def get_user_plan(user):
    if not user:
        return config.Config.DEFAULT_PLAN
    username = user.get("username")
    if username and username in config.Config.USERS:
        return get_plan(config.Config.USERS[username].get("plan", config.Config.DEFAULT_PLAN))
    return get_plan(user.get("plan", config.Config.DEFAULT_PLAN))


def get_user_limits(user):
    return PLAN_LIMITS[get_user_plan(user)]


def required_plan_for_feature(feature):
    for plan in PLAN_ORDER:
        if PLAN_LIMITS[plan].get(feature):
            return plan
    return PLAN_ORDER[-1]


def required_plan_for_limit(limit_key, current_plan):
    current_limit = PLAN_LIMITS[current_plan].get(limit_key, -1)
    if current_limit == -1:
        return current_plan
    for plan in PLAN_ORDER:
        limit = PLAN_LIMITS[plan].get(limit_key, -1)
        if limit == -1 or limit > current_limit:
            return plan
    return PLAN_ORDER[-1]


def upgrade_required_response(feature, required_plan):
    return (
        jsonify(
            {
                "error": "upgrade_required",
                "feature": feature,
                "required_plan": required_plan,
            }
        ),
        403,
    )


def require_feature(feature):
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            user = session.get("user")
            if not user:
                return jsonify({"error": "Не авторизован"}), 401
            limits = get_user_limits(user)
            allowed = limits.get(feature, False)
            if not allowed:
                return upgrade_required_response(
                    feature=feature,
                    required_plan=required_plan_for_feature(feature),
                )
            return f(*args, **kwargs)

        return wrapped

    return decorator


def ensure_user_meta(username):
    user = config.Config.USERS.get(username)
    if not user:
        return
    if "plan" not in user:
        user["plan"] = config.Config.DEFAULT_PLAN
    if "is_admin" not in user:
        user["is_admin"] = bool(user.get("role") == "admin")


def sync_session_plan(session_user):
    if not session_user:
        return None
    username = session_user.get("username")
    if not username:
        return session_user
    ensure_user_meta(username)
    real_user = config.Config.USERS.get(username)
    if not real_user:
        return session_user
    session_user["plan"] = real_user.get("plan", config.Config.DEFAULT_PLAN)
    session_user["is_admin"] = bool(real_user.get("is_admin", False))
    return session_user


def persist_user_profile(username):
    if not username:
        return
    user = config.Config.USERS.get(username)
    if not user:
        return
    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute(
            """
            INSERT INTO user_profiles(username, plan, is_admin)
            VALUES(?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                plan = excluded.plan,
                is_admin = excluded.is_admin
            """,
            (
                username,
                user.get("plan", config.Config.DEFAULT_PLAN),
                1 if user.get("is_admin", False) else 0,
            ),
        )
        conn.commit()
    except Exception:
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass

