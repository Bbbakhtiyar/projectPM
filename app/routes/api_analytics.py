import sqlite3
from datetime import timedelta
from collections import defaultdict
from io import BytesIO
from flask import Blueprint, jsonify, request, send_file
from app.utils.auth import login_required
from app.models import database
from app.utils.helpers import now_msk, parse_msk_datetime, username_to_display
from app import config
from app.utils.plan_access import get_user_limits, required_plan_for_feature, upgrade_required_response

bp = Blueprint('api_analytics', __name__, url_prefix='/api/analytics')


@bp.before_request
def analytics_plan_guard():
    # session читается внутри login_required в endpoint; здесь используем flask.session напрямую.
    from flask import session as flask_session

    session_user = flask_session.get("user")
    if not session_user:
        return None

    limits = get_user_limits(session_user)
    endpoint_name = request.endpoint or ""

    if endpoint_name.endswith(".export_excel") or endpoint_name.endswith("export_excel"):
        if not limits.get("can_export", False):
            return upgrade_required_response("can_export", required_plan_for_feature("can_export"))
    else:
        if not limits.get("can_see_analytics", False):
            return upgrade_required_response("can_see_analytics", required_plan_for_feature("can_see_analytics"))

    return None


def get_date_filter(days):
    """Возвращает начальную дату для фильтрации (days дней назад)"""
    if days:
        start_date = (now_msk() - timedelta(days=days)).date()
        return start_date.isoformat()
    return None


@bp.route("/overview")
@login_required
def api_analytics_overview():
    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()


        cur.execute("SELECT COUNT(*) FROM tickets")
        total_tickets = cur.fetchone()[0]


        cur.execute("""
            SELECT COUNT(*) FROM tickets
            WHERE status IN ('new', 'in_progress')
        """)
        open_tickets = cur.fetchone()[0]


        today = now_msk().date().isoformat()
        cur.execute("""
            SELECT COUNT(*) FROM tickets
            WHERE status = 'closed'
              AND date(closed_at) = ?
        """, (today,))
        closed_today = cur.fetchone()[0]


        now = now_msk()
        cur.execute("SELECT last_seen FROM presence")
        online_count = 0
        for r in cur.fetchall():
            if not r["last_seen"]:
                continue
            last = parse_msk_datetime(r["last_seen"])
            if last and (now - last).total_seconds() <= config.Config.ONLINE_TIMEOUT_SECONDS:
                online_count += 1

        return jsonify({
            "total_tickets": total_tickets,
            "open_tickets": open_tickets,
            "closed_today": closed_today,
            "online_employees": online_count
        })
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при получении данных"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

def get_admin_display_names():
    """Возвращает список display_name всех администраторов"""
    admin_names = []
    for username, info in config.Config.USERS.items():
        if info.get("role") == "admin":
            admin_names.append(info.get("display_name"))
    return admin_names


@bp.route("/tickets_by_day")
@login_required
def api_analytics_tickets_by_day():
    days = request.args.get('days', type=int, default=None)
    date_filter = get_date_filter(days) if days else None
    
    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()


        query = """
            SELECT date(created_at) as day, COUNT(*) as cnt
            FROM tickets
            GROUP BY date(created_at)
            ORDER BY day
        """
        if date_filter:
            query = f"""
                SELECT date(created_at) as day, COUNT(*) as cnt
                FROM tickets
                WHERE date(created_at) >= '{date_filter}'
                GROUP BY date(created_at)
                ORDER BY day
            """
        cur.execute(query)
        created = cur.fetchall()


        query = """
            SELECT date(closed_at) as day, COUNT(*) as cnt
            FROM tickets
            WHERE status = 'closed'
            GROUP BY date(closed_at)
            ORDER BY day
        """
        if date_filter:
            query = f"""
                SELECT date(closed_at) as day, COUNT(*) as cnt
                FROM tickets
                WHERE status = 'closed' AND date(closed_at) >= '{date_filter}'
                GROUP BY date(closed_at)
                ORDER BY day
            """
        cur.execute(query)
        closed = cur.fetchall()

        return jsonify({
            "created": [{"day": r["day"], "count": r["cnt"]} for r in created],
            "closed": [{"day": r["day"], "count": r["cnt"]} for r in closed],
        })
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при получении данных"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

