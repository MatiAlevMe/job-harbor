"""Job Harbor CLI — main entrypoint."""

import datetime
import os
import subprocess
import sys
import argparse
import time
import uuid
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.markdown import Markdown

from .model import Job
from .profile import load_profile
from .scrapers import RemoteOKScraper, HimalayasScraper, RemotiveScraper, GetOnBoardScraper, VacantesDigitalesScraper, JoobleScraper, LinkedInScraper, ChiletrabajosScraper, BNEScraper, ComputrabajoScraper, EmpleosPublicosScraper
from .scrapers.ats import ATSScraper, CompanyRegistryError, load_companies
from .matcher import (
    KeywordMatcher,
    LLMMatcher,
    apply_experience_cap,
    dedupe_jobs,
    experience_cap,
    integrate_filter,
)
from . import db
from .run_config import (
    DEFAULT_ENABLED,
    ensure_config,
    load_config,
)

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

console = Console()

SOURCE_FACTORIES = {
    "remoteok": RemoteOKScraper,
    "himalayas": HimalayasScraper,
    "remotive": RemotiveScraper,
    "getonboard": GetOnBoardScraper,
    "vacantesdigitales": VacantesDigitalesScraper,
    "jooble": JoobleScraper,
    "linkedin": LinkedInScraper,
    "chiletrabajos": ChiletrabajosScraper,
    "bne": BNEScraper,
    "computrabajo": ComputrabajoScraper,
    "empleos_publicos": EmpleosPublicosScraper,
}

DOTENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"


def _load_dotenv():
    if DOTENV_PATH.exists():
        with open(DOTENV_PATH) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, val = line.split("=", 1)
                    os.environ.setdefault(key.strip(), val.strip())


