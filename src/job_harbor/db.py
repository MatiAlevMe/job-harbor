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
            eligible INTEGER DEFAULT 1,
            eligibility_reason TEXT,
            score_breakdown TEXT,
            llm_model TEXT,
            llm_score REAL,
            profile_sha TEXT,
            first_seen_run INTEGER,
            last_seen_run INTEGER,
            llm_run_id INTEGER,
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
            llm_used INTEGER DEFAULT 0,
            profile_sha TEXT,
            engine_sha TEXT,
            llm_model TEXT,
            llm_calls INTEGER DEFAULT 0,
            llm_failures INTEGER DEFAULT 0,
            llm_cached INTEGER DEFAULT 0,
            llm_skipped INTEGER DEFAULT 0,
            llm_selected INTEGER DEFAULT 0,
            llm_evaluated_jobs INTEGER DEFAULT 0,
            llm_failed_jobs INTEGER DEFAULT 0,
            llm_duration_ms INTEGER DEFAULT 0,
            llm_errors_json TEXT,
            llm_mixed INTEGER DEFAULT 0,
            llm_usage_json TEXT,
            sources_json TEXT,
            eligible_jobs INTEGER DEFAULT 0,
            started_at TEXT,
            finished_at TEXT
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
            "llm_model": "TEXT",
            "llm_score": "REAL",
            "profile_sha": "TEXT",
            "first_seen_run": "INTEGER",
            "last_seen_run": "INTEGER",
            "llm_run_id": "INTEGER",
        },
    )
    _ensure_columns(
        conn,
        "runs",
        {
            "profile_sha": "TEXT",
            "engine_sha": "TEXT",
            "llm_model": "TEXT",
            "llm_calls": "INTEGER DEFAULT 0",
            "llm_failures": "INTEGER DEFAULT 0",
            "llm_cached": "INTEGER DEFAULT 0",
            "llm_skipped": "INTEGER DEFAULT 0",
            "llm_selected": "INTEGER DEFAULT 0",
            "llm_evaluated_jobs": "INTEGER DEFAULT 0",
            "llm_failed_jobs": "INTEGER DEFAULT 0",
            "llm_duration_ms": "INTEGER DEFAULT 0",
            "llm_errors_json": "TEXT",
            "llm_mixed": "INTEGER DEFAULT 0",
            "llm_usage_json": "TEXT",
            "sources_json": "TEXT",
            "eligible_jobs": "INTEGER DEFAULT 0",
            "started_at": "TEXT",
            "finished_at": "TEXT",
        },
    )
    conn.commit()
    conn.close()


