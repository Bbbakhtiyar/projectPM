import time
import logging
from datetime import timedelta
from app.models import database
from app.utils.helpers import now_msk, now_msk_iso
from app.utils.assignment import choose_employee_for_auto_assign
from app import config

logger = logging.getLogger(__name__)

def start_worker():
    """
    Фоновый воркер: каждые 60 секунд проверяет задачи,
    которые 10+ минут в статусе 'new' и без исполнителя,
    и кидает их на сотрудника (сначала на online, если есть).
    """
    while True:
        conn = None
        try:
            conn = database.get_db()

            conn.execute("PRAGMA busy_timeout = 5000")
            cur = conn.cursor()

            now = now_msk()
            threshold = now - timedelta(minutes=10)

            cur.execute(
                """
                SELECT * FROM tickets
                WHERE status = 'new'
                  AND (assigned_to IS NULL OR assigned_to = '')
                  AND datetime(created_at) <= datetime(?)
                """,
                (threshold.isoformat(),),
            )
            stale_tickets = cur.fetchall()

            if stale_tickets:
                for t in stale_tickets:
                    employee = choose_employee_for_auto_assign(conn)
                    if not employee:
                        logger.debug(f"Ticket {t['id']} skipped — no online employees currently")
                        continue


                    employee_grade = config.Config.get_user_grade_by_display_name(employee)
                    if employee_grade == "expert":
                        work_status = "waiting_expert"
                    elif employee_grade == "senior_specialist":
                        work_status = "waiting_senior"
                    else:
                        work_status = "active"




                    cur.execute(
                        """
                        UPDATE tickets
                        SET status = 'in_progress',
                            assigned_to = ?,
                            assigned_at = ?,
                            assignment_type = 'auto',
                            escalation_status = NULL,
                            work_status = ?,
                            last_activity = ?
                        WHERE id = ?
                        """,
                        (employee, now.isoformat(), work_status, now.isoformat(), t["id"]),
                    )
                    logger.info(f"Ticket {t['id']} assigned to {employee} (grade: {employee_grade}, work_status: {work_status})")

                conn.commit()
        except Exception as e:
            logger.error(f"AUTO_ASSIGN ERROR: {e}", exc_info=True)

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

        time.sleep(60)


