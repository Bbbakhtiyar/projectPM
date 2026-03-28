from flask import Blueprint, jsonify, request
from app.utils.auth import login_required, admin_required
from app.models import database
from app import config
from app.utils.helpers import create_user, update_user, delete_user, save_users_to_file

bp = Blueprint('api_admin', __name__, url_prefix='/api/admin')

@bp.route("/delete_all_tickets", methods=["POST"])
@login_required
@admin_required
def api_admin_delete_all_tickets():
    conn = database.get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM tickets")
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@bp.route("/users", methods=["GET"])
@login_required
@admin_required
def api_admin_list_users():
    """Получить список всех пользователей"""
    users = []
    for username, info in config.Config.USERS.items():
        user_data = {
            "username": username,
            "display_name": info.get("display_name", ""),
            "role": info.get("role", "agent"),
            "plan": info.get("plan", config.Config.DEFAULT_PLAN),
            "is_admin": bool(info.get("is_admin", False)),
        }
        if info.get("role") == "agent":
            user_data["grade"] = info.get("grade", config.Config.DEFAULT_GRADE)
        users.append(user_data)
    

    users.sort(key=lambda x: x["username"])
    return jsonify({"users": users})

@bp.route("/users", methods=["POST"])
@login_required
@admin_required
def api_admin_create_user():
    """Создать нового пользователя"""
    data = request.get_json(force=True, silent=True) or {}
    
    username = (data.get("username") or "").strip().lower()
    display_name = (data.get("display_name") or "").strip()
    password = data.get("password") or ""
    role = (data.get("role") or "agent").strip()
    grade = data.get("grade")
    plan = (data.get("plan") or config.Config.DEFAULT_PLAN).strip().lower()
    is_admin = bool(data.get("is_admin", False))
    

    if not username:
        return jsonify({"error": "Логин обязателен"}), 400
    
    if not display_name:
        return jsonify({"error": "Имя отображаемое обязательно"}), 400
    
    if not password:
        return jsonify({"error": "Пароль обязателен"}), 400
    
    if len(password) < 4:
        return jsonify({"error": "Пароль должен быть не менее 4 символов"}), 400
    
    if role not in ("admin", "agent"):
        return jsonify({"error": "Роль должна быть 'admin' или 'agent'"}), 400

    if plan not in ("pro", "business", "enterprise"):
        return jsonify({"error": "Неверный тариф"}), 400
    
    if role == "agent" and grade and grade not in config.Config.GRADES:
        return jsonify({"error": f"Неверный грейд. Доступные: {', '.join(config.Config.GRADES.keys())}"}), 400
    

    if username in config.Config.USERS:
        return jsonify({"error": "Пользователь с таким логином уже существует"}), 400
    

    for existing_username, existing_info in config.Config.USERS.items():
        if existing_info.get("display_name") == display_name:
            return jsonify({"error": "Пользователь с таким именем уже существует"}), 400
    

    if create_user(username, display_name, password, role, grade, plan=plan, is_admin=is_admin):
        return jsonify({"ok": True, "message": f"Пользователь {username} создан"}), 201
    else:
        return jsonify({"error": "Ошибка при создании пользователя"}), 500

@bp.route("/users/<username>", methods=["PUT"])
@login_required
@admin_required
def api_admin_update_user(username):
    """Обновить данные пользователя"""
    if username not in config.Config.USERS:
        return jsonify({"error": "Пользователь не найден"}), 404
    
    data = request.get_json(force=True, silent=True) or {}
    
    display_name = data.get("display_name")
    password = data.get("password")
    role = data.get("role")
    grade = data.get("grade")
    plan = data.get("plan")
    is_admin = data.get("is_admin")
    

    if display_name is not None:
        display_name = display_name.strip()
        if not display_name:
            return jsonify({"error": "Имя отображаемое не может быть пустым"}), 400
        

        for existing_username, existing_info in config.Config.USERS.items():
            if existing_username != username and existing_info.get("display_name") == display_name:
                return jsonify({"error": "Пользователь с таким именем уже существует"}), 400
    
    if password is not None:
        if len(password) < 4:
            return jsonify({"error": "Пароль должен быть не менее 4 символов"}), 400
    
    if role is not None and role not in ("admin", "agent"):
        return jsonify({"error": "Роль должна быть 'admin' или 'agent'"}), 400
    
    if grade is not None and grade not in config.Config.GRADES:
        return jsonify({"error": f"Неверный грейд. Доступные: {', '.join(config.Config.GRADES.keys())}"}), 400

    if plan is not None and plan not in ("pro", "business", "enterprise"):
        return jsonify({"error": "Неверный тариф"}), 400
    

    if update_user(username, display_name, password, role, grade, plan=plan, is_admin=is_admin):
        return jsonify({"ok": True, "message": f"Пользователь {username} обновлен"})
    else:
        return jsonify({"error": "Ошибка при обновлении пользователя"}), 500

@bp.route("/users/<username>", methods=["DELETE"])
@login_required
@admin_required
def api_admin_delete_user(username):
    """Удалить пользователя"""
    if username not in config.Config.USERS:
        return jsonify({"error": "Пользователь не найден"}), 404
    

    from flask import session
    current_user = session.get("user", {}).get("username")
    if username == current_user:
        return jsonify({"error": "Нельзя удалить самого себя"}), 400
    

    if delete_user(username):
        return jsonify({"ok": True, "message": f"Пользователь {username} удален"})
    else:
        return jsonify({"error": "Ошибка при удалении пользователя"}), 500