@bp.route("/by_employee")
@login_required
def api_analytics_by_employee():
    days = request.args.get('days', type=int, default=None)
    date_filter = get_date_filter(days) if days else None
    
    conn = database.get_db()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()


    admin_names = get_admin_display_names()
    admin_filter = " AND assigned_to NOT IN (" + ",".join(["?"] * len(admin_names)) + ")" if admin_names else ""
    
    query = """
        SELECT assigned_to as employee, COUNT(*) as cnt
        FROM tickets
        WHERE status = 'in_progress'
          AND assigned_to IS NOT NULL
          AND assigned_to != ''
    """ + admin_filter + """
        GROUP BY assigned_to
    """
    query_params = list(admin_names) if admin_names else []
    if date_filter:
        query = """
            SELECT assigned_to as employee, COUNT(*) as cnt
            FROM tickets
            WHERE status = 'in_progress'
              AND assigned_to IS NOT NULL
              AND assigned_to != ''
              AND date(created_at) >= ?
        """ + admin_filter + """
            GROUP BY assigned_to
        """
        query_params = [date_filter] + list(admin_names) if admin_names else [date_filter]
    cur.execute(query, query_params)
    in_progress = {r["employee"]: r["cnt"] for r in cur.fetchall()}

    admin_filter_closed = " AND closed_by NOT IN (" + ",".join(["?"] * len(admin_names)) + ")" if admin_names else ""
    query = """
        SELECT closed_by as employee, COUNT(*) as cnt
        FROM tickets
        WHERE status = 'closed'
          AND closed_by IS NOT NULL
          AND closed_by != ''
    """ + admin_filter_closed + """
        GROUP BY closed_by
    """
    query_params_closed = list(admin_names) if admin_names else []
    if date_filter:
        query = """
            SELECT closed_by as employee, COUNT(*) as cnt
            FROM tickets
            WHERE status = 'closed'
              AND closed_by IS NOT NULL
              AND closed_by != ''
              AND date(closed_at) >= ?
        """ + admin_filter_closed + """
            GROUP BY closed_by
        """
        query_params_closed = [date_filter] + list(admin_names) if admin_names else [date_filter]
    cur.execute(query, query_params_closed)
    closed = {r["employee"]: r["cnt"] for r in cur.fetchall()}

    employees = sorted(set(in_progress.keys()) | set(closed.keys()))

    conn.close()

    return jsonify({
        "employees": employees,
        "in_progress": [in_progress.get(e, 0) for e in employees],
        "closed": [closed.get(e, 0) for e in employees],
    })

@bp.route("/avg_close_time")
@login_required
def api_analytics_avg_close_time():
    conn = database.get_db()
    cur = conn.cursor()

    cur.execute("""
        SELECT created_at, closed_at
        FROM tickets
        WHERE status = 'closed'
          AND created_at IS NOT NULL
          AND closed_at IS NOT NULL
    """)

    total_seconds = 0
    count = 0

    for r in cur.fetchall():
        created = parse_msk_datetime(r["created_at"])
        closed = parse_msk_datetime(r["closed_at"])
        if created and closed:
            diff = (closed - created).total_seconds()
            if diff > 0:
                total_seconds += diff
                count += 1

    conn.close()

    avg_minutes = round((total_seconds / count) / 60, 1) if count else 0

    return jsonify({
        "avg_close_minutes": avg_minutes,
        "tickets_count": count
    })

