import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

DB_PATH = os.environ.get("DB_PATH", os.path.join("data", "bot.db"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
WELCOME_CREDITS = int(os.environ.get("WELCOME_CREDITS", "444"))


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


def _run_db(fn: Callable[[Any], Any], retries: int = 3) -> Any:
    """Vaqtinchalik ulanish uzilishlarida DB amalini qayta urinadi."""
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            with _connect() as conn:
                return fn(conn)
        except Exception as e:
            last_err = e
            if not _use_pg() or attempt >= retries:
                raise
            time.sleep(0.8 * attempt)
    if last_err:
        raise last_err


def _q(sql: str) -> str:
    """SQLite '?' placeholderlarini PostgreSQL uchun '%s' ga moslaydi."""
    return sql.replace("?", "%s") if _use_pg() else sql


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def init_db() -> None:
    """Ma'lumotlar bazasi jadvallarini yaratadi va kerakli ustunlarni yangilaydi."""
    id_col = "SERIAL PRIMARY KEY" if _use_pg() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    uid_type = "BIGINT" if _use_pg() else "INTEGER"

    def _op(conn):
        cur = conn.cursor()
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS users (
                user_id {uid_type} PRIMARY KEY,
                full_name TEXT NOT NULL DEFAULT '',
                default_subject TEXT NOT NULL DEFAULT '',
                default_students INTEGER NOT NULL DEFAULT 16,
                credits INTEGER NOT NULL DEFAULT {WELCOME_CREDITS},
                referred_by {uid_type},
                last_daily_at TEXT NOT NULL DEFAULT '',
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
                credits_amount INTEGER NOT NULL DEFAULT 0,
                provider TEXT NOT NULL,
                status TEXT NOT NULL,
                external_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                paid_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS promocodes (
                code TEXT PRIMARY KEY,
                credits INTEGER NOT NULL,
                max_uses INTEGER NOT NULL,
                used_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS promo_redemptions (
                code TEXT NOT NULL,
                user_id {uid_type} NOT NULL,
                redeemed_at TEXT NOT NULL,
                PRIMARY KEY (code, user_id)
            )
            """
        )

        for alter_sql in (
            f"ALTER TABLE users ADD COLUMN credits INTEGER NOT NULL DEFAULT {WELCOME_CREDITS}",
            f"ALTER TABLE users ADD COLUMN referred_by {uid_type}",
            "ALTER TABLE users ADD COLUMN last_daily_at TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN free_used INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN pro_until TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE payments ADD COLUMN credits_amount INTEGER NOT NULL DEFAULT 0",
        ):
            try:
                cur.execute(alter_sql)
            except Exception:
                if _use_pg():
                    conn.rollback()
        conn.commit()

    _run_db(_op)


def get_user(user_id: int) -> Optional[dict]:
    def _op(conn):
        cur = conn.cursor()
        cur.execute(_q("SELECT * FROM users WHERE user_id = ?"), (user_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    return _run_db(_op)


def upsert_user(
    user_id: int,
    full_name: Optional[str] = None,
    default_subject: Optional[str] = None,
    default_students: Optional[int] = None,
    referred_by: Optional[int] = None,
) -> dict:
    existing = get_user(user_id)
    now = _now_utc().isoformat()

    def _op(conn):
        cur = conn.cursor()
        if existing is None:
            cur.execute(
                _q(
                    """
                    INSERT INTO users (
                        user_id, full_name, default_subject, default_students,
                        credits, referred_by, last_daily_at, free_used, pro_until, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, '', 0, '', ?)
                    """
                ),
                (
                    user_id,
                    full_name or "",
                    default_subject or "",
                    default_students if default_students is not None else 16,
                    WELCOME_CREDITS,
                    referred_by,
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

    _run_db(_op)
    return get_user(user_id)


def get_credits(user: Optional[dict]) -> int:
    return int((user or {}).get("credits") or 0)


def add_credits(user_id: int, amount: int) -> int:
    if get_user(user_id) is None:
        upsert_user(user_id)

    def _op(conn):
        cur = conn.cursor()
        cur.execute(
            _q("UPDATE users SET credits = credits + ? WHERE user_id = ?"),
            (amount, user_id),
        )
        conn.commit()

    _run_db(_op)
    return get_credits(get_user(user_id))


def set_credits(user_id: int, amount: int) -> int:
    if get_user(user_id) is None:
        upsert_user(user_id)
    amount = max(0, amount)

    def _op(conn):
        cur = conn.cursor()
        cur.execute(
            _q("UPDATE users SET credits = ? WHERE user_id = ?"),
            (amount, user_id),
        )
        conn.commit()

    _run_db(_op)
    return amount


def deduct_credits(user_id: int, amount: int) -> bool:
    def _op(conn):
        cur = conn.cursor()
        cur.execute(
            _q("UPDATE users SET credits = credits - ? WHERE user_id = ? AND credits >= ?"),
            (amount, user_id, amount),
        )
        ok = (cur.rowcount or 0) > 0
        conn.commit()
        return ok

    return _run_db(_op)


def claim_daily_bonus(user_id: int, bonus_amount: int) -> tuple[bool, int, str]:
    user = get_user(user_id) or upsert_user(user_id)
    now = _now_utc()
    last_raw = (user.get("last_daily_at") or "").strip()
    if last_raw:
        try:
            last_dt = datetime.fromisoformat(last_raw)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            next_dt = last_dt + timedelta(hours=24)
            if now < next_dt:
                rem_sec = int((next_dt - now).total_seconds())
                return False, get_credits(user), f"{rem_sec // 3600} soat {(rem_sec % 3600) // 60} daqiqa"
        except ValueError:
            pass

    def _op(conn):
        cur = conn.cursor()
        cur.execute(
            _q("UPDATE users SET credits = credits + ?, last_daily_at = ? WHERE user_id = ?"),
            (bonus_amount, now.isoformat(), user_id),
        )
        conn.commit()

    _run_db(_op)
    return True, get_credits(get_user(user_id)), ""


def create_promocode(code: str, credits: int, max_uses: int) -> None:
    clean = code.strip().upper()
    now = _now_utc().isoformat()

    def _op(conn):
        cur = conn.cursor()
        if _use_pg():
            cur.execute(
                """
                INSERT INTO promocodes (code, credits, max_uses, used_count, created_at)
                VALUES (%s, %s, %s, 0, %s)
                ON CONFLICT (code) DO UPDATE SET credits = EXCLUDED.credits, max_uses = EXCLUDED.max_uses, used_count = 0
                """,
                (clean, credits, max_uses, now),
            )
        else:
            cur.execute(
                """
                INSERT OR REPLACE INTO promocodes (code, credits, max_uses, used_count, created_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (clean, credits, max_uses, now),
            )
        conn.commit()

    _run_db(_op)


def redeem_promocode(user_id: int, code: str) -> tuple[bool, str, int]:
    clean = code.strip().upper()
    if not clean:
        return False, "Promokod bo‘sh bo‘lishi mumkin emas.", 0

    def _op(conn):
        cur = conn.cursor()
        cur.execute(_q("SELECT * FROM promocodes WHERE code = ?"), (clean,))
        promo = cur.fetchone()
        if not promo:
            return False, "❌ Bunday promokod topilmadi.", 0
        promo = dict(promo)
        if int(promo["used_count"]) >= int(promo["max_uses"]):
            return False, "⚠️ Ushbu promokodning limiti tugagan.", 0

        cur.execute(
            _q("SELECT 1 FROM promo_redemptions WHERE code = ? AND user_id = ?"),
            (clean, user_id),
        )
        if cur.fetchone():
            return False, "⚠️ Siz bu promokoddan allaqachon foydalangansiz.", 0

        now = _now_utc().isoformat()
        credits = int(promo["credits"])
        cur.execute(
            _q("INSERT INTO promo_redemptions (code, user_id, redeemed_at) VALUES (?, ?, ?)"),
            (clean, user_id, now),
        )
        cur.execute(
            _q("UPDATE promocodes SET used_count = used_count + 1 WHERE code = ?"),
            (clean,),
        )
        cur.execute(
            _q("UPDATE users SET credits = credits + ? WHERE user_id = ?"),
            (credits, user_id),
        )
        conn.commit()
        return True, f"🎉 Promokod faollashtirildi! <b>+{credits} kredit</b> qo‘shildi.", credits

    return _run_db(_op)


def create_payment(
    user_id: int,
    amount_uzs: int,
    credits_amount: int,
    provider: str,
    status: str = "pending",
    external_id: str = "",
) -> int:
    now = _now_utc().isoformat()
    paid_at = now if status == "paid" else ""

    def _op(conn):
        cur = conn.cursor()
        if _use_pg():
            cur.execute(
                """
                INSERT INTO payments (user_id, amount_uzs, credits_amount, provider, status, external_id, created_at, paid_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (user_id, amount_uzs, credits_amount, provider, status, external_id, now, paid_at),
            )
            row = cur.fetchone()
            conn.commit()
            return int(row["id"])
        cur.execute(
            """
            INSERT INTO payments (user_id, amount_uzs, credits_amount, provider, status, external_id, created_at, paid_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, amount_uzs, credits_amount, provider, status, external_id, now, paid_at),
        )
        conn.commit()
        return int(cur.lastrowid)

    return _run_db(_op)


def get_payment(payment_id: int) -> Optional[dict]:
    def _op(conn):
        cur = conn.cursor()
        cur.execute(_q("SELECT * FROM payments WHERE id = ?"), (payment_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    return _run_db(_op)


def update_payment_status(payment_id: int, status: str, external_id: Optional[str] = None) -> None:
    paid_at = _now_utc().isoformat() if status == "paid" else ""

    def _op(conn):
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

    _run_db(_op)


def get_recent_payments(limit: int = 10) -> list[dict]:
    def _op(conn):
        cur = conn.cursor()
        cur.execute(
            _q(
                """
                SELECT id, user_id, amount_uzs, credits_amount, provider, status, created_at
                FROM payments
                ORDER BY id DESC
                LIMIT ?
                """
            ),
            (limit,),
        )
        return [dict(r) for r in cur.fetchall()]

    return _run_db(_op)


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

    def _op(conn):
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

    return _run_db(_op)


def get_user_lessons_page(user_id: int, page: int = 0, page_size: int = 6) -> tuple[list[dict], int]:
    offset = max(0, page) * page_size

    def _op(conn):
        cur = conn.cursor()
        cur.execute(_q("SELECT COUNT(*) AS cnt FROM lessons WHERE user_id = ?"), (user_id,))
        total = int(cur.fetchone()["cnt"])
        cur.execute(
            _q(
                """
                SELECT id, subject, group_name, lesson_date, topic_num, topic_title, mode, created_at
                FROM lessons
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """
            ),
            (user_id, page_size, offset),
        )
        return [dict(r) for r in cur.fetchall()], total

    return _run_db(_op)


def get_lesson_by_id(lesson_id: int, user_id: int) -> Optional[dict]:
    def _op(conn):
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

    return _run_db(_op)


def get_all_user_ids() -> list[int]:
    def _op(conn):
        cur = conn.cursor()
        cur.execute("SELECT user_id FROM users")
        return [int(r["user_id"]) for r in cur.fetchall()]

    return _run_db(_op)


def get_stats() -> dict[str, Any]:
    def _op(conn):
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS cnt, COALESCE(SUM(credits), 0) AS cr FROM users")
        u_row = cur.fetchone()
        total_users = int(u_row["cnt"])
        total_credits_balance = int(u_row["cr"])

        cur.execute("SELECT COUNT(*) AS cnt FROM lessons")
        total_lessons = int(cur.fetchone()["cnt"])

        cur.execute("SELECT COALESCE(SUM(amount_uzs), 0) AS s FROM payments WHERE status = 'paid'")
        total_revenue = int(cur.fetchone()["s"])

        return {
            "total_users": total_users,
            "total_credits_balance": total_credits_balance,
            "total_lessons": total_lessons,
            "total_revenue": total_revenue,
        }

    return _run_db(_op)
