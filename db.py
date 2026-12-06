import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

DB_PATH = os.environ.get("DB_PATH", os.path.join("data", "bot.db"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
FREE_LIMIT = int(os.environ.get("FREE_LIMIT", "2"))


def _use_pg() -> bool:
    return DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")


def _connect():
    if _use_pg():
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(
            DATABASE_URL,
            row_factory=dict_row,
            connect_timeout=10,
            prepare_threshold=None,
        )
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _q(sql: str) -> str:
    """SQLite '?' placeholderlarini PostgreSQL uchun '%s' ga moslaydi."""
    return sql.replace("?", "%s") if _use_pg() else sql


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def init_db() -> None:
    """Ma'lumotlar bazasi jadvallarini yaratadi (SQLite va PostgreSQL)."""
    id_col = "SERIAL PRIMARY KEY" if _use_pg() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    uid_type = "BIGINT" if _use_pg() else "INTEGER"

    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS users (
                user_id {uid_type} PRIMARY KEY,
                full_name TEXT NOT NULL DEFAULT '',
                default_subject TEXT NOT NULL DEFAULT '',
                default_students INTEGER NOT NULL DEFAULT 16,
                free_used INTEGER NOT NULL DEFAULT 0,
                pro_until TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS lessons (
                id {id_col},
                user_id {uid_type} NOT NULL,
                subject TEXT NOT NULL,
                group_name TEXT NOT NULL,
                lesson_date TEXT NOT NULL,
                topic_num TEXT NOT NULL,
                topic_title TEXT NOT NULL,
                lesson_type TEXT NOT NULL,
                duration TEXT NOT NULL,
                students_count INTEGER NOT NULL,
                mode TEXT NOT NULL,
                plan_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS payments (
                id {id_col},
                user_id {uid_type} NOT NULL,
                amount_uzs INTEGER NOT NULL,
                provider TEXT NOT NULL,
                status TEXT NOT NULL,
                external_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                paid_at TEXT NOT NULL DEFAULT ''
            )
            """
        )

        # Mavjud bazada yangi ustunlar yo'q bo'lsa qo'shish
        for alter_sql in (
            "ALTER TABLE users ADD COLUMN free_used INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN pro_until TEXT NOT NULL DEFAULT ''",
        ):
            try:
                cur.execute(alter_sql)
            except Exception:
                if _use_pg():
                    conn.rollback()
        conn.commit()


def get_user(user_id: int) -> Optional[dict]:
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(_q("SELECT * FROM users WHERE user_id = ?"), (user_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def upsert_user(
    user_id: int,
    full_name: Optional[str] = None,
    default_subject: Optional[str] = None,
    default_students: Optional[int] = None,
) -> dict:
    existing = get_user(user_id)
    now = _now_utc().isoformat()

    with _connect() as conn:
        cur = conn.cursor()
        if existing is None:
            cur.execute(
                _q(
                    """
                    INSERT INTO users (user_id, full_name, default_subject, default_students, free_used, pro_until, created_at)
                    VALUES (?, ?, ?, ?, 0, '', ?)
                    """
                ),
                (
                    user_id,
                    full_name or "",
                    default_subject or "",
                    default_students if default_students is not None else 16,
                    now,
                ),
            )
        else:
            new_name = full_name if full_name is not None else existing["full_name"]
            new_subj = default_subject if default_subject is not None else existing["default_subject"]
            new_stud = default_students if default_students is not None else existing["default_students"]
            cur.execute(
                _q(
                    """
                    UPDATE users
                    SET full_name = ?, default_subject = ?, default_students = ?
                    WHERE user_id = ?
                    """
                ),
                (new_name, new_subj, new_stud, user_id),
            )
        conn.commit()

    return get_user(user_id)


def parse_pro_until(user: Optional[dict]) -> Optional[datetime]:
    if not user:
        return None
    raw = (user.get("pro_until") or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def is_pro_active(user: Optional[dict]) -> bool:
    dt = parse_pro_until(user)
    return bool(dt and dt > _now_utc())


def remaining_free_credits(user: Optional[dict]) -> int:
    used = int((user or {}).get("free_used") or 0)
    return max(0, FREE_LIMIT - used)


def consume_free_credit(user_id: int) -> None:
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            _q("UPDATE users SET free_used = free_used + 1 WHERE user_id = ?"),
            (user_id,),
        )
        conn.commit()


def grant_pro(user_id: int, days: int = 30) -> datetime:
    """Foydalanuvchiga PRO obuna beradi yoki mavjud obunani uzaytiradi."""
    user = get_user(user_id) or upsert_user(user_id)
    now = _now_utc()
    current_end = parse_pro_until(user)
    base = current_end if (current_end and current_end > now) else now
    new_end = base + timedelta(days=days)

    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            _q("UPDATE users SET pro_until = ? WHERE user_id = ?"),
            (new_end.isoformat(), user_id),
        )
        conn.commit()
    return new_end


def revoke_pro(user_id: int) -> None:
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(_q("UPDATE users SET pro_until = '' WHERE user_id = ?"), (user_id,))
        conn.commit()


def create_payment(
    user_id: int,
    amount_uzs: int,
    provider: str,
    status: str = "pending",
    external_id: str = "",
) -> int:
    now = _now_utc().isoformat()
    paid_at = now if status == "paid" else ""
    with _connect() as conn:
        cur = conn.cursor()
        if _use_pg():
            cur.execute(
                """
                INSERT INTO payments (user_id, amount_uzs, provider, status, external_id, created_at, paid_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (user_id, amount_uzs, provider, status, external_id, now, paid_at),
            )
            row = cur.fetchone()
            conn.commit()
            return int(row["id"])
        cur.execute(
            """
            INSERT INTO payments (user_id, amount_uzs, provider, status, external_id, created_at, paid_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, amount_uzs, provider, status, external_id, now, paid_at),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_payment(payment_id: int) -> Optional[dict]:
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(_q("SELECT * FROM payments WHERE id = ?"), (payment_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def update_payment_status(payment_id: int, status: str, external_id: Optional[str] = None) -> None:
    paid_at = _now_utc().isoformat() if status == "paid" else ""
    with _connect() as conn:
        cur = conn.cursor()
        if external_id is not None:
            cur.execute(
                _q("UPDATE payments SET status = ?, paid_at = ?, external_id = ? WHERE id = ?"),
                (status, paid_at, external_id, payment_id),
            )
        else:
            cur.execute(
                _q("UPDATE payments SET status = ?, paid_at = ? WHERE id = ?"),
                (status, paid_at, payment_id),
            )
        conn.commit()


def save_lesson(
    user_id: int,
    subject: str,
    group_name: str,
    lesson_date: str,
    topic_num: str,
    topic_title: str,
    lesson_type: str,
    duration: str,
    students_count: int,
    mode: str,
    plan_data: dict,
) -> int:
    now = _now_utc().isoformat()
    payload = json.dumps(plan_data, ensure_ascii=False)
    with _connect() as conn:
        cur = conn.cursor()
        if _use_pg():
            cur.execute(
                """
                INSERT INTO lessons (
                    user_id, subject, group_name, lesson_date,
                    topic_num, topic_title, lesson_type, duration,
                    students_count, mode, plan_json, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    user_id, subject, group_name, lesson_date,
                    topic_num, topic_title, lesson_type, duration,
                    students_count, mode, payload, now,
                ),
            )
            row = cur.fetchone()
            conn.commit()
            return int(row["id"])

        cur.execute(
            """
            INSERT INTO lessons (
                user_id, subject, group_name, lesson_date,
                topic_num, topic_title, lesson_type, duration,
                students_count, mode, plan_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id, subject, group_name, lesson_date,
                topic_num, topic_title, lesson_type, duration,
                students_count, mode, payload, now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_user_lessons(user_id: int, limit: int = 8) -> list[dict]:
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            _q(
                """
                SELECT id, subject, group_name, lesson_date, topic_num, topic_title, mode, created_at
                FROM lessons
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """
            ),
            (user_id, limit),
        )
        return [dict(r) for r in cur.fetchall()]


def get_lesson_by_id(lesson_id: int, user_id: int) -> Optional[dict]:
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            _q("SELECT * FROM lessons WHERE id = ? AND user_id = ?"),
            (lesson_id, user_id),
        )
        row = cur.fetchone()
        if not row:
            return None
        item = dict(row)
        item["plan_data"] = json.loads(item["plan_json"])
        return item


def get_stats() -> dict[str, Any]:
    now_iso = _now_utc().isoformat()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS cnt FROM users")
        total_users = int(cur.fetchone()["cnt"])

        cur.execute(_q("SELECT COUNT(*) AS cnt FROM users WHERE pro_until > ?"), (now_iso,))
        active_pro = int(cur.fetchone()["cnt"])

        cur.execute("SELECT COUNT(*) AS cnt FROM lessons")
        total_lessons = int(cur.fetchone()["cnt"])

        cur.execute("SELECT COALESCE(SUM(amount_uzs), 0) AS s FROM payments WHERE status = 'paid'")
        total_revenue = int(cur.fetchone()["s"])

    return {
        "total_users": total_users,
        "active_pro": active_pro,
        "total_lessons": total_lessons,
        "total_revenue": total_revenue,
    }
