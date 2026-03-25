from functools import wraps
from flask import session, request, jsonify, redirect, url_for

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Не авторизован"}), 401
            return redirect(url_for("auth.login", next=request.path))
        return f(*args, **kwargs)
    return wrapper
    
def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = session.get("user")
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Не авторизован"}), 401
            return redirect(url_for("auth.login", next=request.path))
        if user.get("role") != "admin":
            if request.path.startswith("/api/"):
                return jsonify({"error": "Доступ запрещён"}), 403
            return "Доступ запрещён — нужны права администратора", 403
        return f(*args, **kwargs)
    return wrapper


