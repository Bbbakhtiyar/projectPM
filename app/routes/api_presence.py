from flask import Blueprint, jsonify, request, session
from app.utils.auth import login_required
from app.models import database
from app.utils.helpers import now_msk, now_msk_iso, parse_msk_datetime
from app import config

bp = Blueprint("api_presence", __name__, url_prefix="/api")


@bp.route("/presence", methods=["GET"])
@login_required
def list_presence():
    """Список сотрудников с онлайн-статусом. Админы исключены."""
    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()
        cur.execute("SELECT username, last_seen, available FROM presence")
        rows = cur.fetchall()
        now = now_msk()
        timeout = config.Config.ONLINE_TIMEOUT_SECONDS
        result = []
        for r in rows:
            username = r["username"]
            user_info = config.Config.USERS.get(username)
            if not user_info or user_info.get("role") == "admin":
                continue
            last_seen = r["last_seen"]
            last_dt = parse_msk_datetime(last_seen) if last_seen else None
            online = (
                last_dt is not None
                and (now - last_dt).total_seconds() <= timeout
            )
            result.append({
                "username": username,
                "display_name": user_info.get("display_name", username),
                "online": online,
                "last_seen": last_seen,
                "available": bool(r.get("available", 1)),
            })
        return jsonify(result)
    except Exception:
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
        return jsonify([])
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


@bp.route("/heartbeat", methods=["POST"])
@login_required
def heartbeat():
    """Обновляет last_seen для текущего пользователя."""
    user = session.get("user")
    if not user:
        return jsonify({"ok": False}), 401
    username = user.get("username")
    if not username:
        return jsonify({"ok": False}), 400
    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        now = now_msk_iso()
        conn.execute(
            "INSERT INTO presence(username, last_seen) VALUES(?, ?) "
            "ON CONFLICT(username) DO UPDATE SET last_seen = excluded.last_seen",
            (username, now),
        )
        conn.commit()
        return jsonify({"ok": True})
    except Exception:
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
        return jsonify({"ok": False}), 500
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