@bp.route("/sla_by_employee")
@login_required
def api_analytics_sla_by_employee():
    days = request.args.get('days', type=int, default=None)
    date_filter = get_date_filter(days) if days else None
    
    conn = database.get_db()
    cur = conn.cursor()

    admin_names = get_admin_display_names()
    admin_filter = " AND closed_by NOT IN (" + ",".join(["?"] * len(admin_names)) + ")" if admin_names else ""
    
    query = """
        SELECT closed_by, created_at, closed_at
        FROM tickets
        WHERE status = 'closed'
          AND closed_by IS NOT NULL
          AND created_at IS NOT NULL
          AND closed_at IS NOT NULL
    """ + admin_filter
    query_params = list(admin_names) if admin_names else []
    if date_filter:
        query = """
            SELECT closed_by, created_at, closed_at
            FROM tickets
            WHERE status = 'closed'
              AND closed_by IS NOT NULL
              AND created_at IS NOT NULL
              AND closed_at IS NOT NULL
              AND date(closed_at) >= ?
        """ + admin_filter
        query_params = [date_filter] + list(admin_names) if admin_names else [date_filter]
    cur.execute(query, query_params)

    stats = {}

    for r in cur.fetchall():
        employee = r["closed_by"]

        if employee in admin_names:
            continue
        created = parse_msk_datetime(r["created_at"])
        closed = parse_msk_datetime(r["closed_at"])
        
        if not created or not closed:
            continue
            
        diff = (closed - created).total_seconds()

        if diff <= 0:
            continue

        if employee not in stats:
            stats[employee] = {"total": 0, "count": 0}

        stats[employee]["total"] += diff
        stats[employee]["count"] += 1

    conn.close()

    result = []
    for employee, s in stats.items():
        avg_minutes = round((s["total"] / s["count"]) / 60, 1)
        result.append({
            "employee": employee,
            "avg_minutes": avg_minutes,
            "tickets": s["count"]
        })


    result.sort(key=lambda x: x["avg_minutes"])

    return jsonify(result)


@bp.route("/online_by_day")
@login_required
def api_analytics_online_by_day():
    """Детальная статистика онлайн сотрудников по дням с временем онлайн"""
    days = request.args.get('days', type=int, default=None)
    date_filter = get_date_filter(days) if days else None
    
    conn = database.get_db()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    

    admin_usernames = [username for username, info in config.Config.USERS.items() if info.get("role") == "admin"]
    admin_filter = " AND username NOT IN (" + ",".join(["?"] * len(admin_usernames)) + ")" if admin_usernames else ""
    

    query = """
        SELECT username, activity_date, first_seen, last_seen
        FROM daily_activity
        WHERE first_seen IS NOT NULL AND last_seen IS NOT NULL
    """ + admin_filter
    query_params = list(admin_usernames) if admin_usernames else []
    
    if date_filter:
        query += " AND activity_date >= ?"
        query_params.append(date_filter)
    
    cur.execute(query, query_params)
    rows = cur.fetchall()
    conn.close()
    

    days_data = defaultdict(lambda: {"employees": [], "count": 0})
    
    for r in rows:
        username = r["username"]
        activity_date = r["activity_date"]
        first_seen_str = r["first_seen"]
        last_seen_str = r["last_seen"]
        
        if not first_seen_str or not last_seen_str:
            continue
        

        first_seen_dt = parse_msk_datetime(first_seen_str)
        last_seen_dt = parse_msk_datetime(last_seen_str)
        
        if not first_seen_dt or not last_seen_dt:
            continue
        

        time_diff_seconds = (last_seen_dt - first_seen_dt).total_seconds()


        time_online_seconds = max(time_diff_seconds, 15)
        time_online_hours = time_online_seconds / 3600
        time_online_hours_rounded = round(time_online_hours, 1)
        
        display_name = username_to_display(username)
        

        if display_name not in [emp["name"] for emp in days_data[activity_date]["employees"]]:
            days_data[activity_date]["employees"].append({
                "name": display_name,
                "hours_online": time_online_hours_rounded,
                "last_seen": last_seen_str
            })
            days_data[activity_date]["count"] = len(days_data[activity_date]["employees"])
    

    result = []
    for day in sorted(days_data.keys()):

        employees_sorted = sorted(days_data[day]["employees"], key=lambda x: x["hours_online"], reverse=True)
        result.append({
            "day": day,
            "count": days_data[day]["count"],
            "employees": employees_sorted
        })
    
    return jsonify(result)


