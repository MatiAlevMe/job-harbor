import json
import sqlite3
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from .model import Job

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "jobs.db")


def _ensure_dir():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)


def get_connection() -> sqlite3.Connection:
    _ensure_dir()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, definition in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def init_db():
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            company TEXT NOT NULL,
            location TEXT,
            remote INTEGER DEFAULT 0,
            url TEXT UNIQUE NOT NULL,
            description TEXT,
            requirements TEXT,
            source TEXT,
            salary_range TEXT,
            posted_date TEXT,
            match_score REAL DEFAULT 0.0,
            match_reason TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT DEFAULT (datetime('now')),
            total_jobs INTEGER DEFAULT 0,
            matched_jobs INTEGER DEFAULT 0,
            llm_used INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS llm_evaluations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cache_key TEXT UNIQUE NOT NULL,
            description_hash TEXT NOT NULL,
            profile_hash TEXT NOT NULL,
            model TEXT NOT NULL,
            rubric_version TEXT NOT NULL,
            score REAL NOT NULL,
            reason TEXT,
            skills_match TEXT,
            skills_gap TEXT,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
    """)
    _ensure_columns(
        conn,
        "jobs",
        {
            "eligible": "INTEGER DEFAULT 1",
            "eligibility_reason": "TEXT",
            "score_breakdown": "TEXT",
            "llm_score": "REAL",
        },
    )
    conn.commit()
    conn.close()


def save_job(job: Job) -> bool:
    conn = get_connection()
    try:
        conn.execute("""
            INSERT OR IGNORE INTO jobs
                (title, company, location, remote, url, description,
                 requirements, source, salary_range, posted_date,
                 match_score, match_reason, eligible, eligibility_reason,
                 score_breakdown)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job.title, job.company, job.location, int(job.remote),
            job.url, job.description,
            "\n".join(job.requirements) if job.requirements else "",
            job.source, job.salary_range, job.posted_date,
            job.match_score, job.match_reason, int(job.eligible),
            job.eligibility_reason,
            json.dumps(job.score_breakdown, ensure_ascii=False)
            if job.score_breakdown else "",
        ))
        conn.commit()
        return conn.total_changes > 0
    finally:
        conn.close()


def update_job_score(
    url: str,
    score: float,
    reason: str = "",
    *,
    eligible: Optional[bool] = None,
    eligibility_reason: Optional[str] = None,
    score_breakdown: Optional[dict] = None,
    llm_score: Optional[float] = None,
):
    fields = [
        "match_score = ?",
        "match_reason = ?",
        "updated_at = datetime('now')",
    ]
    params: list = [score, reason]

    if eligible is not None:
        fields.append("eligible = ?")
        params.append(int(eligible))
    if eligibility_reason is not None:
        fields.append("eligibility_reason = ?")
        params.append(eligibility_reason)
    if score_breakdown is not None:
        fields.append("score_breakdown = ?")
        params.append(json.dumps(score_breakdown, ensure_ascii=False))
    if llm_score is not None:
        fields.append("llm_score = ?")
        params.append(float(llm_score))

    params.append(url)
    conn = get_connection()
    try:
        conn.execute(
            f"UPDATE jobs SET {', '.join(fields)} WHERE url = ?", params
        )
        conn.commit()
    finally:
        conn.close()


def get_job(url: str) -> Optional[dict]:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_matched_jobs(min_score: float = 0.0, limit: int = 50) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT * FROM jobs WHERE match_score >= ?
            ORDER BY match_score DESC LIMIT ?
        """, (min_score, limit)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_all_jobs(limit: int = 100) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT * FROM jobs ORDER BY updated_at DESC LIMIT ?
        """, (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def log_run(total: int, matched: int, llm_used: bool = False):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO runs (total_jobs, matched_jobs, llm_used) VALUES (?, ?, ?)",
            (total, matched, int(llm_used)),
        )
        conn.commit()
    finally:
        conn.close()


def get_history(limit: int = 10) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY timestamp DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def job_exists(url: str) -> bool:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT 1 FROM jobs WHERE url = ?", (url,)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def _utcnow() -> datetime:
    """Naive UTC timestamp, matching SQLite's ``datetime('now')`` format."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _loads_list(value: Optional[str]) -> list[str]:
    if not value:
        return []
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return []
    return [str(item) for item in data] if isinstance(data, list) else []


def get_llm_evaluation(
    cache_key: str, now: Optional[str] = None
) -> Optional[dict]:
    """Return a cached evaluation, or ``None`` if missing or expired."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM llm_evaluations WHERE cache_key = ?", (cache_key,)
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        current = now or _utcnow().isoformat(timespec="seconds")
        expires_at = data.get("expires_at")
        if expires_at and expires_at < current:
            return None
        data["skills_match"] = _loads_list(data.get("skills_match"))
        data["skills_gap"] = _loads_list(data.get("skills_gap"))
        return data
    finally:
        conn.close()


def save_llm_evaluation(
    cache_key: str,
    description_hash: str,
    profile_hash: str,
    model: str,
    rubric_version: str,
    score: float,
    reason: str = "",
    skills_match: Optional[list[str]] = None,
    skills_gap: Optional[list[str]] = None,
    ttl_days: int = 30,
) -> None:
    """Insert or refresh a cached evaluation."""
    created_at = _utcnow()
    expires_at = created_at + timedelta(days=max(0, int(ttl_days)))
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO llm_evaluations
                (cache_key, description_hash, profile_hash, model,
                 rubric_version, score, reason, skills_match, skills_gap,
                 created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                description_hash = excluded.description_hash,
                profile_hash = excluded.profile_hash,
                model = excluded.model,
                rubric_version = excluded.rubric_version,
                score = excluded.score,
                reason = excluded.reason,
                skills_match = excluded.skills_match,
                skills_gap = excluded.skills_gap,
                created_at = excluded.created_at,
                expires_at = excluded.expires_at
            """,
            (
                cache_key,
                description_hash,
                profile_hash,
                model,
                rubric_version,
                float(score),
                reason,
                json.dumps(skills_match or [], ensure_ascii=False),
                json.dumps(skills_gap or [], ensure_ascii=False),
                created_at.isoformat(timespec="seconds"),
                expires_at.isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
    finally:
        conn.close()
