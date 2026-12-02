"""Job Harbor CLI — main entrypoint."""

import datetime
import os
import subprocess
import sys
import argparse
import re
import uuid
import yaml
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.markdown import Markdown

from .model import Profile, Job
from .profile import load_profile
from .scrapers import RemoteOKScraper, HimalayasScraper, RemotiveScraper, GetOnBoardScraper, VacantesDigitalesScraper, JoobleScraper, LinkedInScraper
from .scrapers.ats import ATSScraper, CompanyRegistryError, load_companies
from .matcher import (
    KeywordMatcher,
    LLMMatcher,
    calibrate_llm_score,
    dedupe_jobs,
)
from . import db

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

console = Console()

CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config.yaml"
DOTENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"

EXP_RE = re.compile(r"(\d+)\+?\s*(?:year|yr|año)s?\s*(?:of\s+)?(?:exp|experience)?", re.IGNORECASE)


def _load_dotenv():
    if DOTENV_PATH.exists():
        with open(DOTENV_PATH) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, val = line.split("=", 1)
                    os.environ.setdefault(key.strip(), val.strip())


def _load_config() -> dict:
    defaults = {
        "preferences": {
            "locations": [
                "Viña del Mar", "Valparaíso", "Reñaca", "Santiago",
                "Remoto Chile", "Remoto Mundial",
            ],
            "min_match_score": 30,
        }
    }
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return {**defaults, **yaml.safe_load(f)}
    return defaults


def _save_default_config():
    defaults = {
        "preferences": {
            "locations": [
                "Viña del Mar", "Valparaíso", "Reñaca", "Santiago",
                "Remoto Chile", "Remoto Mundial",
            ],
            "min_match_score": 30,
        }
    }
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.dump(defaults, f, allow_unicode=True, sort_keys=False)
    console.print(f"[dim]Config created at {CONFIG_PATH}[/dim]")


def _apply_hard_filters(profile: Profile, config: dict):
    hard_filters = config.get("preferences", {}).get("hard_filters", {})
    if not hard_filters or profile.experience_years <= 0:
        return

    max_ratio = hard_filters.get("max_experience_ratio", 2.5)
    cap_score = hard_filters.get("max_score_after_filter", 45)

    all_jobs = db.get_all_jobs()
    for job_row in all_jobs:
        job = Job(
            title=job_row["title"],
            company=job_row["company"],
            location=job_row["location"],
            url=job_row["url"],
            description=job_row["description"] or "",
            source=job_row["source"] or "",
            salary_range=job_row["salary_range"],
            posted_date=job_row["posted_date"],
        )
        job_text = f"{job.title} {job.company} {job.description}".lower()
        exp_match = EXP_RE.search(job_text)
        required_years = int(exp_match.group(1)) if exp_match else 0
        if required_years == 0:
            continue
        ratio = required_years / max(0.1, profile.experience_years)
        if ratio >= max_ratio:
            current_score = job_row.get("match_score", 0)
            if current_score > cap_score:
                new_score = cap_score
                reason = job_row.get("match_reason", "") or ""
                filter_note = f" | [FILTRO] Exp {required_years}/{profile.experience_years}y (ratio {ratio:.1f}x): score cap {cap_score}%"
                db.update_job_score(job_row["url"], new_score, reason + filter_note)


def _select_llm_candidates(
    jobs: list[Job],
    min_score: float,
    max_jobs: int,
    max_per_company: int = 3,
    watchlist: Optional[set[str]] = None,
    watchlist_slots: int = 5,
) -> list[Job]:
    """Pick current-run jobs for LLM refinement.

    Only jobs from this run are eligible: old rows in ``jobs.db`` must not
    consume the LLM budget. A small company cap keeps one employer from
    occupying the whole batch. Companies on the private watchlist get up to
    ``watchlist_slots`` reserved places; this only changes who is reviewed, not
    the score.
    """
    if max_jobs <= 0:
        return []

    candidates = [
        job
        for job in jobs
        if max(job.candidate_score, job.match_score) >= min_score
    ]
    candidates.sort(
        key=lambda item: max(item.candidate_score, item.match_score),
        reverse=True,
    )

    selected: list[Job] = []
    seen_urls: set[str] = set()
    per_company: dict[str, int] = {}

    def take(job: Job) -> bool:
        if job.url and job.url in seen_urls:
            return False
        company = (job.company or "sin-especificar").strip().lower()
        if per_company.get(company, 0) >= max_per_company:
            return False
        selected.append(job)
        if job.url:
            seen_urls.add(job.url)
        per_company[company] = per_company.get(company, 0) + 1
        return True

    watch_keys = {
        name.strip().casefold() for name in (watchlist or set()) if name
    }
    if watch_keys and watchlist_slots > 0:
        reserved = 0
        for job in candidates:
            if reserved >= watchlist_slots or len(selected) >= max_jobs:
                break
            if (job.company or "").strip().casefold() in watch_keys:
                if take(job):
                    reserved += 1

    for job in candidates:
        if len(selected) >= max_jobs:
            break
        take(job)

    return selected


