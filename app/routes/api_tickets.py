from flask import Blueprint, jsonify, request, session
from app.utils.auth import login_required
from app.models import database
from app.utils.helpers import now_msk_iso
from app import config
from app.plan_config import PLAN_LIMITS, PLAN_ORDER
from app.utils.plan_access import (
    get_user_limits,
    require_feature,
    required_plan_for_limit,
    upgrade_required_response,
)

bp = Blueprint('api_tickets', __name__, url_prefix='/api/tickets')


def _required_plan_for_priority(priority_level):
    for plan in PLAN_ORDER:
        levels = PLAN_LIMITS[plan].get("priority_levels", [])
        if priority_level in levels:
            return plan
    return PLAN_ORDER[-1]

@bp.route('', methods=['GET'])
@login_required
def list_tickets():
    conn = None
    rows = []
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()
        cur.execute("SELECT * FROM tickets ORDER BY datetime(created_at) DESC")
        rows = cur.fetchall()
    except Exception:

        rows = []
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    tickets = []
    for r in rows:
        try:
            ticket = {k: r[k] for k in r.keys()}

            if ticket.get('assigned_to'):
                assigned_grade = config.Config.get_user_grade_by_display_name(ticket['assigned_to'])
                ticket['assigned_to_grade'] = assigned_grade
            tickets.append(ticket)
        except Exception:

            continue
    
    return jsonify(tickets)

