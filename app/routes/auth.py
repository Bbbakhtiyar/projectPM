from flask import Blueprint, render_template, request, session, redirect, url_for, jsonify
from app import config
from app.models import database
from app.utils.helpers import now_msk_iso, update_user_password
from app.utils.auth import login_required

bp = Blueprint('auth', __name__)

@bp.route("/login", methods=["GET", "POST"])
def login():
    error = None
    
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        
        user = config.Config.USERS.get(username)

        if not user or user["password"] != password:
            error = "Неверный логин или пароль"
        else:
            session["user"] = {
                "username": username,
                "display_name": user["display_name"],
                "role": user["role"],
            }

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

    result = render_template("login.html", error=error)
    return result

@bp.route("/logout")
def logout():

    user = session.get("user")
    if user:
        username = user.get("username")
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