def _env_number(name: str, default, cast):
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return cast(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _engine_sha() -> str:
    """Engine commit, from the workflow env or the local checkout."""
    env_sha = os.environ.get("JOB_HARBOR_ENGINE_SHA", "").strip()
    if env_sha:
        return env_sha
    root = Path(__file__).resolve().parents[2]
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _apply_llm_result(
    job: Job,
    llm_score: float,
    reason: str,
    result=None,
    model: Optional[str] = None,
    run_id: Optional[int] = None,
):
    """Apply a calibrated LLM score and persist its breakdown.

    The LLM is a second opinion, not a replacement: it moves the keyword score
    inside a bounded band and caps clear mismatches. This avoids the 50/50
    blend that pushed every evaluated job below jobs that were never evaluated.
    """
    keyword_score = float(job.match_score or 0)
    neutral = _env_number("LLM_CALIBRATION_NEUTRAL", 70.0, float)
    weight = _env_number("LLM_CALIBRATION_WEIGHT", 0.30, float)
    max_adjust = _env_number("LLM_CALIBRATION_MAX_ADJUST", 10.0, float)
    reject_threshold = _env_number("LLM_REJECT_THRESHOLD", 30.0, float)
    reject_cap = _env_number("LLM_REJECT_CAP", 40.0, float)
    low_threshold = _env_number("LLM_LOW_THRESHOLD", 50.0, float)
    low_cap = _env_number("LLM_LOW_CAP", 60.0, float)
    calibrated = calibrate_llm_score(
        keyword_score,
        llm_score,
        neutral=neutral,
        weight=weight,
        max_adjust=max_adjust,
        reject_threshold=reject_threshold,
        reject_cap=reject_cap,
        low_threshold=low_threshold,
        low_cap=low_cap,
    )

    breakdown = dict(job.score_breakdown or {})
    breakdown["keyword_score"] = keyword_score
    breakdown["llm_score"] = float(llm_score)
    bounded_llm = max(0.0, min(100.0, float(llm_score)))
    raw_adjustment = max(
        -abs(max_adjust), min(abs(max_adjust), weight * (bounded_llm - neutral))
    )
    breakdown["llm_adjustment"] = round(raw_adjustment, 1)
    breakdown["llm_calibration"] = {
        "neutral": neutral,
        "weight": weight,
        "max_adjust": max_adjust,
        "reject_threshold": reject_threshold,
        "reject_cap": reject_cap,
        "low_threshold": low_threshold,
        "low_cap": low_cap,
    }
    breakdown["final_score"] = calibrated
    if result is not None:
        breakdown["llm_model"] = result.model
        breakdown["llm_provider"] = result.provider
        breakdown["skills_gap"] = sorted(
            set(job.skill_gaps) | set(result.skills_gap)
        )[:10]
    elif model:
        breakdown["llm_model"] = model

    if "keyword" not in reason.lower():
        reason = (
            f"{reason} | keyword {keyword_score:.0f} + IA {llm_score:.0f} "
            f"→ {calibrated:.0f}"
        )

    db.update_job_score(
        job.url,
        calibrated,
        reason,
        eligible=job.eligible,
        eligibility_reason=job.eligibility_reason,
        score_breakdown=breakdown,
        llm_score=float(llm_score),
        llm_model=result.model if result is not None else model,
        run_id=run_id,
        llm_run_id=run_id,
    )
    job.match_score = calibrated
    job.match_reason = reason
    job.score_breakdown = breakdown
    return calibrated


def cmd_run(llm: Optional[str] = None):
    _load_dotenv()
    if not CONFIG_PATH.exists():
        _save_default_config()

    config = _load_config()
    db.init_db()

    with console.status("[bold cyan]Loading profile...") as status:
        profile = load_profile()
        source = os.environ.get("GUIA_LABORAL_PATH", "auto")
        console.print(f"  Profile: [green]{profile.name}[/green] ({source})")
        console.print(f"  Skills: {', '.join(profile.skills[:8])}...")

    run_id = db.start_run(
        profile_sha=profile.profile_hash,
        engine_sha=_engine_sha(),
    )
    source_stats: list[dict] = []

    status.update("[bold cyan]Scraping jobs...")
    try:
        companies = load_companies()
    except CompanyRegistryError as exc:
        console.print(f"  [red]Registro ATS inválido: {exc}[/red]")
        raise
    ats_scraper: Optional[ATSScraper] = None

    scrapers = [
        RemoteOKScraper(),
        HimalayasScraper(),
        RemotiveScraper(),
        GetOnBoardScraper(),
        VacantesDigitalesScraper(),
        JoobleScraper(),
        LinkedInScraper(),
    ]
    if companies:
        ats_scraper = ATSScraper(companies)
        scrapers.append(ats_scraper)
        console.print(
            f"  [dim]ATS: {len(ats_scraper.companies)} empresas activas en el registro[/dim]"
        )

    all_jobs = []
    for scraper in scrapers:
        try:
            status.update(f"[bold cyan]Scraping {scraper.name}...")
            jobs = (
                scraper.scrape()
                if scraper is ats_scraper
                else scraper.scrape(limit=20)
            )
            all_jobs.extend(jobs)
            source_stats.append({"name": scraper.name, "count": len(jobs)})
            console.print(f"  [green]OK[/green] {scraper.name}: {len(jobs)} ofertas")
        except Exception as e:
            source_stats.append(
                {"name": scraper.name, "count": 0, "error": str(e)[:200]}
            )
            console.print(f"  [red]ERR[/red] {scraper.name}: {e}")

    if ats_scraper and ats_scraper.failures:
        ats_entry = next(
            (entry for entry in source_stats if entry["name"] == "ats"), None
        )
        if ats_entry is not None:
            ats_entry["errors"] = [
                f"{company.ats}/{company.slug}: {str(error)[:160]}"
                for company, error in ats_scraper.failures[:10]
            ]
        for company, error in ats_scraper.failures:
            console.print(
                f"  [yellow]ATS[/yellow] {company.ats}/{company.slug}: {error}"
            )

    raw_count = len(all_jobs)
    all_jobs = dedupe_jobs(all_jobs)
    if len(all_jobs) != raw_count:
        console.print(
            f"  [dim]Dedupe: {raw_count - len(all_jobs)} duplicados fusionados[/dim]"
        )
    console.print(f"\n[yellow]Total: {len(all_jobs)} ofertas encontradas[/yellow]")

    status.update("[bold cyan]Matching with keywords...")
    kw_matcher = KeywordMatcher(profile)

    for job in all_jobs:
        previous = db.get_job(job.url)
        previous_score = (
            float(previous.get("match_score") or 0) if previous else 0.0
        )
        db.save_job(job, run_id=run_id, profile_sha=profile.profile_hash)
        breakdown = kw_matcher.evaluate(job)
        # Keep the previous score as a candidate signal for thin descriptions.
        job.candidate_score = max(breakdown.score, previous_score)
        db.update_job_score(
            job.url,
            breakdown.score,
            breakdown.reason,
            eligible=breakdown.eligible,
            eligibility_reason=breakdown.eligibility_reason,
            score_breakdown=breakdown.as_dict(),
            profile_sha=profile.profile_hash,
            run_id=run_id,
            clear_llm=True,
        )

    llm_cached = 0
    llm_stats = None
    llm_models: set[str] = set()

    if llm and llm != "none":
        status.update("[bold cyan]Running LLM matcher...")
        llm_matcher = None
        try:
            session_id = (
                f"ses_jobharbor_{datetime.datetime.now():%Y%m%d%H%M%S}_"
                f"{uuid.uuid4().hex[:6]}"
            )
            llm_matcher = LLMMatcher(profile, backend=llm, session_id=session_id)
            min_keyword = _env_number("LLM_MIN_KEYWORD_SCORE", 25.0, float)
            max_jobs = _env_number("LLM_MAX_JOBS", 25, int)
            candidates = _select_llm_candidates(
                all_jobs,
                min_keyword,
                max_jobs,
                watchlist=ats_scraper.watchlist if ats_scraper else None,
            )

            evaluated = 0
            cached = 0
            failed = 0
            for job in candidates:
                cached_row = None
                for _model, cache_key in llm_matcher.cache_keys(job):
                    cached_row = db.get_llm_evaluation(cache_key)
                    if cached_row:
                        break

                if cached_row:
                    _apply_llm_result(
                        job,
                        cached_row["score"],
                        cached_row.get("reason") or "✨ IA: cache",
                        model=cached_row.get("model"),
                        run_id=run_id,
                    )
                    if cached_row.get("model"):
                        llm_models.add(cached_row["model"])
                    cached += 1
                    continue

                result = llm_matcher.evaluate(job)
                if result is None:
                    failed += 1
                    console.print(
                        f"  [dim]LLM skip (sin proveedor): {job.title[:40]}[/dim]"
                    )
                    continue

                reason = f"✨ IA: {result.reason}"
                _apply_llm_result(job, result.score, reason, result, run_id=run_id)
                llm_models.add(result.model)
                db.save_llm_evaluation(
                    cache_key=llm_matcher.cache_key(job, result.model),
                    description_hash=llm_matcher.description_hash(job),
                    profile_hash=llm_matcher.profile_hash,
                    model=result.model,
                    rubric_version=llm_matcher.rubric_version,
                    score=result.score,
                    reason=reason,
                    skills_match=result.skills_match,
                    skills_gap=result.skills_gap,
                    ttl_days=_env_number("LLM_CACHE_TTL_DAYS", 30, int),
                )
                evaluated += 1

            stats = llm_matcher.stats
            llm_stats = stats
            llm_cached = cached
            console.print(
                f"  [green]LLM[/green] {evaluated} evaluadas, {cached} cacheadas, "
                f"{failed} fallidas | llamadas {stats.calls}, "
                f"errores {stats.failures}, omitidas {stats.skipped}"
            )
            if stats.models_used:
                models = ", ".join(
                    f"{model} x{count}"
                    for model, count in stats.models_used.items()
                )
                console.print(f"  [dim]Modelos: {models}[/dim]")
        except Exception as e:
            console.print(f"  [red]LLM matcher error: {e}[/red]")
        finally:
            if llm_matcher is not None:
                llm_matcher.close()

    min_score = config["preferences"]["min_match_score"]
    matched = db.get_matched_jobs(min_score=min_score, run_id=run_id)
    run_eligible = sum(1 for job in all_jobs if job.eligible)
    run_matched = sum(
        1
        for job in all_jobs
        if job.eligible and job.match_score >= min_score
    )
    db.finish_run(
        run_id,
        total_jobs=len(all_jobs),
        matched_jobs=run_matched,
        llm_used=bool(llm and llm != "none"),
        eligible_jobs=run_eligible,
        llm_calls=llm_stats.calls if llm_stats else 0,
        llm_failures=llm_stats.failures if llm_stats else 0,
        llm_cached=llm_cached,
        llm_skipped=llm_stats.skipped if llm_stats else 0,
        llm_model=", ".join(sorted(model for model in llm_models if model)),
        sources=source_stats,
    )

    console.print(
        f"\n[bold]Job Harbor — {len(all_jobs)} ofertas analizadas | "
        f"{run_matched} relevantes en esta corrida[/bold]\n"
    )

    if matched:
        table = Table(box=None)
        table.add_column("", width=4)
        table.add_column("Oferta", width=34)
        table.add_column("Score", justify="right", width=6)
        table.add_column("Empresa", width=18)
        table.add_column("Salario", width=12)
        table.add_column("Fecha", width=8)
        table.add_column("Ubicación", width=16)

        for i, job in enumerate(matched):
            score_color = "green" if job["match_score"] >= 70 else "yellow" if job["match_score"] >= 50 else "red"
            emoji = "#1" if i == 0 else "#2" if i == 1 else "#3" if i == 2 else "  "
            sal = (job["salary_range"] or "")[:10]
            posted = job["posted_date"]
            if posted:
                try:
                    dt = datetime.datetime.strptime(str(posted)[:10], "%Y-%m-%d")
                    days = (datetime.datetime.now() - dt).days
                    date_label = f"{days}d" if days >= 0 else posted[:5]
                except Exception:
                    date_label = str(posted)[:5]
            else:
                date_label = "-"
            table.add_row(
                emoji,
                job["title"][:32],
                f"[{score_color}]{job['match_score']:.0f}%[/{score_color}]",
                job["company"][:16],
                sal,
                date_label,
                job["location"][:14],
            )

        console.print(table)

        for i, job in enumerate(matched[:5]):
            console.print(f"\n[bold]{'#1' if i==0 else '#2' if i==1 else '#3' if i==2 else '  '} "
                         f"{job['title']}[/bold] - [cyan]{job['company']}[/cyan]")
            console.print(f"   [link={job['url']}]{job['url']}[/link]")
            if job["match_reason"]:
                console.print(f"   [dim]{job['match_reason']}[/dim]")
    else:
        console.print("[yellow]No se encontraron ofertas con match suficiente.[/yellow]")
        console.print("[dim]Prueba reducir min_match_score en config.yaml[/dim]")


def cmd_list():
    db.init_db()
    jobs = db.get_all_jobs()

    if not jobs:
        console.print("[yellow]No hay ofertas almacenadas. Corre 'job-harbor run' primero.[/yellow]")
        return

    table = Table(box=None)
    table.add_column("Score", justify="right", width=6)
    table.add_column("Título", width=40)
    table.add_column("Empresa", width=20)
    table.add_column("Fuente", width=12)
    table.add_column("Fecha", width=12)

    for j in jobs[:30]:
        score_color = "green" if j["match_score"] >= 70 else "yellow" if j["match_score"] >= 50 else "red"
        table.add_row(
            f"[{score_color}]{j['match_score']:.0f}%[/{score_color}]",
            j["title"][:38],
            j["company"][:18],
            j["source"],
            j["updated_at"][:10] if j["updated_at"] else "",
        )

    console.print(table)
    console.print(f"\n[dim]Mostrando {min(len(jobs), 30)} de {len(jobs)} ofertas[/dim]")


def cmd_history():
    db.init_db()
    runs = db.get_history()

    if not runs:
        console.print("[yellow]No hay historial de ejecuciones.[/yellow]")
        return

    table = Table(title="Historial de ejecuciones", box=None)
    table.add_column("Fecha", width=20)
    table.add_column("Ofertas", justify="right", width=8)
    table.add_column("Match", justify="right", width=8)
    table.add_column("LLM", width=6)

    for r in runs:
        table.add_row(
            r["timestamp"][:19],
            str(r["total_jobs"]),
            str(r["matched_jobs"]),
            "yes" if r["llm_used"] else "no",
        )

    console.print(table)


def cli():
    parser = argparse.ArgumentParser(
        description="Job Harbor — Encuentra las mejores ofertas para tu perfil"
    )
    sub = parser.add_subparsers(dest="command", help="Comandos")

    run_parser = sub.add_parser("run", help="Ejecutar búsqueda y matching")
    run_parser.add_argument(
        "--llm",
        nargs="?",
        const="auto",
        choices=["auto", "gemini", "opencode", "ollama", "none"],
        help=(
            "Usar LLM para matching semántico: auto (Gemini -> OpenCode -> "
            "Ollama), gemini, opencode, ollama o none"
        ),
    )

    sub.add_parser("list", help="Listar ofertas almacenadas")
    sub.add_parser("history", help="Ver historial de ejecuciones")

    summary_parser = sub.add_parser(
        "summary", help="Generar el resumen Markdown de una ejecución"
    )
    summary_parser.add_argument(
        "--run-id", type=int, default=None, help="Id de runs; por defecto el último"
    )
    summary_parser.add_argument(
        "--min-score", type=float, default=30.0,
        help="Umbral de relevancia (default: 30)",
    )
    summary_parser.add_argument(
        "--limit", type=int, default=15, help="Filas del top (default: 15)"
    )
    summary_parser.add_argument(
        "--output", default="-", help="Archivo de salida; '-' escribe en stdout"
    )
    summary_parser.add_argument(
        "--db", default=None, help="Ruta alternativa a jobs.db"
    )

    args = parser.parse_args()

    if args.command == "run":
        cmd_run(llm=args.llm)
    elif args.command == "list":
        cmd_list()
    elif args.command == "history":
        cmd_history()
    elif args.command == "summary":
        from .summary import summary_cli

        return summary_cli(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    cli()