@bp.route('', methods=['POST'])
@login_required
def create_ticket():
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401
    
    data = request.get_json(force=True, silent=True) or {}
    source = data.get("source", "").strip()
    client = data.get("client", "").strip()
    description = data.get("description", "").strip()
    priority = data.get("priority", "normal")

    if priority == "high":
        # Backward compatibility со старым фронтом.
        priority = "urgent"

    if not description:
        return jsonify({"error": "Описание обязательно"}), 400

    if priority not in ("normal", "urgent", "critical"):
        priority = "normal"

    limits = get_user_limits(user)
    max_tickets = limits.get("max_tickets", -1)
    if max_tickets != -1:
        conn_limit = None
        try:
            conn_limit = database.get_db()
            conn_limit.execute("PRAGMA busy_timeout = 5000")
            cur_limit = conn_limit.cursor()
            cur_limit.execute("SELECT COUNT(*) FROM tickets")
            current_count = cur_limit.fetchone()[0]
            if current_count >= max_tickets:
                required_plan = required_plan_for_limit(
                    "max_tickets", user.get("plan", config.Config.DEFAULT_PLAN)
                )
                return upgrade_required_response("max_tickets", required_plan)
        finally:
            if conn_limit:
                try:
                    conn_limit.close()
                except:
                    pass

    allowed_levels = limits.get("priority_levels", ["normal"])
    if priority not in allowed_levels:
        required_plan = _required_plan_for_priority(priority)
        return upgrade_required_response("priority_levels", required_plan)

    now = now_msk_iso()
    created_by = user.get("display_name", "")

    conn = None
    ticket_id = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO tickets (source, client, description, priority, status, created_at, created_by)
            VALUES (?, ?, ?, ?, 'new', ?, ?)
            """,
            (source, client, description, priority, now, created_by),
        )
        conn.commit()
        ticket_id = cur.lastrowid
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при создании задачи"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    return jsonify({"id": ticket_id}), 201

@bp.route('/<int:ticket_id>/take', methods=['POST'])
@login_required
def take_ticket(ticket_id):
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401


    if user.get("role") == "admin":
        return jsonify({"error": "Администраторы не могут брать задачи. Используйте функцию 'Выдать'"}), 403

    display_name = user["display_name"]
    

    user_grade = config.Config.get_user_grade_by_display_name(display_name)
    if user_grade == "expert":
        work_status = "waiting_expert"
    elif user_grade == "senior_specialist":
        work_status = "waiting_senior"
    else:
        work_status = "active"

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()

        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({"error": "Задача не найдена"}), 404

        if row["status"] != "new":
            return jsonify({"error": "Задача уже в работе или закрыта"}), 400




        now = now_msk_iso()
        cur.execute(
            """
            UPDATE tickets
            SET status = 'in_progress',
                assigned_to = ?,
                assigned_at = ?,
                assignment_type = 'manual',
                escalation_status = NULL,
                work_status = ?,
                last_activity = ?
            WHERE id = ?
            """,
            (display_name, now, work_status, now, ticket_id),
        )
        conn.commit()
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при взятии задачи"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    return jsonify({"ok": True})


@bp.route('/<int:ticket_id>/assign', methods=['POST'])
@login_required
def assign_ticket(ticket_id):
    """Выдать задачу сотруднику (только для администраторов)"""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401


    if user.get("role") != "admin":
        return jsonify({"error": "Доступ запрещён. Только администраторы могут выдавать задачи"}), 403

    data = request.get_json(force=True, silent=True) or {}
    to_employee = data.get("to_employee", "").strip()

    if not to_employee:
        return jsonify({"error": "Укажите сотрудника для выдачи задачи"}), 400


    from app import config
    employee_valid = False
    for username, info in config.Config.USERS.items():
        if info.get("display_name") == to_employee and info.get("role") != "admin":
            employee_valid = True
            break
    
    if not employee_valid:
        return jsonify({"error": "Указанный сотрудник не найден или является администратором"}), 400


    employee_grade = config.Config.get_user_grade_by_display_name(to_employee)
    if employee_grade == "expert":
        work_status = "waiting_expert"
    elif employee_grade == "senior_specialist":
        work_status = "waiting_senior"
    else:
        work_status = "active"

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()

        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({"error": "Задача не найдена"}), 404

        if row["status"] != "new":
            return jsonify({"error": "Можно выдавать только новые задачи"}), 400




        now = now_msk_iso()
        cur.execute(
            """
            UPDATE tickets
            SET status = 'in_progress',
                assigned_to = ?,
                assigned_at = ?,
                assignment_type = 'admin_assign',
                escalation_status = NULL,
                work_status = ?,
                last_activity = ?
            WHERE id = ?
            """,
            (to_employee, now, work_status, now, ticket_id),
        )
        conn.commit()
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при выдаче задачи"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    return jsonify({"ok": True, "message": f"Задача выдана {to_employee}"})

@bp.route('/<int:ticket_id>/force_transfer', methods=['POST'])
@login_required
def force_transfer_ticket(ticket_id):
    """Принудительно передать задачу другому сотруднику (только для администраторов)"""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401


    if user.get("role") != "admin":
        return jsonify({"error": "Доступ запрещён. Только администраторы могут принудительно передавать задачи"}), 403

    data = request.get_json(force=True, silent=True) or {}
    to_employee = data.get("to_employee", "").strip()

    if not to_employee:
        return jsonify({"error": "Укажите сотрудника для передачи задачи"}), 400


    from app import config
    employee_valid = False
    for username, info in config.Config.USERS.items():
        if info.get("display_name") == to_employee and info.get("role") != "admin":
            employee_valid = True
            break
    
    if not employee_valid:
        return jsonify({"error": "Указанный сотрудник не найден или является администратором"}), 400


    employee_grade = config.Config.get_user_grade_by_display_name(to_employee)
    if employee_grade == "expert":
        work_status = "waiting_expert"
    elif employee_grade == "senior_specialist":
        work_status = "waiting_senior"
    else:
        work_status = "active"

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()

        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({"error": "Задача не найдена"}), 404

        if row["status"] != "in_progress":
            return jsonify({"error": "Можно передавать только задачи в работе"}), 400




        now = now_msk_iso()
        cur.execute(
            """
            UPDATE tickets
            SET assigned_to = ?,
                assigned_at = ?,
                assignment_type = 'admin_forced',
                escalation_status = NULL,
                work_status = ?,
                last_activity = ?
            WHERE id = ?
            """,
            (to_employee, now, work_status, now, ticket_id),
        )
        conn.commit()
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при передаче задачи"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    return jsonify({"ok": True, "message": f"Задача передана {to_employee}"})

@bp.route('/<int:ticket_id>/close', methods=['POST'])
@login_required
def close_ticket(ticket_id):
    
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    display_name = user["display_name"]
    is_admin = user.get("role") == "admin"

    conn = database.get_db()
    cur = conn.cursor()

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()

        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({"error": "Задача не найдена"}), 404

        if row["status"] == "closed":
            return jsonify({"error": "Задача уже закрыта"}), 400



        if row["status"] == "in_progress":
            if not is_admin and row["assigned_to"] != display_name:
                return jsonify({"error": "Вы можете закрывать только свои задачи"}), 403

        now = now_msk_iso()
        cur.execute(
            """
            UPDATE tickets
            SET status = 'closed',
                closed_by = ?,
                closed_at = ?
            WHERE id = ?
            """,
            (display_name, now, ticket_id),
        )
        conn.commit()
    except Exception:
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

    return jsonify({"ok": True})


@bp.route('/<int:ticket_id>/transfer', methods=['POST'])
@login_required
def transfer_ticket_request(ticket_id):
    """Создать запрос на передачу задачи другому сотруднику"""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    current_user = user["display_name"]
    data = request.get_json(force=True, silent=True) or {}
    to_employee = data.get("to_employee", "").strip()

    if not to_employee:
        return jsonify({"error": "Укажите сотрудника для передачи"}), 400

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()


        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({"error": "Задача не найдена"}), 404

        if row["assigned_to"] != current_user:
            return jsonify({"error": "Вы можете передавать только свои задачи"}), 403

        if row["status"] != "in_progress":
            return jsonify({"error": "Можно передавать только задачи в работе"}), 400


        cur.execute(
            "SELECT id FROM ticket_transfers WHERE ticket_id = ? AND status = 'pending'",
            (ticket_id,)
        )
        if cur.fetchone():
            return jsonify({"error": "Уже есть активный запрос на передачу этой задачи"}), 400


        now = now_msk_iso()
        cur.execute(
            """
            INSERT INTO ticket_transfers (ticket_id, from_employee, to_employee, status, created_at)
            VALUES (?, ?, ?, 'pending', ?)
            """,
            (ticket_id, current_user, to_employee, now),
        )
        conn.commit()
    except Exception:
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

    return jsonify({"ok": True, "message": f"Запрос на передачу отправлен {to_employee}"})


@bp.route('/transfer_requests', methods=['GET'])
@login_required
def get_transfer_requests():
    """Получить список запросов на передачу задач для текущего пользователя"""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    current_user = user["display_name"]

    conn = database.get_db()
    cur = conn.cursor()


    cur.execute(
        """
        SELECT tt.id, tt.ticket_id, tt.from_employee, tt.to_employee, tt.created_at,
               t.source, t.client, t.description, t.priority
        FROM ticket_transfers tt
        JOIN tickets t ON tt.ticket_id = t.id
        WHERE tt.to_employee = ? AND tt.status = 'pending'
        ORDER BY tt.created_at DESC
        """,
        (current_user,)
    )
    rows = cur.fetchall()
    conn.close()

    requests = []
    for r in rows:
        requests.append({
            "transfer_id": r["id"],
            "ticket_id": r["ticket_id"],
            "from_employee": r["from_employee"],
            "created_at": r["created_at"],
            "ticket": {
                "source": r["source"],
                "client": r["client"],
                "description": r["description"],
                "priority": r["priority"],
            }
        })

    return jsonify(requests)


@bp.route('/<int:ticket_id>/transfer_accept', methods=['POST'])
@login_required
def transfer_ticket_accept(ticket_id):
    """Принять запрос на передачу задачи"""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    current_user = user["display_name"]
    

    user_grade = config.Config.get_user_grade_by_display_name(current_user)
    if user_grade == "expert":
        work_status = "waiting_expert"
    elif user_grade == "senior_specialist":
        work_status = "waiting_senior"
    else:
        work_status = "active"

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()


        cur.execute(
            """
            SELECT * FROM ticket_transfers
            WHERE ticket_id = ? AND to_employee = ? AND status = 'pending'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (ticket_id, current_user)
        )
        transfer = cur.fetchone()
        if not transfer:
            return jsonify({"error": "Запрос на передачу не найден"}), 404


        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        ticket = cur.fetchone()
        if not ticket:
            return jsonify({"error": "Задача не найдена"}), 404

        if ticket["status"] != "in_progress":
            return jsonify({"error": "Задача больше не в работе"}), 400

        if ticket["assigned_to"] != transfer["from_employee"]:
            return jsonify({"error": "Задача уже не принадлежит отправителю"}), 400





        now = now_msk_iso()
        cur.execute(
            """
            UPDATE tickets
            SET assigned_to = ?, assigned_at = ?, assignment_type = 'transfer', escalation_status = NULL, work_status = ?, last_activity = ?
            WHERE id = ?
            """,
            (current_user, now, work_status, now, ticket_id)
        )


        cur.execute(
            "UPDATE ticket_transfers SET status = 'accepted', responded_at = ? WHERE id = ?",
            (now, transfer["id"])
        )

        conn.commit()
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при принятии задачи"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    return jsonify({"ok": True, "message": "Задача принята"})


