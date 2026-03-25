import os
import json
from zoneinfo import ZoneInfo

class Config:

    SECRET_KEY = os.environ.get('SECRET_KEY') or "CHANGE_ME_TO_RANDOM_SECRET_KEY"
    DB_PATH = os.environ.get('DB_PATH') or "support_kanban.db"

    TZ = ZoneInfo("Europe/Moscow")
    ONLINE_TIMEOUT_SECONDS = 90
    

    GRADES = {
        "trainee": "Стажер",
        "specialist": "Специалист",
        "senior_specialist": "Старший специалист",
        "expert": "Эксперт"
    }
    

    GRADE_HIERARCHY = {
        "trainee": 1,
        "specialist": 2,
        "senior_specialist": 3,
        "expert": 4
    }
    

    DEFAULT_GRADE = "specialist"
    


    _default_users = {
        "admin": {"display_name": "Admin", "password": "333", "role": "admin"},
        "gleb": {"display_name": "Глеб", "password": "tedH0bQ1", "role": "agent", "grade": "senior_specialist"},
        "ulybek": {"display_name": "Улыбек", "password": "kXYwF9yi", "role": "agent", "grade": "specialist"},
        "dmitry": {"display_name": "Дмитрий", "password": "alu5pNf2", "role": "agent", "grade": "specialist"},
        "bakhtiyar": {"display_name": "Бахтияр", "password": "6949zKhr", "role": "agent", "grade": "specialist"},
        "islamnur": {"display_name": "Исламнур", "password": "1Mhtb5Uh", "role": "agent", "grade": "specialist"},
        "nikita": {"display_name": "Никита", "password": "5CL1zpR3", "role": "agent", "grade": "specialist"},
        "oraz": {"display_name": "Ораз", "password": "pQ8XPumB", "role": "agent", "grade": "specialist"},
        "sanzhar": {"display_name": "Санжар", "password": "370tsNKW", "role": "agent", "grade": "specialist"},
        "vadim": {"display_name": "Вадим", "password": "vadim2024", "role": "agent", "grade": "specialist"},
    }
    

    _users_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'users.json')
    

    if os.path.exists(_users_file):
        try:
            with open(_users_file, 'r', encoding='utf-8') as f:
                USERS = json.load(f)
        except Exception:
            USERS = _default_users.copy()
    else:
        USERS = _default_users.copy()
    

    EMPLOYEES = [
        u["display_name"]
        for u in USERS.values()
        if u.get("role") in ("agent", "duty")
    ]
    

    @staticmethod
    def get_user_grade(username):
        """Получить грейд пользователя по username"""
        user_info = Config.USERS.get(username, {})
        return user_info.get("grade", Config.DEFAULT_GRADE)
    
    @staticmethod
    def get_user_grade_by_display_name(display_name):
        """Получить грейд пользователя по display_name"""
        for username, info in Config.USERS.items():
            if info.get("display_name") == display_name:
                return info.get("grade", Config.DEFAULT_GRADE)
        return Config.DEFAULT_GRADE
    
    @staticmethod
    def can_escalate_to(from_grade, to_grade):
        """Проверка, может ли специалист эскалировать задачу к более высокому грейду"""
        from_level = Config.GRADE_HIERARCHY.get(from_grade, 0)
        to_level = Config.GRADE_HIERARCHY.get(to_grade, 0)

        if from_grade == "specialist":
            return to_grade in ("senior_specialist", "expert")
        return to_level > from_level
