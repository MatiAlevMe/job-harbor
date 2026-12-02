"""Safe historical deduplication of ``jobs.db``.

The daily scrape already deduplicates the jobs it sees, but old rows can still
contain the same offer with different tracking URLs. This module groups those
rows by canonical URL or by company+title+location, merges the useful metadata
into one survivor and, only with ``apply``, deletes the rest inside a
transaction after writing a backup.

``dry-run`` is the default. The command never touches ``llm_evaluations``.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from . import db
from .matcher.dedupe import canonical_url, job_key
from .model import Job


@dataclass
class CleanupGroup:
    rows: list[dict]
    survivor: dict
    canonical: str


def _row_job(row: dict) -> Job:
    return Job(
        title=str(row.get("title") or ""),
        company=str(row.get("company") or ""),
        location=str(row.get("location") or ""),
        url=str(row.get("url") or ""),
    )


def _group_rows(rows: list[dict]) -> list[CleanupGroup]:
    """Union rows that share a canonical URL or a normalized job key."""
    if not rows:
        return []

    parent = list(range(len(rows)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    by_url: dict[str, int] = {}
    by_key: dict[str, int] = {}
    for index, row in enumerate(rows):
        canonical = canonical_url(str(row.get("url") or ""))
        if canonical:
            union(index, by_url.setdefault(canonical, index))
        key = job_key(_row_job(row))
        if key.strip("|"):
            union(index, by_key.setdefault(key, index))

    buckets: dict[int, list[dict]] = {}
    for index, row in enumerate(rows):
        buckets.setdefault(find(index), []).append(row)

    groups: list[CleanupGroup] = []
    for bucket in buckets.values():
        survivor = sorted(
            bucket,
            key=lambda item: (
                -int(item.get("last_seen_run") or 0),
                -len(str(item.get("description") or "")),
                -float(item.get("match_score") or 0),
                int(item.get("id") or 0),
            ),
        )[0]
        canonical = canonical_url(str(survivor.get("url") or ""))
        groups.append(
            CleanupGroup(
                rows=bucket,
                survivor=survivor,
                canonical=canonical or str(survivor.get("url") or ""),
            )
        )
    return groups


def _first_value(rows: list[dict], field: str) -> Optional[str]:
    for row in rows:
        value = row.get(field)
        if value not in (None, ""):
            return str(value)
    return None


def _merge_group(group: CleanupGroup) -> dict:
    rows = group.rows
    survivor = group.survivor
    descriptions = [str(row.get("description") or "") for row in rows]
    description = max(descriptions, key=len) if descriptions else ""

    requirements: set[str] = set()
    for row in rows:
        for item in str(row.get("requirements") or "").splitlines():
            if item.strip():
                requirements.add(item.strip())

    sources: set[str] = set()
    for row in rows:
        for item in str(row.get("source") or "").split("+"):
            if item.strip():
                sources.add(item.strip())

    first_seen = [
        int(row["first_seen_run"])
        for row in rows
        if row.get("first_seen_run") is not None
    ]
    last_seen = [
        int(row["last_seen_run"])
        for row in rows
        if row.get("last_seen_run") is not None
    ]

    return {
        "url": group.canonical,
        "description": description,
        "requirements": "\n".join(sorted(requirements)),
        "source": "+".join(sorted(sources)),
        "salary_range": _first_value(
            [survivor] + [row for row in rows if row is not survivor],
            "salary_range",
        ),
        "posted_date": _first_value(
            [survivor] + [row for row in rows if row is not survivor],
            "posted_date",
        ),
        "location": _first_value(
            [survivor] + [row for row in rows if row is not survivor],
            "location",
        ),
        "remote": 1 if any(int(row.get("remote") or 0) for row in rows) else 0,
        "first_seen_run": min(first_seen) if first_seen else None,
        "last_seen_run": max(last_seen) if last_seen else None,
    }


def dedupe_database(
    db_path: Optional[str] = None,
    *,
    apply: bool = False,
) -> dict:
    """Group and optionally merge historical duplicate rows.

    Returns a JSON-serializable report. ``apply=False`` never writes.
    """
    path = str(db_path or db.DB_PATH)
    db.DB_PATH = path
    db.init_db()

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(row) for row in conn.execute("SELECT * FROM jobs")]
    finally:
        conn.close()

    groups = _group_rows(rows)
    duplicate_groups = [group for group in groups if len(group.rows) > 1]
    merged = sum(len(group.rows) - 1 for group in duplicate_groups)
    report = {
        "mode": "apply" if apply else "dry-run",
        "db": path,
        "rows_before": len(rows),
        "rows_after": len(rows) - merged,
        "groups": len(duplicate_groups),
        "merged": merged,
        "survivors": len(duplicate_groups),
        "conflicts": 0,
        "backup": None,
        "examples": [
            {
                "survivor_id": group.survivor.get("id"),
                "url": group.canonical,
                "merged_ids": [
                    row.get("id")
                    for row in group.rows
                    if row is not group.survivor
                ],
            }
            for group in duplicate_groups[:10]
        ],
    }

    if not apply or not duplicate_groups:
        return report

    backup = f"{path}.bak-{datetime.now():%Y%m%d%H%M%S}"
    shutil.copy2(path, backup)
    report["backup"] = backup

    conn = sqlite3.connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for group in duplicate_groups:
            survivor_id = int(group.survivor["id"])
            duplicate_ids = [
                int(row["id"])
                for row in group.rows
                if int(row["id"]) != survivor_id
            ]
            if duplicate_ids:
                placeholders = ",".join("?" for _ in duplicate_ids)
                conn.execute(
                    f"DELETE FROM jobs WHERE id IN ({placeholders})",
                    duplicate_ids,
                )
            fields = _merge_group(group)
            conn.execute(
                """
                UPDATE jobs SET
                    url = ?,
                    description = ?,
                    requirements = ?,
                    source = ?,
                    salary_range = ?,
                    posted_date = ?,
                    location = ?,
                    remote = ?,
                    first_seen_run = ?,
                    last_seen_run = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    fields["url"],
                    fields["description"],
                    fields["requirements"],
                    fields["source"],
                    fields["salary_range"],
                    fields["posted_date"],
                    fields["location"],
                    fields["remote"],
                    fields["first_seen_run"],
                    fields["last_seen_run"],
                    survivor_id,
                ),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return report


def cleanup_cli(args) -> int:
    report = dedupe_database(
        getattr(args, "db", None),
        apply=bool(getattr(args, "apply", False)),
    )
    if getattr(args, "json", False):
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"Dedupe {report['mode']}: {report['rows_before']} filas, "
            f"{report['groups']} grupos, {report['merged']} fusionadas, "
            f"{report['rows_after']} quedan."
        )
        if report["backup"]:
            print(f"Backup: {report['backup']}")
        for example in report["examples"]:
            print(
                f"  - id {example['survivor_id']} conserva {example['url']} "
                f"(absorbe {example['merged_ids']})"
            )
    return 0
