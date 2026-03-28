from flask import Blueprint, render_template, request, session, redirect, url_for, jsonify
from app import config
from app.models import database
from app.plan_config import PLAN_LIMITS
from app.utils.helpers import now_msk_iso, update_user_password, create_user, save_users_to_file
from app.utils.auth import login_required
from app.utils.plan_access import (
    get_user_limits,
    persist_user_profile,
    require_feature,
    required_plan_for_limit,
    sync_session_plan,
    upgrade_required_response,
)

bp = Blueprint('auth', __name__)

@bp.route("/login", methods=["GET", "POST"])
def login():
    error = None
    registered = request.args.get("registered")
    
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        
        user = config.Config.USERS.get(username)

        # Логи авторизации (без паролей) для защиты/demo
        try:
            ip = request.remote_addr
        except Exception:
            ip = None
        print(
            f"[LOGIN] attempt username={username!r} ip={ip!r}",
            flush=True,
        )

        if not user or user["password"] != password:
            error = "Неверный логин или пароль"
            print(
                f"[LOGIN] failed username={username!r} ip={ip!r} reason={'no_user_or_bad_password'}",
                flush=True,
            )
        else:
            # Актуализируем мигрированные поля plan/is_admin для старых записей.
            if "plan" not in user:
                user["plan"] = config.Config.DEFAULT_PLAN
            if "is_admin" not in user:
                user["is_admin"] = bool(user.get("role") == "admin")

            session["user"] = {
                "username": username,
                "display_name": user["display_name"],
                "role": user["role"],
                "plan": user.get("plan", config.Config.DEFAULT_PLAN),
                "is_admin": bool(user.get("is_admin", False)),
            }

            print(
                f"[LOGIN] success username={username!r} role={user.get('role')!r} ip={ip!r}",
                flush=True,
            )

            conn = None
            try:
                conn = database.get_db()

                conn.execute("PRAGMA busy_timeout = 5000")
                cur = conn.cursor()
                now = now_msk_iso()
                cur.execute(
                    "INSERT INTO presence(username, last_seen) VALUES(?, ?) "
                    "ON CONFLICT(username) DO UPDATE SET last_seen = excluded.last_seen",
                    (username, now),
                )
                conn.commit()
            except Exception as db_err:

                if conn:
                    try:
                        conn.rollback()
                    except:
                        pass


            finally:

                if conn:
                    try:
                        conn.close()
                    except:
                        pass


            next_url = request.args.get("next") or url_for("main.index")
            try:
                result = redirect(next_url)
                return result
            except Exception as e:

                from flask import redirect as flask_redirect
                return flask_redirect("/")

    result = render_template("login.html", error=error, registered=registered)
    return result