@bp.route("/employee_rating")
@login_required
def api_analytics_employee_rating():
    """Рейтинг сотрудников по количеству закрытых тикетов"""
    days = request.args.get('days', type=int, default=None)
    date_filter = get_date_filter(days) if days else None
    
    conn = database.get_db()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    admin_names = get_admin_display_names()
    admin_filter = " AND closed_by NOT IN (" + ",".join(["?"] * len(admin_names)) + ")" if admin_names else ""
    
    query = """
        SELECT closed_by as employee, COUNT(*) as cnt
        FROM tickets
        WHERE status = 'closed'
          AND closed_by IS NOT NULL
          AND closed_by != ''
    """ + admin_filter + """
        GROUP BY closed_by
        ORDER BY cnt DESC
    """
    query_params = list(admin_names) if admin_names else []
    if date_filter:
        query = """
            SELECT closed_by as employee, COUNT(*) as cnt
            FROM tickets
            WHERE status = 'closed'
              AND closed_by IS NOT NULL
              AND closed_by != ''
              AND date(closed_at) >= ?
        """ + admin_filter + """
            GROUP BY closed_by
            ORDER BY cnt DESC
        """
        query_params = [date_filter] + list(admin_names) if admin_names else [date_filter]
    cur.execute(query, query_params)
    
    result = []
    rank = 1
    for r in cur.fetchall():
        result.append({
            "rank": rank,
            "employee": r["employee"],
            "closed_count": r["cnt"]
        })
        rank += 1
    
    conn.close()
    return jsonify(result)


def apply_date_filter(query, date_field, date_filter):
    """Добавляет фильтр по дате к SQL запросу"""
    if date_filter:
        return query.replace("WHERE", f"WHERE date({date_field}) >= '{date_filter}' AND")
    return query


