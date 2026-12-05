import json
import os
import sqlite3
from datetime import datetime
from typing import Optional

DB_PATH = os.environ.get("DB_PATH", os.path.join("data", "bot.db"))


def _get_conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Ma'lumotlar bazasi jadvallarini yaratadi."""
    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                full_name TEXT NOT NULL DEFAULT '',
                default_subject TEXT NOT NULL DEFAULT '',
                default_students INTEGER NOT NULL DEFAULT 16,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lessons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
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
        conn.commit()


def get_user(user_id: int) -> Optional[dict]:
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return dict(row) if row else None


def upsert_user(
    user_id: int,
    full_name: Optional[str] = None,
    default_subject: Optional[str] = None,
    default_students: Optional[int] = None,
) -> dict:
    existing = get_user(user_id)
    now = datetime.utcnow().isoformat()

    if existing is None:
        with _get_conn() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, full_name, default_subject, default_students, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    full_name or "",
                    default_subject or "",
                    default_students if default_students is not None else 16,
                    now,
                ),
            )
            conn.commit()
    else:
        new_name = full_name if full_name is not None else existing["full_name"]
        new_subj = (
            default_subject
            if default_subject is not None
            else existing["default_subject"]
        )
        new_stud = (
            default_students
            if default_students is not None
            else existing["default_students"]
        )
        with _get_conn() as conn:
            conn.execute(
                """
                UPDATE users
                SET full_name = ?, default_subject = ?, default_students = ?
                WHERE user_id = ?
                """,
                (new_name, new_subj, new_stud, user_id),
            )
            conn.commit()

    return get_user(user_id)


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
    now = datetime.utcnow().isoformat()
    with _get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO lessons (
                user_id, subject, group_name, lesson_date,
                topic_num, topic_title, lesson_type, duration,
                students_count, mode, plan_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                subject,
                group_name,
                lesson_date,
                topic_num,
                topic_title,
                lesson_type,
                duration,
                students_count,
                mode,
                json.dumps(plan_data, ensure_ascii=False),
                now,
            ),
        )
        conn.commit()
        return cur.lastrowid


def get_user_lessons(user_id: int, limit: int = 8) -> list[dict]:
    with _get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, subject, group_name, lesson_date, topic_num, topic_title, mode, created_at
            FROM lessons
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_lesson_by_id(lesson_id: int, user_id: int) -> Optional[dict]:
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM lessons WHERE id = ? AND user_id = ?",
            (lesson_id, user_id),
        ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["plan_data"] = json.loads(item["plan_json"])
        return item