def _select_llm_candidates(
    jobs: list[Job],
    min_score: float,
    max_jobs: int,
    max_per_company: int = 3,
    watchlist: Optional[set[str]] = None,
    watchlist_slots: int = 5,
    top_guaranteed: int = 15,
) -> list[Job]:
    """Pick current-run jobs for LLM refinement.

    The top ``top_guaranteed`` jobs are always evaluated, so the LLM sees the
    whole top of the ranking. The company cap only applies to the band below
    that top. Watchlist companies get up to ``watchlist_slots`` reserved places
    in the band; this only changes who is reviewed, not the score.

    Only the current keyword score is used. Old scores from previous runs must
    not consume the LLM budget.
    """
    if max_jobs <= 0:
        return []

    candidates = [
        job
        for job in jobs
        if job.eligible and float(job.match_score or 0) >= min_score
    ]
    candidates.sort(
        key=lambda item: (
            -float(item.match_score or 0),
            (item.company or "").strip().casefold(),
            item.url or "",
        )
    )

    unique: list[Job] = []
    seen_urls: set[str] = set()
    for job in candidates:
        key = job.url or f"{job.company}|{job.title}|{job.location}"
        if key in seen_urls:
            continue
        seen_urls.add(key)
        unique.append(job)
    candidates = unique

    selected: list[Job] = []
    selected_urls: set[str] = set()
    per_company: dict[str, int] = {}

    def company_key(job: Job) -> str:
        return (job.company or "sin-especificar").strip().casefold()

    def take(job: Job, *, enforce_company_cap: bool) -> bool:
        if job.url and job.url in selected_urls:
            return False
        company = company_key(job)
        if (
            enforce_company_cap
            and per_company.get(company, 0) >= max_per_company
        ):
            return False
        selected.append(job)
        if job.url:
            selected_urls.add(job.url)
        per_company[company] = per_company.get(company, 0) + 1
        return True

    top_count = min(len(candidates), max_jobs, max(0, top_guaranteed))
    for job in candidates[:top_count]:
        take(job, enforce_company_cap=False)

    watch_keys = {
        name.strip().casefold() for name in (watchlist or set()) if name
    }
    if watch_keys and watchlist_slots > 0:
        reserved = 0
        for job in candidates[top_count:]:
            if reserved >= watchlist_slots or len(selected) >= max_jobs:
                break
            if company_key(job) in watch_keys:
                if take(job, enforce_company_cap=True):
                    reserved += 1

    for job in candidates[top_count:]:
        if len(selected) >= max_jobs:
            break
        take(job, enforce_company_cap=True)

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
    experience_years: float = 0.0,
):
    """Integrate the LLM score as a filter and persist the breakdown.

    The keyword score is the base. A clear mismatch (LLM < 30) caps the job at
    40; a strong fit (LLM >= 80) adds up to 5 points; the 30-80 band is left
    untouched because that is where providers disagree most. The experience cap
    is applied once at the end and never subtracted twice.
    """
    keyword_score = float(job.match_score or 0)
    breakdown = dict(job.score_breakdown or {})
    required_years = float(breakdown.get("required_years") or 0)
    cap = experience_cap(required_years, experience_years)
    integration = integrate_filter(keyword_score, llm_score, cap=cap)

    breakdown["keyword_score"] = keyword_score
    breakdown["llm_score"] = float(llm_score)
    breakdown["llm_veto"] = integration.veto
    breakdown["llm_bonus"] = integration.bonus
    breakdown["llm_adjustment"] = integration.adjustment
    breakdown["experience_cap"] = (
        integration.cap if integration.cap is not None else cap
    )
    breakdown["final_score"] = integration.final_score
    if result is not None:
        breakdown["llm_model"] = result.model
        breakdown["llm_provider"] = result.provider
        breakdown["skills_gap"] = sorted(
            set(job.skill_gaps) | set(result.skills_gap)
        )[:10]
    elif model:
        breakdown["llm_model"] = model

    if "keyword" not in reason.lower():
        if integration.veto:
            detail = "veto"
        elif integration.bonus:
            detail = f"+{integration.bonus:g}"
        else:
            detail = "sin cambio"
        reason = (
            f"{reason} | keyword {keyword_score:.0f} · "
            f"IA {float(llm_score):.0f} ({detail}) → "
            f"{integration.final_score:.0f}"
        )

    db.update_job_score(
        job.url,
        integration.final_score,
        reason,
        eligible=job.eligible,
        eligibility_reason=job.eligibility_reason,
        score_breakdown=breakdown,
        llm_score=float(llm_score),
        llm_model=result.model if result is not None else model,
        run_id=run_id,
        llm_run_id=run_id,
    )
    job.match_score = integration.final_score
    job.match_reason = reason
    job.score_breakdown = breakdown
    return integration.final_score