@bp.route("/export_excel")
@login_required
def api_analytics_export_excel():
    """Экспорт аналитики в Excel с фильтрацией по периоду"""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        return jsonify({"error": "Библиотека openpyxl не установлена. Установите её командой: pip install openpyxl"}), 500
    
    try:
        days = request.args.get('days', type=int, default=None)
        
        if days not in [7, 14, 30, None]:
            return jsonify({"error": "Некорректный период. Используйте 7, 14 или 30 дней"}), 400
        
        date_filter = get_date_filter(days) if days else None
        
        conn = database.get_db()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        
        wb = Workbook()
        wb.remove(wb.active)
        

        ws1 = wb.create_sheet("Общая статистика")
        

        ws1['A1'] = "Общая статистика техподдержки"
        ws1['A1'].font = Font(bold=True, size=14)
        if date_filter:
            period_name = {7: "7 дней", 14: "14 дней", 30: "30 дней"}.get(days)
            ws1['A2'] = f"Период: последние {period_name}"
        
        row = 4
        

        query = "SELECT COUNT(*) FROM tickets"
        if date_filter:
            query = f"SELECT COUNT(*) FROM tickets WHERE date(created_at) >= '{date_filter}'"
        cur.execute(query)
        total_tickets = cur.fetchone()[0]
        
        ws1[f'A{row}'] = "Всего тикетов"
        ws1[f'B{row}'] = total_tickets
        row += 1
        

        query = "SELECT COUNT(*) FROM tickets WHERE status IN ('new', 'in_progress')"
        if date_filter:
            query = f"SELECT COUNT(*) FROM tickets WHERE status IN ('new', 'in_progress') AND date(created_at) >= '{date_filter}'"
        cur.execute(query)
        open_tickets = cur.fetchone()[0]
        
        ws1[f'A{row}'] = "Открытые тикеты"
        ws1[f'B{row}'] = open_tickets
        row += 1
        

        query = "SELECT COUNT(*) FROM tickets WHERE status = 'closed'"
        if date_filter:
            query = f"SELECT COUNT(*) FROM tickets WHERE status = 'closed' AND date(closed_at) >= '{date_filter}'"
        cur.execute(query)
        closed_tickets = cur.fetchone()[0]
        
        ws1[f'A{row}'] = "Закрытые тикеты"
        ws1[f'B{row}'] = closed_tickets
        row += 2
        

        ws2 = wb.create_sheet("Тикеты по дням")
        ws2['A1'] = "Дата"
        ws2['B1'] = "Создано"
        ws2['C1'] = "Закрыто"
        

        for cell in ['A1', 'B1', 'C1']:
            ws2[cell].font = Font(bold=True)
            ws2[cell].fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
            ws2[cell].font = Font(bold=True, color="FFFFFF")
            ws2[cell].alignment = Alignment(horizontal="center")
        
        query = """
            SELECT date(created_at) as day, COUNT(*) as cnt
            FROM tickets
            GROUP BY date(created_at)
            ORDER BY day
        """
        if date_filter:
            query = f"""
                SELECT date(created_at) as day, COUNT(*) as cnt
                FROM tickets
                WHERE date(created_at) >= '{date_filter}'
                GROUP BY date(created_at)
                ORDER BY day
            """
        cur.execute(query)
        created_rows = cur.fetchall()
        created_map = {}
        for r in created_rows:
            day = r["day"]
            if day:

                try:
                    from datetime import datetime
                    if isinstance(day, datetime):
                        day = day.date().isoformat()
                    elif hasattr(day, 'date'):
                        day = day.date().isoformat()
                    elif not isinstance(day, str):
                        day = str(day)

                    if isinstance(day, str):
                        day = day.split(' ')[0].split('T')[0]
                except Exception:
                    day = str(day).split(' ')[0].split('T')[0]
                created_map[str(day)] = r["cnt"]
        
        query = """
            SELECT date(closed_at) as day, COUNT(*) as cnt
            FROM tickets
            WHERE status = 'closed' AND closed_at IS NOT NULL
            GROUP BY date(closed_at)
            ORDER BY day
        """
        if date_filter:
            query = f"""
                SELECT date(closed_at) as day, COUNT(*) as cnt
                FROM tickets
                WHERE status = 'closed' AND closed_at IS NOT NULL AND date(closed_at) >= '{date_filter}'
                GROUP BY date(closed_at)
                ORDER BY day
            """
        cur.execute(query)
        closed_rows = cur.fetchall()
        closed_map = {}
        for r in closed_rows:
            day = r["day"]
            if day:

                try:
                    from datetime import datetime
                    if isinstance(day, datetime):
                        day = day.date().isoformat()
                    elif hasattr(day, 'date'):
                        day = day.date().isoformat()
                    elif not isinstance(day, str):
                        day = str(day)

                    if isinstance(day, str):
                        day = day.split(' ')[0].split('T')[0]
                except Exception:
                    day = str(day).split(' ')[0].split('T')[0]
                closed_map[str(day)] = r["cnt"]
        

        if not isinstance(created_map, dict):
            created_map = {}
        if not isinstance(closed_map, dict):
            closed_map = {}
        
        all_days = sorted(set(created_map.keys()) | set(closed_map.keys()))
        
        row = 2
        for day in all_days:
            ws2[f'A{row}'] = day
            ws2[f'B{row}'] = created_map.get(day, 0)
            ws2[f'C{row}'] = closed_map.get(day, 0)
            row += 1
        

        ws3 = wb.create_sheet("По сотрудникам")
        ws3['A1'] = "Сотрудник"
        ws3['B1'] = "В работе"
        ws3['C1'] = "Закрыто"
        ws3['D1'] = "Всего закрыто"
        ws3['E1'] = "Среднее время закрытия (мин)"
        
        for cell in ['A1', 'B1', 'C1', 'D1', 'E1']:
            ws3[cell].font = Font(bold=True)
            ws3[cell].fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
            ws3[cell].font = Font(bold=True, color="FFFFFF")
            ws3[cell].alignment = Alignment(horizontal="center")
        

        admin_names_excel = get_admin_display_names()
        admin_filter_excel = " AND assigned_to NOT IN (" + ",".join(["?"] * len(admin_names_excel)) + ")" if admin_names_excel else ""
        
        query = """
            SELECT assigned_to as employee, COUNT(*) as cnt
            FROM tickets
            WHERE status = 'in_progress'
              AND assigned_to IS NOT NULL
              AND assigned_to != ''
        """ + admin_filter_excel + """
            GROUP BY assigned_to
        """
        query_params_excel = list(admin_names_excel) if admin_names_excel else []
        if date_filter:
            query = """
                SELECT assigned_to as employee, COUNT(*) as cnt
                FROM tickets
                WHERE status = 'in_progress'
                  AND assigned_to IS NOT NULL
                  AND assigned_to != ''
                  AND date(created_at) >= ?
            """ + admin_filter_excel + """
                GROUP BY assigned_to
            """
            query_params_excel = [date_filter] + list(admin_names_excel) if admin_names_excel else [date_filter]
        cur.execute(query, query_params_excel)
        in_progress = {r["employee"]: r["cnt"] for r in cur.fetchall()}
        

        admin_filter_closed_excel = " AND closed_by NOT IN (" + ",".join(["?"] * len(admin_names_excel)) + ")" if admin_names_excel else ""
        query = """
            SELECT closed_by as employee, COUNT(*) as cnt
            FROM tickets
            WHERE status = 'closed'
              AND closed_by IS NOT NULL
              AND closed_by != ''
        """ + admin_filter_closed_excel + """
            GROUP BY closed_by
        """
        query_params_closed_excel = list(admin_names_excel) if admin_names_excel else []
        if date_filter:
            query = """
                SELECT closed_by as employee, COUNT(*) as cnt
                FROM tickets
                WHERE status = 'closed'
                  AND closed_by IS NOT NULL
                  AND closed_by != ''
                  AND date(closed_at) >= ?
            """ + admin_filter_closed_excel + """
                GROUP BY closed_by
            """
            query_params_closed_excel = [date_filter] + list(admin_names_excel) if admin_names_excel else [date_filter]
        cur.execute(query, query_params_closed_excel)
        closed = {r["employee"]: r["cnt"] for r in cur.fetchall()}
        

        query = """
            SELECT closed_by, created_at, closed_at
            FROM tickets
            WHERE status = 'closed'
              AND closed_by IS NOT NULL
              AND created_at IS NOT NULL
              AND closed_at IS NOT NULL
        """ + admin_filter_closed_excel
        query_params_sla = list(admin_names_excel) if admin_names_excel else []
        if date_filter:
            query = """
                SELECT closed_by, created_at, closed_at
                FROM tickets
                WHERE status = 'closed'
                  AND closed_by IS NOT NULL
                  AND created_at IS NOT NULL
                  AND closed_at IS NOT NULL
                  AND date(closed_at) >= ?
            """ + admin_filter_closed_excel
            query_params_sla = [date_filter] + list(admin_names_excel) if admin_names_excel else [date_filter]
        cur.execute(query, query_params_sla)
        
        sla_stats = {}
        for r in cur.fetchall():
            employee = r["closed_by"]

            if employee in admin_names_excel:
                continue
            created_dt = parse_msk_datetime(r["created_at"])
            closed_dt = parse_msk_datetime(r["closed_at"])
            
            if not created_dt or not closed_dt:
                continue
                
            diff = (closed_dt - created_dt).total_seconds()
            if diff <= 0:
                continue

            if employee not in sla_stats:
                sla_stats[employee] = {"total": 0, "count": 0}

            sla_stats[employee]["total"] += diff
            sla_stats[employee]["count"] += 1
        
        employees = sorted(set(in_progress.keys()) | set(closed.keys()) | set(sla_stats.keys()))
        
        row = 2
        for emp in employees:
            ws3[f'A{row}'] = emp
            ws3[f'B{row}'] = in_progress.get(emp, 0)
            closed_count = closed.get(emp, 0)
            ws3[f'C{row}'] = closed_count
            ws3[f'D{row}'] = closed_count
            
            if emp in sla_stats:
                avg_minutes = round((sla_stats[emp]["total"] / sla_stats[emp]["count"]) / 60, 1)
                ws3[f'E{row}'] = avg_minutes
            else:
                ws3[f'E{row}'] = 0
            row += 1
        

        ws4 = wb.create_sheet("Детали тикетов")
        

        headers = [
            "№ Задачи",
            "Компания",
            "Дата создания",
            "Имя создавшего",
            "Грейд создавшего",
            "Дата и время передачи",
            "Дата и время закрытия",
            "Имя закрывшего",
            "Грейд закрывшего",
            "Решение стажера",
            "Текущая стадия задачи"
        ]
        
        for col_idx, header in enumerate(headers, start=1):
            cell = ws4.cell(row=1, column=col_idx)
            cell.value = header
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
            cell.font = Font(bold=True, color="FFFFFF")
            cell.alignment = Alignment(horizontal="center")
        

        query = """
            SELECT id, client, created_at, created_by, assigned_at, closed_at, closed_by,
                   trainee_resolution_type, trainee_resolved_with, work_status, status
            FROM tickets
            ORDER BY created_at DESC
        """
        if date_filter:
            query = f"""
                SELECT id, client, created_at, created_by, assigned_at, closed_at, closed_by,
                       trainee_resolution_type, trainee_resolved_with, work_status, status
                FROM tickets
                WHERE date(created_at) >= '{date_filter}'
                ORDER BY created_at DESC
            """
        cur.execute(query)
        tickets = cur.fetchall()
        
        row = 2
        for ticket in tickets:

            ws4[f'A{row}'] = ticket["id"]
            

            ws4[f'B{row}'] = ticket["client"] or ""
            

            ws4[f'C{row}'] = ticket["created_at"] or ""
            

            created_by = ticket["created_by"] or ""
            ws4[f'D{row}'] = created_by
            

            created_by_grade = ""
            if created_by:
                created_by_grade = config.Config.get_user_grade_by_display_name(created_by)
                created_by_grade_display = config.Config.GRADES.get(created_by_grade, created_by_grade)
                ws4[f'E{row}'] = created_by_grade_display
            else:
                ws4[f'E{row}'] = ""
            

            ws4[f'F{row}'] = ticket["assigned_at"] or ""
            

            ws4[f'G{row}'] = ticket["closed_at"] or ""
            

            closed_by = ticket["closed_by"] or ""
            ws4[f'H{row}'] = closed_by
            

            closed_by_grade = ""
            if closed_by:
                closed_by_grade = config.Config.get_user_grade_by_display_name(closed_by)
                closed_by_grade_display = config.Config.GRADES.get(closed_by_grade, closed_by_grade)
                ws4[f'I{row}'] = closed_by_grade_display
            else:
                ws4[f'I{row}'] = ""
            

            trainee_resolution = ""
            if ticket["trainee_resolution_type"]:
                if ticket["trainee_resolution_type"] == "solved_alone":
                    trainee_resolution = "Решил сам"
                elif ticket["trainee_resolution_type"] == "solved_with":
                    trainee_resolution = "Решил совместно с сотрудником"
                    if ticket["trainee_resolved_with"]:
                        trainee_resolution += ": " + ticket["trainee_resolved_with"]
                elif ticket["trainee_resolution_type"] == "transferred":
                    trainee_resolution = "Передал"
            ws4[f'J{row}'] = trainee_resolution
            

            work_status = ticket["work_status"] or ""
            status = ticket["status"] or ""
            stage = ""
            if status == "new":
                stage = "Новая"
            elif status == "in_progress":
                if work_status == "active":
                    stage = "Активно"
                elif work_status == "waiting_client":
                    stage = "Ожидание клиента"
                elif work_status == "waiting_senior":
                    stage = "Ожидание старшего"
                elif work_status == "waiting_expert":
                    stage = "Ожидание эксперта"
                else:
                    stage = "В работе"
            elif status == "closed":
                stage = "Закрыта"
            ws4[f'K{row}'] = stage
            
            row += 1
        

        for ws in [ws1, ws2, ws3, ws4]:
            for column in ws.columns:
                max_length = 0
                column_letter = column[0].column_letter
                for cell in column:
                    try:
                        if len(str(cell.value)) > max_length:
                            max_length = len(str(cell.value))
                    except:
                        pass
                adjusted_width = min(max_length + 2, 50)
                ws.column_dimensions[column_letter].width = adjusted_width
        
        conn.close()
        

        output = BytesIO()
        wb.save(output)
        output.seek(0)
        
        period_suffix = {7: "_7дней", 14: "_14дней", 30: "_30дней"}.get(days, "")
        filename = f"analytics{period_suffix}_{now_msk().strftime('%Y%m%d_%H%M%S')}.xlsx"
        
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        import traceback
        error_msg = str(e)
        traceback.print_exc()
        if 'conn' in locals():
            try:
                conn.close()
            except:
                pass
        return jsonify({"error": f"Ошибка при экспорте: {error_msg}"}), 500