@bp.route("/register", methods=["GET", "POST"])
def register():
    """
    Простая регистрация для demo/защиты.
    Создаёт нового пользователя как `agent` (без доступа к admin).
    """
    error = None
    registered = request.args.get("registered")

    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        display_name = (request.form.get("display_name") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        # Логи регистрации (без паролей) для демонстрации на защите
        print(
            f"[REGISTER] attempt username={username!r} display_name={display_name!r} ip={request.remote_addr!r}",
            flush=True,
        )

        if not username:
            error = "Логин обязателен"
        elif not display_name:
            error = "Имя обязательно"
        elif len(password) < 4:
            error = "Пароль должен быть не менее 4 символов"
        elif password != confirm_password:
            error = "Пароли не совпадают"
        elif username in config.Config.USERS:
            error = "Пользователь с таким логином уже существует"
        else:
            # Проверка уникальности display_name
            for _, info in config.Config.USERS.items():
                if info.get("display_name") == display_name:
                    error = "Пользователь с таким именем уже существует"
                    break

        if not error:
            ok = create_user(
                username=username,
                display_name=display_name,
                password=password,
                role="agent",
                grade=config.Config.DEFAULT_GRADE,
            )
            if not ok:
                error = "Ошибка при создании пользователя"
            else:
                print(f"[REGISTER] success username={username!r}", flush=True)
                next_url = request.args.get("next") or url_for("main.index")
                return redirect(url_for("auth.login", next=next_url, registered=1))
        else:
            print(f"[REGISTER] error username={username!r} reason={error!r}", flush=True)

    result = render_template(
        "login.html",
        error=error,
        registered=registered,
    )
    return result


@bp.route("/logout")
def logout():

    user = session.get("user")
    if user:
        username = user.get("username")
        try:
            ip = request.remote_addr
        except Exception:
            ip = None
        print(f"[LOGOUT] username={username!r} ip={ip!r}", flush=True)
        conn = None
        try:
            conn = database.get_db()

            conn.execute("PRAGMA busy_timeout = 5000")
            cur = conn.cursor()
            cur.execute("DELETE FROM presence WHERE username = ?", (username,))
            conn.commit()
        except Exception as db_err:

            if conn:
                try:
                    conn.rollback()
                except:
                    pass


        finally:

            if conn:
                try:
                    conn.close()
                except:
                    pass

    session.pop("user", None)
    

    login_url = url_for("auth.login")
    try:
        result = redirect(login_url)
        return result
    except Exception as e:

        from flask import redirect as flask_redirect
        return flask_redirect("/login")

@bp.route("/api/change_password", methods=["POST"])
@login_required
def change_password():
    """
    API endpoint для смены пароля.
    Требует: {"old_password": "...", "new_password": "..."}
    """
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401
    
    username = user["username"]
    data = request.get_json(force=True, silent=True) or {}
    old_password = data.get("old_password", "").strip()
    new_password = data.get("new_password", "").strip()
    

    if not old_password or not new_password:
        return jsonify({"error": "Старый и новый пароль обязательны"}), 400
    
    if len(new_password) < 4:
        return jsonify({"error": "Новый пароль должен быть не менее 4 символов"}), 400
    

    user_info = config.Config.USERS.get(username)
    if not user_info or user_info["password"] != old_password:
        return jsonify({"error": "Неверный старый пароль"}), 400
    

    if not update_user_password(username, new_password):
        return jsonify({"error": "Ошибка обновления пароля"}), 500
    
    return jsonify({"ok": True, "message": "Пароль успешно изменён"})


@bp.route("/account/plan", methods=["POST"])
@login_required
def account_plan_change():
    """Смена плана (stub без оплаты)."""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    data = request.get_json(force=True, silent=True) or {}
    new_plan = (data.get("plan") or "").strip().lower()
    if new_plan not in PLAN_LIMITS:
        return jsonify({"error": "Некорректный тариф"}), 400

    username = user.get("username")
    if not username or username not in config.Config.USERS:
        return jsonify({"error": "Пользователь не найден"}), 404

    config.Config.USERS[username]["plan"] = new_plan
    if not save_users_to_file():
        return jsonify({"error": "Ошибка сохранения тарифа"}), 500
    persist_user_profile(username)

    session_user = session.get("user") or {}
    session_user["plan"] = new_plan
    session["user"] = session_user

    return jsonify(
        {
            "ok": True,
            "plan": new_plan,
            "limits": get_user_limits(session_user),
            "redirect": url_for("main.index"),
        }
    )


@bp.route("/admin/demo/switch-plan", methods=["POST"])
@login_required
def admin_demo_switch_plan():
    """Demo: мгновенное переключение тарифа текущего пользователя (только admin)."""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    user = sync_session_plan(user)
    session["user"] = user

    if not user.get("is_admin"):
        return jsonify({"error": "Доступ запрещён"}), 403

    data = request.get_json(force=True, silent=True) or {}
    new_plan = (data.get("plan") or "").strip().lower()
    if new_plan not in PLAN_LIMITS:
        return jsonify({"error": "Некорректный тариф"}), 400

    username = user.get("username")
    if not username or username not in config.Config.USERS:
        return jsonify({"error": "Пользователь не найден"}), 404

    config.Config.USERS[username]["plan"] = new_plan
    if not save_users_to_file():
        return jsonify({"error": "Ошибка сохранения тарифа"}), 500
    persist_user_profile(username)

    user["plan"] = new_plan
    session["user"] = user
    return jsonify({"ok": True, "plan": new_plan, "limits": get_user_limits(user)})


@bp.route("/users/invite", methods=["POST"])
@login_required
@require_feature("can_assign_to_others")
def users_invite():
    """
    Invite пользователя с лимитами тарифа.
    Проверяет max_users и сохраняет в users.json.
    """
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    limits = get_user_limits(user)
    max_users = limits.get("max_users", -1)
    active_non_admin = sum(
        1 for _, info in config.Config.USERS.items() if info.get("role") != "admin"
    )
    if max_users != -1 and active_non_admin >= max_users:
        required_plan = required_plan_for_limit("max_users", user.get("plan", config.Config.DEFAULT_PLAN))
        return upgrade_required_response("max_users", required_plan)

    data = request.get_json(force=True, silent=True) or {}
    username = (data.get("username") or "").strip().lower()
    display_name = (data.get("display_name") or "").strip()
    password = data.get("password") or ""
    role = (data.get("role") or "agent").strip()
    grade = (data.get("grade") or config.Config.DEFAULT_GRADE).strip()

    if not username or not display_name or not password:
        return jsonify({"error": "username/display_name/password обязательны"}), 400
    if len(password) < 4:
        return jsonify({"error": "Пароль должен быть не менее 4 символов"}), 400
    if role not in ("admin", "agent"):
        return jsonify({"error": "Роль должна быть admin или agent"}), 400
    if role == "agent" and grade not in config.Config.GRADES:
        return jsonify({"error": "Некорректный grade"}), 400
    if username in config.Config.USERS:
        return jsonify({"error": "Пользователь уже существует"}), 400

    ok = create_user(
        username=username,
        display_name=display_name,
        password=password,
        role=role,
        grade=grade,
        plan=config.Config.DEFAULT_PLAN,
        is_admin=False,
    )
    if not ok:
        return jsonify({"error": "Ошибка создания пользователя"}), 500
    return jsonify({"ok": True, "username": username}), 201
