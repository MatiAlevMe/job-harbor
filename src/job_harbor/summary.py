"""Markdown summary for a run.

The workflow appends this text to ``$GITHUB_STEP_SUMMARY``; the same code is used
locally through ``python -m job_harbor summary``. It only prints counts,
models, short SHA values and offer titles/reasons: never API keys, profile
contents, contact data or full descriptions.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import db

DEFAULT_MIN_SCORE = 30.0
DEFAULT_LIMIT = 15
MAX_REASON = 140
MAX_ERROR = 160


def _short(value: Optional[str], size: int = 8) -> str:
    text = str(value or "").strip()
    if not text:
        return "—"
    return text[:size]


def _clean(text: object, limit: int) -> str:
    value = " ".join(str(text or "").split())
    if len(value) > limit:
        value = value[: limit - 1].rstrip() + "…"
    return value.replace("|", "\\|")


def _duration(started_at: Optional[str], finished_at: Optional[str]) -> str:
    if not started_at or not finished_at:
        return "—"
    try:
        start = datetime.fromisoformat(str(started_at))
        end = datetime.fromisoformat(str(finished_at))
    except (TypeError, ValueError):
        return "—"
    seconds = max(0, int((end - start).total_seconds()))
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m"


def _breakdown(row: dict) -> dict:
    raw = row.get("score_breakdown")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _modality(row: dict) -> str:
    """Human label from stored eligibility, without recomputing the score."""
    data = _breakdown(row)
    reason = (
        data.get("eligibility_reason")
        or row.get("eligibility_reason")
        or ""
    ).strip()
    if reason:
        return _clean(reason, 40)
    if row.get("remote"):
        return "Remoto"
    return _clean(row.get("location") or "—", 40)


def _reason(row: dict) -> str:
    return _clean(row.get("match_reason") or "—", MAX_REASON)


def _parse_errors(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [str(item) for item in data if item]


def _parse_sources(raw: Optional[str]) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    sources: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        errors = item.get("errors")
        if isinstance(errors, str):
            errors = [errors]
        elif not isinstance(errors, list):
            errors = []
        sources.append(
            {
                "name": str(item.get("name") or "?"),
                "count": int(item.get("count") or 0),
                "errors": [str(error) for error in errors if error],
            }
        )
    return sources


def _run_totals(run: Optional[dict], min_score: float) -> tuple[int, int, int]:
    if run is not None:
        return (
            int(run.get("total_jobs") or 0),
            int(run.get("eligible_jobs") or 0),
            int(run.get("matched_jobs") or 0),
        )
    conn = db.get_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        eligible = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE eligible = 1"
        ).fetchone()[0]
        matched = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE eligible = 1 AND match_score >= ?",
            (min_score,),
        ).fetchone()[0]
        return int(total), int(eligible), int(matched)
    finally:
        conn.close()


def _top_jobs(
    min_score: float, limit: int, run_id: Optional[int] = None
) -> list[dict]:
    conn = db.get_connection()
    try:
        where = "eligible = 1 AND match_score >= ?"
        params: list = [min_score]
        if run_id is not None:
            where += " AND last_seen_run = ?"
            params.append(int(run_id))
        params.append(max(0, int(limit)))
        rows = conn.execute(
            f"""
            SELECT title, company, location, remote, url, match_score,
                   match_reason, source, eligible, eligibility_reason,
                   score_breakdown, llm_model, llm_run_id
            FROM jobs
            WHERE {where}
            ORDER BY match_score DESC LIMIT ?
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def _model_line(run: Optional[dict]) -> str:
    if run is None:
        return "sin datos de ejecución"
    model = str(run.get("llm_model") or "").strip()
    if not run.get("llm_used"):
        return "keyword only"
    if not model:
        return "sin modelo efectivo"
    return model