def save_job(
    job: Job, *, run_id: Optional[int] = None, profile_sha: Optional[str] = None
) -> bool:
    conn = get_connection()
    try:
        conn.execute("""
            INSERT OR IGNORE INTO jobs
                (title, company, location, remote, url, description,
                 requirements, source, salary_range, posted_date,
                 match_score, match_reason, eligible, eligibility_reason,
                 score_breakdown, profile_sha, first_seen_run, last_seen_run)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job.title, job.company, job.location, int(job.remote),
            job.url, job.description,
            "\n".join(job.requirements) if job.requirements else "",
            job.source, job.salary_range, job.posted_date,
            job.match_score, job.match_reason, int(job.eligible),
            job.eligibility_reason,
            json.dumps(job.score_breakdown, ensure_ascii=False)
            if job.score_breakdown else "",
            profile_sha,
            run_id,
            run_id,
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
    llm_model: Optional[str] = None,
    profile_sha: Optional[str] = None,
    run_id: Optional[int] = None,
    llm_run_id: Optional[int] = None,
    clear_llm: bool = False,
):
    fields = [
        "match_score = ?",
        "match_reason = ?",
        "updated_at = datetime('now')",
    ]
    params: list = [score, reason]

    if run_id is not None:
        fields.append("last_seen_run = ?")
        params.append(int(run_id))
    if eligible is not None:
        fields.append("eligible = ?")
        params.append(int(eligible))
    if eligibility_reason is not None:
        fields.append("eligibility_reason = ?")
        params.append(eligibility_reason)
    if score_breakdown is not None:
        fields.append("score_breakdown = ?")
        params.append(json.dumps(score_breakdown, ensure_ascii=False))
    if clear_llm:
        fields.extend(
            [
                "llm_score = NULL",
                "llm_model = NULL",
                "llm_run_id = NULL",
            ]
        )
    else:
        if llm_score is not None:
            fields.append("llm_score = ?")
            params.append(float(llm_score))
        if llm_model is not None:
            fields.append("llm_model = ?")
            params.append(llm_model)
        if llm_run_id is not None:
            fields.append("llm_run_id = ?")
            params.append(int(llm_run_id))
    if profile_sha is not None:
        fields.append("profile_sha = ?")
        params.append(profile_sha)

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


def get_matched_jobs(
    min_score: float = 0.0,
    limit: int = 50,
    run_id: Optional[int] = None,
) -> list[dict]:
    conn = get_connection()
    try:
        if run_id is None:
            rows = conn.execute("""
                SELECT * FROM jobs WHERE match_score >= ?
                ORDER BY match_score DESC LIMIT ?
            """, (min_score, limit)).fetchall()
        else:
            rows = conn.execute("""
                SELECT * FROM jobs
                WHERE last_seen_run = ? AND match_score >= ?
                ORDER BY match_score DESC LIMIT ?
            """, (int(run_id), min_score, limit)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_all_jobs(
    limit: int = 100, run_id: Optional[int] = None
) -> list[dict]:
    conn = get_connection()
    try:
        if run_id is None:
            rows = conn.execute("""
                SELECT * FROM jobs ORDER BY updated_at DESC LIMIT ?
            """, (limit,)).fetchall()
        else:
            rows = conn.execute("""
                SELECT * FROM jobs WHERE last_seen_run = ?
                ORDER BY updated_at DESC LIMIT ?
            """, (int(run_id), limit)).fetchall()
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


def _iso_now() -> str:
    return _utcnow().isoformat(timespec="seconds")


def start_run(
    *,
    profile_sha: str = "",
    engine_sha: str = "",
    llm_model: str = "",
    sources: Optional[list[dict]] = None,
) -> int:
    """Open a run row before scraping and return its id.

    The row is completed with :func:`finish_run`; keeping it open lets the
    summary show a run that failed halfway instead of hiding it.
    """
    now = _iso_now()
    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO runs
                (timestamp, started_at, profile_sha, engine_sha, llm_model,
                 sources_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                now,
                now,
                profile_sha,
                engine_sha,
                llm_model,
                json.dumps(sources or [], ensure_ascii=False),
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def finish_run(
    run_id: int,
    *,
    total_jobs: int,
    matched_jobs: int,
    llm_used: bool = False,
    eligible_jobs: int = 0,
    llm_calls: int = 0,
    llm_failures: int = 0,
    llm_cached: int = 0,
    llm_skipped: int = 0,
    llm_selected: int = 0,
    llm_evaluated_jobs: int = 0,
    llm_failed_jobs: int = 0,
    llm_duration_ms: int = 0,
    llm_errors: Optional[list[str]] = None,
    llm_mixed: bool = False,
    llm_usage: Optional[dict] = None,
    llm_model: Optional[str] = None,
    sources: Optional[list[dict]] = None,
) -> None:
    """Close a run with counts, model and per-source results."""
    fields = [
        "total_jobs = ?",
        "matched_jobs = ?",
        "llm_used = ?",
        "eligible_jobs = ?",
        "llm_calls = ?",
        "llm_failures = ?",
        "llm_cached = ?",
        "llm_skipped = ?",
        "llm_selected = ?",
        "llm_evaluated_jobs = ?",
        "llm_failed_jobs = ?",
        "llm_duration_ms = ?",
        "llm_errors_json = ?",
        "llm_mixed = ?",
        "finished_at = ?",
    ]
    params: list = [
        int(total_jobs),
        int(matched_jobs),
        int(bool(llm_used)),
        int(eligible_jobs),
        int(llm_calls),
        int(llm_failures),
        int(llm_cached),
        int(llm_skipped),
        int(llm_selected),
        int(llm_evaluated_jobs),
        int(llm_failed_jobs),
        int(llm_duration_ms),
        json.dumps(llm_errors or [], ensure_ascii=False),
        int(bool(llm_mixed)),
        _iso_now(),
    ]
    if llm_usage is not None:
        fields.append("llm_usage_json = ?")
        params.append(json.dumps(llm_usage, ensure_ascii=False))
    if llm_model is not None:
        fields.append("llm_model = ?")
        params.append(llm_model)
    if sources is not None:
        fields.append("sources_json = ?")
        params.append(json.dumps(sources, ensure_ascii=False))

    params.append(int(run_id))
    conn = get_connection()
    try:
        conn.execute(f"UPDATE runs SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()
    finally:
        conn.close()


def get_run(run_id: Optional[int] = None) -> Optional[dict]:
    """Return one run by id, or the most recent run."""
    conn = get_connection()
    try:
        if run_id is None:
            row = conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM runs WHERE id = ?", (int(run_id),)
            ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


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
