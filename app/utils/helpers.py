import json
import os
from datetime import datetime
from app import config

def now_msk():
    """Возвращает текущее время в московском часовом поясе (timezone-aware)"""
    return datetime.now(config.Config.TZ)
    
def now_msk_iso():
    """Возвращает текущее время в МСК в ISO формате"""
    return now_msk().isoformat()

def parse_msk_datetime(iso_string):
    """
    Парсит ISO строку и возвращает datetime в московском часовом поясе.
    Если в строке нет информации о часовом поясе, считает что это МСК.
    """
    if not iso_string:
        return None
    try:
        dt = datetime.fromisoformat(iso_string)

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=config.Config.TZ)
        else:

            dt = dt.astimezone(config.Config.TZ)
        return dt
    except (ValueError, AttributeError):
        return None

def username_to_display(username):
    u = config.Config.USERS.get(username)
    return u["display_name"] if u else username

def display_to_username(display_name):
    for username, info in config.Config.USERS.items():
        if info["display_name"] == display_name:
            return username
    return None

def save_users_to_file():
    """
    Сохраняет всех пользователей из config.Config.USERS в файл users.json.
    Возвращает True если успешно, False если ошибка.
    """
    try:
        with open(config.Config._users_file, 'w', encoding='utf-8') as f:
            json.dump(config.Config.USERS, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"Не удалось сохранить пользователей в файл: {e}")
        return False

def update_user_password(username, new_password):
    """
    Обновляет пароль пользователя в конфигурации и сохраняет в JSON файл.
    Возвращает True если успешно, False если пользователь не найден.
    """
    if username not in config.Config.USERS:
        return False
    

    config.Config.USERS[username]["password"] = new_password
    

    saved = save_users_to_file()
    if saved:
        from app.utils.plan_access import persist_user_profile
        persist_user_profile(username)
    return saved

def create_user(username, display_name, password, role="agent", grade=None, plan=None, is_admin=None):
    """
    Создает нового пользователя в конфигурации и сохраняет в JSON файл.
    Возвращает True если успешно, False если пользователь уже существует.
    """
    if username in config.Config.USERS:
        return False
    
    if plan is None:
        plan = config.Config.DEFAULT_PLAN

    # Demo-правило: первый пользователь или admin@admin.com становится админом.
    if is_admin is None:
        is_first_user = len(config.Config.USERS) == 0
        is_admin = bool(is_first_user or username == "admin@admin.com" or role == "admin")

    user_data = {
        "display_name": display_name,
        "password": password,
        "role": role,
        "plan": plan,
        "is_admin": bool(is_admin),
    }
    

    if role == "agent" and grade:
        user_data["grade"] = grade
    elif role == "agent":
        user_data["grade"] = config.Config.DEFAULT_GRADE
    

    config.Config.USERS[username] = user_data
    

    if role in ("agent", "duty"):
        config.Config.EMPLOYEES = [
            u["display_name"]
            for u in config.Config.USERS.values()
            if u.get("role") in ("agent", "duty")
        ]
    

    saved = save_users_to_file()
    if saved:
        from app.utils.plan_access import persist_user_profile
        persist_user_profile(username)
    return saved

def update_user(username, display_name=None, password=None, role=None, grade=None, plan=None, is_admin=None):
    """
    Обновляет данные пользователя в конфигурации и сохраняет в JSON файл.
    Возвращает True если успешно, False если пользователь не найден.
    """
    if username not in config.Config.USERS:
        return False
    

    if display_name is not None:
        config.Config.USERS[username]["display_name"] = display_name
    
    if password is not None:
        config.Config.USERS[username]["password"] = password
    
    if role is not None:
        config.Config.USERS[username]["role"] = role

        if role != "agent" and "grade" in config.Config.USERS[username]:
            del config.Config.USERS[username]["grade"]

    if plan is not None:
        config.Config.USERS[username]["plan"] = plan

    if is_admin is not None:
        config.Config.USERS[username]["is_admin"] = bool(is_admin)
    

    if role == "agent" or (role is None and config.Config.USERS[username].get("role") == "agent"):
        if grade is not None:
            config.Config.USERS[username]["grade"] = grade
        elif "grade" not in config.Config.USERS[username]:
            config.Config.USERS[username]["grade"] = config.Config.DEFAULT_GRADE
    

    config.Config.EMPLOYEES = [
        u["display_name"]
        for u in config.Config.USERS.values()
        if u.get("role") in ("agent", "duty")
    ]
    

    return save_users_to_file()

def delete_user(username):
    """
    Удаляет пользователя из конфигурации и сохраняет в JSON файл.
    Возвращает True если успешно, False если пользователь не найден.
    """
    if username not in config.Config.USERS:
        return False
    

    del config.Config.USERS[username]
    

    config.Config.EMPLOYEES = [
        u["display_name"]
        for u in config.Config.USERS.values()
        if u.get("role") in ("agent", "duty")
    ]
    

    saved = save_users_to_file()
    if saved:
        from app.models import database
        conn = None
        try:
            conn = database.get_db()
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("DELETE FROM user_profiles WHERE username = ?", (username,))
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
    return saved