def build_summary(
    run_id: Optional[int] = None,
    *,
    min_score: float = DEFAULT_MIN_SCORE,
    limit: int = DEFAULT_LIMIT,
) -> str:
    """Return the Markdown summary for one run (latest by default)."""
    db.init_db()
    run = db.get_run(run_id)
    total, eligible, relevant = _run_totals(run, min_score)
    jobs = _top_jobs(min_score, limit, run.get("id") if run else None)
    sources = _parse_sources(run.get("sources_json")) if run else []

    lines: list[str] = ["## Job Harbor Results", ""]

    if run is not None:
        lines.append(
            f"**Ejecución:** #{run.get('id')} · "
            f"{run.get('started_at') or run.get('timestamp') or '—'} UTC · "
            f"{_duration(run.get('started_at'), run.get('finished_at'))}"
        )
        lines.append(
            f"**Perfil:** `{_short(run.get('profile_sha'))}` · "
            f"**Motor:** `{_short(run.get('engine_sha'))}`"
        )
        lines.append(
            f"**LLM:** {_model_line(run)} · "
            f"llamadas {int(run.get('llm_calls') or 0)} · "
            f"seleccionadas {int(run.get('llm_selected') or 0)} · "
            f"evaluadas {int(run.get('llm_evaluated_jobs') or 0)} · "
            f"cacheadas {int(run.get('llm_cached') or 0)} · "
            f"fallidas {int(run.get('llm_failed_jobs') or 0)} · "
            f"errores {int(run.get('llm_failures') or 0)} · "
            f"omitidas {int(run.get('llm_skipped') or 0)}"
        )
        run_key = run.get("id")
        coverage = sum(
            1
            for row in jobs
            if row.get("llm_run_id") is not None
            and int(row.get("llm_run_id")) == int(run_key)
        )
        stale = sum(
            1
            for row in jobs
            if row.get("llm_run_id") is not None
            and int(row.get("llm_run_id")) != int(run_key)
        )
        lines.append(
            f"**Cobertura top {len(jobs)}:** {coverage}/{len(jobs)} · "
            f"**LLM viejo en el top:** {stale} · "
            f"**Mezcla:** {'sí' if run.get('llm_mixed') else 'no'}"
        )
    else:
        lines.append(
            "**Ejecución:** sin fila en `runs` · totales acumulados en `jobs.db`"
        )

    lines.extend(
        [
            "",
            "| Métrica | Valor |",
            "|---|---:|",
            f"| Ofertas de la corrida | {total} |",
            f"| Elegibles | {eligible} |",
            f"| Relevantes (≥{min_score:g}) | {relevant} |",
            "",
        ]
    )

    if jobs:
        lines.extend(
            [
                f"### Top {len(jobs)}",
                "",
                "| Score | Modalidad | Fuente | Empresa | Oferta | Razón |",
                "|---:|---|---|---|---|---|",
            ]
        )
        for row in jobs:
            title = _clean(row.get("title") or "—", 70)
            url = str(row.get("url") or "").strip()
            offer = f"[{title}]({url})" if url else title
            score = float(row.get("match_score") or 0)
            lines.append(
                f"| {score:.0f} | {_modality(row)} | "
                f"{_clean(row.get('source') or '—', 16)} | "
                f"{_clean(row.get('company') or '—', 28)} | "
                f"{offer} | {_reason(row)} |"
            )
    else:
        lines.append("Sin ofertas sobre el umbral.")

    lines.extend(["", "### Fuentes", ""])
    if sources:
        for source in sources:
            lines.append(f"- `{source['name']}`: {source['count']} ofertas")
            for error in source["errors"][:8]:
                lines.append(f"  - error: {_clean(error, MAX_ERROR)}")
    else:
        lines.append("- sin detalle de fuentes en esta ejecución")

    errors = _parse_errors(run.get("llm_errors_json")) if run else []
    if errors:
        lines.extend(["", "### Errores LLM", ""])
        for error in errors[:5]:
            lines.append(f"- {_clean(error, MAX_ERROR)}")

    lines.append("")
    return "\n".join(lines)


def summary_cli(args: Optional[argparse.Namespace] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Genera el resumen Markdown de una ejecución de Job Harbor"
    )
    parser.add_argument(
        "--run-id", type=int, default=None, help="Id de runs; por defecto el último"
    )
    parser.add_argument(
        "--min-score", type=float, default=DEFAULT_MIN_SCORE,
        help=f"Umbral de relevancia (default: {DEFAULT_MIN_SCORE:g})",
    )
    parser.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT,
        help=f"Filas del top (default: {DEFAULT_LIMIT})",
    )
    parser.add_argument(
        "--output", default="-",
        help="Archivo de salida; '-' escribe en stdout (default)",
    )
    parser.add_argument(
        "--db", default=None, help="Ruta alternativa a jobs.db (opcional)"
    )
    options = parser.parse_args() if args is None else args

    if options.db:
        db.DB_PATH = str(Path(options.db).expanduser())

    markdown = build_summary(
        options.run_id,
        min_score=options.min_score,
        limit=options.limit,
    )

    if str(options.output) in ("", "-"):
        sys.stdout.write(markdown)
        if not markdown.endswith("\n"):
            sys.stdout.write("\n")
    else:
        Path(options.output).write_text(markdown, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(summary_cli())