def cmd_run(llm: Optional[str] = None):
    _load_dotenv()
    path = ensure_config()
    config = load_config(path)
    db.init_db()

    with console.status("[bold cyan]Loading profile...") as status:
        profile = load_profile()
        source = (
            os.environ.get("JOB_HARBOR_PROFILE_PATH")
            or os.environ.get("GUIA_LABORAL_PATH", "auto")
        )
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

    sources_config = config.get("sources") or {}
    enabled = sources_config.get("enabled", list(DEFAULT_ENABLED))
    search_limit = int(sources_config.get("limit", 20))

    scrapers = []
    for name in enabled:
        if name == "ats":
            continue
        options = sources_config.get(name) or {}
        factory = SOURCE_FACTORIES[name]
        if name == "linkedin":
            scrapers.append(
                factory(
                    queries=options.get("queries"),
                    title_keywords=options.get("title_keywords"),
                )
            )
        elif name == "jooble":
            scrapers.append(
                factory(
                    queries=options.get("queries"),
                    exclude_title_words=options.get("exclude_title_words"),
                )
            )
        elif name == "chiletrabajos":
            scrapers.append(
                factory(
                    queries=options.get("queries"),
                    region=options.get("region"),
                    title_keywords=options.get("title_keywords"),
                )
            )
        elif name == "bne":
            scrapers.append(
                factory(
                    queries=options.get("queries"),
                    region=options.get("region"),
                )
            )
        elif name == "computrabajo":
            scrapers.append(factory(queries=options.get("queries")))
        elif name == "empleos_publicos":
            scrapers.append(
                factory(
                    queries=options.get("queries"),
                    region=options.get("region"),
                )
            )
        else:
            scrapers.append(factory())

    if companies and "ats" in enabled:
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
                else scraper.scrape(limit=search_limit)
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
        db.save_job(job, run_id=run_id, profile_sha=profile.profile_hash)
        breakdown = kw_matcher.evaluate(job)
        breakdown.score = apply_experience_cap(
            breakdown.score,
            breakdown.required_years,
            profile.experience_years,
        )
        job.match_score = breakdown.score
        job.score_breakdown = breakdown.as_dict()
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
    llm_selected = 0
    llm_evaluated = 0
    llm_failed = 0
    llm_duration_ms = 0
    llm_errors: list[str] = []
    llm_mixed = False

    if llm and llm != "none":
        status.update("[bold cyan]Running LLM matcher...")
        llm_started = time.monotonic()
        llm_matcher = None
        try:
            session_id = (
                f"ses_jobharbor_{datetime.datetime.now():%Y%m%d%H%M%S}_"
                f"{uuid.uuid4().hex[:6]}"
            )
            llm_matcher = LLMMatcher(profile, backend=llm, session_id=session_id)
            min_keyword = _env_number("LLM_MIN_KEYWORD_SCORE", 25.0, float)
            max_jobs = _env_number("LLM_MAX_JOBS", 40, int)
            candidates = _select_llm_candidates(
                all_jobs,
                min_keyword,
                max_jobs,
                watchlist=ats_scraper.watchlist if ats_scraper else None,
            )
            llm_selected = len(candidates)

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
                        experience_years=profile.experience_years,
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
                _apply_llm_result(
                    job,
                    result.score,
                    reason,
                    result,
                    run_id=run_id,
                    experience_years=profile.experience_years,
                )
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
            llm_evaluated = evaluated
            llm_failed = failed
            llm_errors = [str(error)[:160] for error in stats.errors[-5:]]
            llm_mixed = len(llm_models) > 1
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
            llm_errors.append(f"matcher: {str(e)[:160]}")
            console.print(f"  [red]LLM matcher error: {e}[/red]")
        finally:
            llm_duration_ms = int((time.monotonic() - llm_started) * 1000)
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
        llm_selected=llm_selected,
        llm_evaluated_jobs=llm_evaluated,
        llm_failed_jobs=llm_failed,
        llm_duration_ms=llm_duration_ms,
        llm_errors=llm_errors,
        llm_mixed=llm_mixed,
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
        choices=["auto", "gemini", "openai", "opencode", "ollama", "none"],
        help=(
            "Usar LLM para matching semántico: auto (Gemini -> OpenAI-compatible -> "
            "OpenCode -> Ollama), gemini, openai, opencode, ollama o none"
        ),
    )

    sub.add_parser("list", help="Listar ofertas almacenadas")
    sub.add_parser("history", help="Ver historial de ejecuciones")

    dedupe_parser = sub.add_parser(
        "dedupe", help="Detectar y fusionar duplicados históricos de jobs.db"
    )
    dedupe_parser.add_argument(
        "--apply",
        action="store_true",
        help="Aplicar los cambios; sin esta bandera solo simula (dry-run)",
    )
    dedupe_parser.add_argument(
        "--json", action="store_true", help="Imprimir el reporte en JSON"
    )
    dedupe_parser.add_argument(
        "--db", default=None, help="Ruta alternativa a jobs.db"
    )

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
    elif args.command == "dedupe":
        from .cleanup import cleanup_cli

        return cleanup_cli(args)
    elif args.command == "summary":
        from .summary import summary_cli

        return summary_cli(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    cli()
