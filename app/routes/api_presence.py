from flask import Blueprint, jsonify, request, session
from app.utils.auth import login_required
from app.models import database
from app.utils.helpers import now_msk, now_msk_iso, parse_msk_datetime
from app import config
from app.utils.plan_access import get_user_limits, require_feature, sync_session_plan

bp = Blueprint("api_presence", __name__, url_prefix="/api")

def _to_bool(v):
    if v is True:
        return True
    if v is False or v is None:
        return False
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "y", "on")
    return bool(v)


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
                "available": bool(r["available"] if r["available"] is not None else 1),
                "grade_display": config.Config.GRADES.get(
                    config.Config.get_user_grade(username),
                    None,
                ),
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


@bp.route("/me", methods=["GET"])
@login_required
def me():
    """
    Текущий пользователь для фронта.
    JS ожидает: {display_name, username, role, grade?}
    """
    user = session.get("user") or {}
    user = sync_session_plan(user) or {}
    session["user"] = user
    username = user.get("username")
    display_name = user.get("display_name")
    role = user.get("role")

    if not username:
        return jsonify({"error": "Не авторизован"}), 401

    grade = None
    if role in ("agent", "duty"):
        grade = config.Config.get_user_grade(username)

    return jsonify({
        "username": username,
        "display_name": display_name or username,
        "role": role,
        "grade": grade,
        "plan": user.get("plan", config.Config.DEFAULT_PLAN),
        "is_admin": bool(user.get("is_admin", False)),
        "limits": get_user_limits(user),
    })


@bp.route("/availability", methods=["POST"])
@login_required
def set_availability():
    """
    Сохраняет флаг доступности текущего пользователя в таблицу presence.available.
    JS ожидает: body {available: bool} и ответ {available: bool}
    """
    user = session.get("user") or {}
    username = user.get("username")
    if not username:
        return jsonify({"error": "Не авторизован"}), 401

    data = request.get_json(force=True, silent=True) or {}
    available_flag = _to_bool(data.get("available"))

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")

        # Upsert на случай, если записи presence ещё нет
        now = now_msk_iso()
        conn.execute(
            """
            INSERT INTO presence(username, last_seen, available)
            VALUES(?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                available = excluded.available
            """,
            (username, now, 1 if available_flag else 0),
        )
        conn.commit()

        return jsonify({"available": available_flag})
    except Exception:
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
        return jsonify({"error": "Ошибка при обновлении availability"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


@bp.route("/employees_for_escalation", methods=["GET"])
@login_required
@require_feature("can_escalate")
def employees_for_escalation():
    """
    Список сотрудников для модалки эскалации.
    JS ожидает структуру:
      {
        senior_specialists: [{display_name, online, available}, ...],
        experts: [{display_name, online, available}, ...]
      }
    """
    user = session.get("user") or {}
    username = user.get("username")
    if not username:
        return jsonify({"error": "Не авторизован"}), 401

    from_grade = config.Config.get_user_grade(username)

    allow_senior = config.Config.can_escalate_to(from_grade, "senior_specialist")
    allow_expert = config.Config.can_escalate_to(from_grade, "expert")

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()
        cur.execute("SELECT username, last_seen, available FROM presence")
        rows = cur.fetchall()

        now = now_msk()
        timeout = config.Config.ONLINE_TIMEOUT_SECONDS

        senior_specialists = []
        experts = []

        for r in rows:
            emp_username = r["username"]
            emp_info = config.Config.USERS.get(emp_username)
            if not emp_info or emp_info.get("role") == "admin":
                continue

            emp_grade = config.Config.get_user_grade(emp_username)
            last_dt = parse_msk_datetime(r["last_seen"]) if r["last_seen"] else None
            online = (
                last_dt is not None
                and (now - last_dt).total_seconds() <= timeout
            )
            available = bool(r["available"] if r["available"] is not None else 1)

            if emp_grade == "senior_specialist" and allow_senior:
                senior_specialists.append({
                    "display_name": emp_info.get("display_name", emp_username),
                    "online": online,
                    "available": available,
                })
            elif emp_grade == "expert" and allow_expert:
                experts.append({
                    "display_name": emp_info.get("display_name", emp_username),
                    "online": online,
                    "available": available,
                })

        return jsonify({
            "senior_specialists": senior_specialists,
            "experts": experts,
        })
    except Exception:
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
        return jsonify({"senior_specialists": [], "experts": []})
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
