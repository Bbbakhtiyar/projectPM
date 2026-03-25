import logging
from datetime import timedelta
from app.utils.helpers import now_msk
from app import config

logger = logging.getLogger(__name__)

def choose_employee_for_auto_assign(conn):
    """
    Выбирает сотрудника для автоназначения.
    Приоритет: online (last_seen <= 90 сек) и available=1, с наименьшим числом активных тикетов.
    """
    cur = conn.cursor()
    now = now_msk()
    threshold = (now - timedelta(seconds=config.Config.ONLINE_TIMEOUT_SECONDS)).isoformat()

    # Берём online и доступных сотрудников
    cur.execute(
        """
        SELECT username FROM presence
        WHERE last_seen >= ?
          AND available = 1
        """,
        (threshold,),
    )
    online_users = [row["username"] for row in cur.fetchall()]

    if not online_users:
        return None

    # Из online берём тех, кто есть в USERS с ролью agent/duty
    candidates = [
        u for u in online_users
        if config.Config.USERS.get(u, {}).get("role") in ("agent", "duty")
    ]

    if not candidates:
        return None

    # Считаем активные тикеты у каждого кандидата
    workload = {}
    for username in candidates:
        display_name = config.Config.USERS[username].get("display_name", username)
        cur.execute(
            """
            SELECT COUNT(*) as cnt FROM tickets
            WHERE assigned_to = ?
              AND status = 'in_progress'
            """,
            (display_name,),
        )
        row = cur.fetchone()
        workload[display_name] = row["cnt"] if row else 0

    # Выбираем с наименьшей нагрузкой
    chosen = min(workload, key=workload.get)
    logger.debug(f"Auto-assign workload: {workload} → chosen: {chosen}")
    return chosen