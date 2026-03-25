import sqlite3
from app import config

def get_db():
    conn = sqlite3.connect(config.Config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            client TEXT,
            description TEXT,
            priority TEXT,
            status TEXT,
            created_at TEXT,
            assigned_at TEXT,
            closed_at TEXT,
            assigned_to TEXT,
            closed_by TEXT,
            assignment_type TEXT
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS presence (
            username TEXT PRIMARY KEY,
            last_seen TEXT,
            available INTEGER DEFAULT 1
        )
        """
    )

    try:
        cur.execute("PRAGMA table_info(presence)")
        cols = [r[1] for r in cur.fetchall()]
        if "available" not in cols:
            cur.execute("ALTER TABLE presence ADD COLUMN available INTEGER DEFAULT 1")
    except Exception:

        pass
    

    try:
        cur.execute("PRAGMA table_info(tickets)")
        cols = [r[1] for r in cur.fetchall()]
        if "escalation_status" not in cols:
            cur.execute("ALTER TABLE tickets ADD COLUMN escalation_status TEXT DEFAULT NULL")
            conn.commit()
        if "escalated_by" not in cols:
            cur.execute("ALTER TABLE tickets ADD COLUMN escalated_by TEXT DEFAULT NULL")
            conn.commit()
        if "escalated_at" not in cols:
            cur.execute("ALTER TABLE tickets ADD COLUMN escalated_at TEXT DEFAULT NULL")
            conn.commit()
        if "work_status" not in cols:
            cur.execute("ALTER TABLE tickets ADD COLUMN work_status TEXT DEFAULT NULL")
            conn.commit()
        if "last_activity" not in cols:
            cur.execute("ALTER TABLE tickets ADD COLUMN last_activity TEXT DEFAULT NULL")
            conn.commit()
        if "created_by" not in cols:
            cur.execute("ALTER TABLE tickets ADD COLUMN created_by TEXT DEFAULT NULL")
            conn.commit()
        if "trainee_resolution_type" not in cols:
            cur.execute("ALTER TABLE tickets ADD COLUMN trainee_resolution_type TEXT DEFAULT NULL")
            conn.commit()
        if "trainee_resolved_with" not in cols:
            cur.execute("ALTER TABLE tickets ADD COLUMN trainee_resolved_with TEXT DEFAULT NULL")
            conn.commit()
    except Exception as e:

        import logging
        logging.getLogger(__name__).warning(f"Ошибка при добавлении колонок в tickets: {e}")


    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_transfers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL,
            from_employee TEXT NOT NULL,
            to_employee TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            created_at TEXT NOT NULL,
            responded_at TEXT,
            FOREIGN KEY (ticket_id) REFERENCES tickets(id)
        )
        """
    )


    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            activity_date TEXT NOT NULL,
            first_seen TEXT,
            last_seen TEXT,
            UNIQUE(username, activity_date)
        )
        """
    )

    conn.commit()
    conn.close()