@bp.route('/<int:ticket_id>/transfer_reject', methods=['POST'])
@login_required
def transfer_ticket_reject(ticket_id):
    """Отклонить запрос на передачу задачи"""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    current_user = user["display_name"]

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()


        cur.execute(
            """
            SELECT * FROM ticket_transfers
            WHERE ticket_id = ? AND to_employee = ? AND status = 'pending'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (ticket_id, current_user)
        )
        transfer = cur.fetchone()
        if not transfer:
            return jsonify({"error": "Запрос на передачу не найден"}), 404


        now = now_msk_iso()
        cur.execute(
            "UPDATE ticket_transfers SET status = 'rejected', responded_at = ? WHERE id = ?",
            (now, transfer["id"])
        )

        conn.commit()
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при отклонении запроса"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    return jsonify({"ok": True, "message": "Запрос отклонен"})


@bp.route('/<int:ticket_id>/escalate', methods=['POST'])
@login_required
@require_feature("can_escalate")
def escalate_ticket(ticket_id):
    """Эскалировать задачу от специалиста к старшему специалисту или эксперту"""
    
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    current_user = user["display_name"]
    data = request.get_json(force=True, silent=True) or {}
    to_employee = data.get("to_employee", "").strip()
    reason = data.get("reason", "").strip()

    if not to_employee:
        return jsonify({"error": "Укажите сотрудника для эскалации"}), 400

    from app import config
    

    from_grade = config.Config.get_user_grade_by_display_name(current_user)
    to_grade = config.Config.get_user_grade_by_display_name(to_employee)
    

    if not config.Config.can_escalate_to(from_grade, to_grade):
        error_msg = "Вы не можете эскалировать задачу к этому сотруднику."
        if from_grade == "senior_specialist":
            error_msg += " Старшие специалисты могут эскалировать только к экспертам."
        elif from_grade == "specialist":
            error_msg += " Специалисты могут эскалировать только к старшим специалистам или экспертам."
        return jsonify({
            "error": error_msg
        }), 403

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()


        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({"error": "Задача не найдена"}), 404

        if row["assigned_to"] != current_user:
            return jsonify({"error": "Вы можете эскалировать только свои задачи"}), 403

        if row["status"] != "in_progress":
            return jsonify({"error": "Можно эскалировать только задачи в работе"}), 400


        employee_valid = False
        for username, info in config.Config.USERS.items():
            if info.get("display_name") == to_employee:
                emp_grade = info.get("grade", config.Config.DEFAULT_GRADE)


                if from_grade == "senior_specialist":
                    if emp_grade == "expert":
                        employee_valid = True
                elif from_grade == "specialist":
                    if emp_grade in ("senior_specialist", "expert"):
                        employee_valid = True
                break
        
        if not employee_valid:
            error_msg = "Эскалация возможна только к эксперту" if from_grade == "senior_specialist" else "Эскалация возможна только к старшему специалисту или эксперту"
            return jsonify({
                "error": error_msg
            }), 400




        to_grade = config.Config.get_user_grade_by_display_name(to_employee)
        if to_grade == 'expert':
            work_status = 'waiting_expert'
        elif to_grade == 'senior_specialist':
            work_status = 'waiting_senior'
        else:
            work_status = 'active'
        

        now = now_msk_iso()
        
        cur.execute(
            """
            UPDATE tickets
            SET assigned_to = ?,
                assigned_at = ?,
                assignment_type = 'escalation',
                escalation_status = 'escalated',
                escalated_by = ?,
                escalated_at = ?,
                work_status = ?,
                last_activity = ?
            WHERE id = ?
            """,
            (to_employee, now, current_user, now, work_status, now, ticket_id),
        )
        

        cur.execute(
            """
            INSERT INTO ticket_transfers (ticket_id, from_employee, to_employee, status, created_at)
            VALUES (?, ?, ?, 'escalated', ?)
            """,
            (ticket_id, current_user, to_employee, now),
        )
        
        conn.commit()
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при эскалации задачи"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    return jsonify({
        "ok": True,
        "message": f"Задача эскалирована {to_employee}",
        "from_grade": config.Config.GRADES.get(from_grade),
        "to_grade": config.Config.GRADES.get(to_grade)
    })


@bp.route('/<int:ticket_id>', methods=['PUT', 'PATCH'])
@login_required
def update_ticket(ticket_id):
    """Обновить задачу"""
    
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    current_user = user["display_name"]
    is_admin = user.get("role") == "admin"
    
    data = request.get_json(force=True, silent=True) or {}
    source = data.get("source", "").strip()
    client = data.get("client", "").strip()
    description = data.get("description", "").strip()
    priority = data.get("priority", "").strip()

    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()


        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({"error": "Задача не найдена"}), 404



        if not is_admin:
            if row["status"] == "closed":
                return jsonify({"error": "Нельзя редактировать закрытые задачи"}), 403
            if row["assigned_to"] != current_user and row["status"] != "new":
                return jsonify({"error": "Вы можете редактировать только свои задачи или новые задачи"}), 403


        if description and not description.strip():
            return jsonify({"error": "Описание не может быть пустым"}), 400

        if priority and priority not in ("normal", "urgent", "critical", "high"):
            return jsonify({"error": "Некорректный приоритет"}), 400


        updates = []
        params = []
        
        if "source" in data:
            updates.append("source = ?")
            params.append(source)
        
        if "client" in data:
            updates.append("client = ?")
            params.append(client)
        
        if "description" in data:
            if not description.strip():
                return jsonify({"error": "Описание не может быть пустым"}), 400
            updates.append("description = ?")
            params.append(description)
        
        if "priority" in data:
            if priority not in ("normal", "urgent", "critical", "high"):
                return jsonify({"error": "Некорректный приоритет"}), 400
            if priority == "high":
                priority = "urgent"
            updates.append("priority = ?")
            params.append(priority)
        
        if "work_status" in data:
            work_status = data.get("work_status", "").strip()
            if work_status in ("active", "waiting_client", "waiting_senior", "waiting_expert"):
                updates.append("work_status = ?")
                params.append(work_status)
        

        if row["status"] == "in_progress":
            now = now_msk_iso()
            updates.append("last_activity = ?")
            params.append(now)

        if not updates:
            return jsonify({"error": "Не указаны поля для обновления"}), 400

        params.append(ticket_id)
        
        cur.execute(
            f"UPDATE tickets SET {', '.join(updates)} WHERE id = ?",
            params
        )
        
        conn.commit()
    except Exception:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при обновлении задачи"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

    return jsonify({"ok": True, "message": "Задача обновлена"})

@bp.route('/<int:ticket_id>/set_work_status', methods=['POST'])
@login_required
def set_work_status(ticket_id):
    """Установить статус работы задачи (active, waiting_client, waiting_senior, waiting_expert)"""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401

    current_user = user["display_name"]
    is_admin = user.get("role") == "admin"

    data = request.get_json(force=True, silent=True) or {}
    work_status = data.get("work_status", "").strip()

    if work_status not in ("active", "waiting_client", "waiting_senior", "waiting_expert"):
        return jsonify({"error": "Некорректный статус работы"}), 400

    conn = database.get_db()
    cur = conn.cursor()

    cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Задача не найдена"}), 404

    if row["status"] != "in_progress":
        conn.close()
        return jsonify({"error": "Можно изменять статус только для задач в работе"}), 400



    if not is_admin and row["assigned_to"] != current_user:
        conn.close()
        return jsonify({"error": "Вы можете изменять статус только своих задач"}), 403

    now = now_msk_iso()
    cur.execute(
        "UPDATE tickets SET work_status = ?, last_activity = ? WHERE id = ?",
        (work_status, now, ticket_id)
    )

    conn.commit()
    conn.close()

    return jsonify({"ok": True, "message": f"Статус работы обновлен: {work_status}"})


@bp.route('/<int:ticket_id>/trainee_resolution', methods=['POST'])
@login_required
def save_trainee_resolution(ticket_id):
    """Сохранение выбора стажера о решении задачи"""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Не авторизован"}), 401
    
    current_user = user["display_name"]
    user_grade = config.Config.get_user_grade(username=user.get("username"))
    

    if user_grade != "trainee":
        return jsonify({"error": "Эта функция доступна только для стажеров"}), 403
    
    data = request.get_json(force=True, silent=True) or {}
    resolution_type = data.get("resolution_type", "").strip()
    resolved_with = data.get("resolved_with", "").strip() if data.get("resolved_with") else None
    
    if not resolution_type:
        return jsonify({"error": "Укажите тип решения"}), 400
    
    if resolution_type not in ("solved_alone", "solved_with", "transferred"):
        return jsonify({"error": "Некорректный тип решения"}), 400
    
    if resolution_type == "solved_with" and not resolved_with:
        return jsonify({"error": "Укажите сотрудника, с которым решали задачу"}), 400
    
    conn = None
    try:
        conn = database.get_db()
        conn.execute("PRAGMA busy_timeout = 5000")
        cur = conn.cursor()
        

        cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({"error": "Задача не найдена"}), 404
        

        if row["assigned_to"] != current_user:
            return jsonify({"error": "Вы можете сохранять выбор только для своих задач"}), 403
        

        if row["status"] != "in_progress":
            return jsonify({"error": "Можно сохранять выбор только для задач в работе"}), 400
        

        cur.execute(
            """
            UPDATE tickets
            SET trainee_resolution_type = ?,
                trainee_resolved_with = ?
            WHERE id = ?
            """,
            (resolution_type, resolved_with, ticket_id),
        )
        
        conn.commit()
    except Exception as e:
        if conn:
            try:
                conn.rollback()
            except:
                pass
        return jsonify({"error": "Ошибка при сохранении выбора"}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass
    
    return jsonify({"ok": True})