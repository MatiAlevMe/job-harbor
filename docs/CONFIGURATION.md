# Configuration Guide

## Prerequisites

- Python 3.12+
- Git
- Playwright browsers (installed automatically)

## Quick Start

### 1. Clone the repository

```bash
git clone https://github.com/MatiAlevMe/job-harbor.git
cd job-harbor
```

### 2. Create virtual environment

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -e .
```

### 4. Install Playwright browsers

```bash
playwright install chromium
```

### 5. Configure environment

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `GEMINI_API_KEY` | No* | API key for Gemini LLM matcher ([get one free](https://aistudio.google.com/apikey)) |
| `GEMINI_MODELS` | No | Ordered Gemini fallback chain, comma-separated (default: `gemini-3.5-flash-lite,gemini-3.1-flash-lite`) |
| `GEMINI_MODEL` | No | Single Gemini model; used only when `GEMINI_MODELS` is unset |
| `GEMINI_JSON_MODE` | No | `1` enables strict JSON mode; off by default for model compatibility |
| `OPENCODE_API_KEY` | No* | OpenCode Go API key, used as the fallback after Gemini |
| `OPENCODE_GO_BASE_URL` | No | OpenCode Go base URL (default: `https://opencode.ai/inference/go`) |
| `OPENCODE_GO_MODELS` | No | Go fallback models, comma-separated (default: `mimo-v2.6-flash`) |
| `OPENCODE_TIMEOUT_SECONDS` | No | HTTP timeout for OpenCode Go (default: `30`) |
| `OPENCODE_RETRY_ATTEMPTS` | No | HTTP retries for OpenCode Go (default: `2`) |
| `LLM_MAX_JOBS` | No | Jobs refined by the LLM per run (default: `40`) |
| `LLM_MIN_KEYWORD_SCORE` | No | Minimum keyword score to enter the LLM batch (default: `25`) |
| `LLM_MAX_CALLS` | No | Total LLM calls per run (default: `60`; workflow uses `90`) |
| `LLM_CACHE_TTL_DAYS` | No | Evaluation cache TTL (default: `30`) |
| `GUIA_LABORAL_PATH` | No | Path to `guia-laboral` repo (default: `../guia-laboral`) |
| `JOB_HARBOR_PROFILE_PATH` | No | Declarative `profile.yaml` or a directory that contains it; takes precedence over `GUIA_LABORAL_PATH` |
| `JOB_HARBOR_REQUIRE_PROFILE` | No | `1` makes a missing profile fail instead of using the fallback |
| `JOB_HARBOR_EXPERIENCE_YEARS` | No | Declared years of experience for seniority and gap rules (default: `1.5`) |
| `JOB_HARBOR_HTTP_RATE_SECONDS` | No | Default pause between HTTP requests per host (default: `1.0`) |
| `JOB_HARBOR_RATE_LIMIT_DISABLED` | No | `1` disables rate limiting; use only for tests |
| `JOB_HARBOR_COMPANIES_PATH` | No | Path to the private company registry; defaults to `config/companies.yaml` when that file exists |
| `JOB_HARBOR_ATS_MAX_PER_COMPANY` | No | Maximum jobs fetched per company from direct ATS sources (default: `10`) |
| `JOB_HARBOR_CONFIG_PATH` | No | Path to the runtime config; defaults to `config.yaml` at the repository root. A missing explicit path fails instead of silently using another profile's queries |
| `JOB_HARBOR_ENGINE_SHA` | No | Engine commit recorded in `runs.engine_sha`; the workflow sets it from the `job-harbor` checkout |
| `OLLAMA_BASE_URL` | No | Ollama endpoint (default: `http://localhost:11434`) |
| `OLLAMA_MODEL` | No | Ollama model name (default: `phi4-mini`) |
| `OPENAI_COMPATIBLE_API_KEY` | No | Bearer token for a generic OpenAI-compatible service |
| `OPENAI_COMPATIBLE_BASE_URL` | No | Base URL, for example `https://api.groq.com/openai/v1` |
| `OPENAI_COMPATIBLE_MODELS` | No | Ordered model list (default: `openai/gpt-oss-120b`) |
| `OPENAI_COMPATIBLE_PATH` | No | Chat path appended to the base URL (default: `/chat/completions`) |
| `OPENAI_COMPATIBLE_RATE_SECONDS` | No | Pause between calls per host (default: `20`; Groq needs it for TPM) |
| `OPENAI_COMPATIBLE_TIMEOUT_SECONDS` | No | HTTP timeout (default: `60`) |
| `OPENAI_COMPATIBLE_RETRY_ATTEMPTS` | No | Retries per call (default: `2`) |

*\*Required only for the corresponding LLM provider. With `--llm auto`, the
chain tries Gemini, then OpenCode Go, then Ollama.*

## How the profile (CV) is loaded

The profile can be declared in two ways. Both produce the same `Profile` object and are read with
required mode enabled by the private runner.

**1. Declarative `profile.yaml` (domain-neutral).** Point `JOB_HARBOR_PROFILE_PATH` to the file or to
a directory that contains `profile.yaml`:

```yaml
name: Nombre Apellido
title: Tecnóloga Médica
education: Tecnología Médica — Universidad Ejemplo (2021-2026)
summary: Experiencia en citología y atención al cliente.
experience_years: 1.5
languages: [Spanish, English B2]
skills: [Citología, Histotecnología, Atención al cliente]
skill_vocabulary: [Citología, Histotecnología, Inmunofluorescencia, Atención al cliente]
locations: [Viña del Mar, Valparaíso, Quilpué]
evidence: [Citología: 250 a 450 láminas diarias]
```

- `name` and at least one `skill` are required; anything else is optional.
- `skill_vocabulary` lists the terms detected in offers. It defaults to `skills`, so a declarative
  profile never inherits the software vocabulary.
- `experience_years` defaults to `JOB_HARBOR_EXPERIENCE_YEARS` and then to `1.5`.
- `locations` defaults to the built-in list when omitted.
- `empty_skill_score` (default `50`) is the technical score when no vocabulary term appears in the
  offer. Lower it for niche profiles so unrelated offers fall below the threshold.
- `require_skill_match` (default `false`) marks an offer as ineligible when it contains no vocabulary
  term at all. Use it for niche profiles that cannot afford unrelated offers in the digest.
- `mention_policy` filters by professional mention:

```yaml
mention_policy:
  required_any: [morfofisiopatología, citodiagnóstico, citología, histotecnología]
  deferred_any: [imagenología, física médica, oftalmología, bioanálisis, radioterapia]
  default: defer        # include|defer when no mention is stated
```

An explicit required mention wins over a deferred one. A deferred mention makes the offer ineligible
with its reason recorded in the database, so it stays auditable outside the digest.
- `location_policy` replaces the hardcoded location rules for this profile:

```yaml
location_policy:
  onsite_areas:            # first match wins; accents are ignored
    - {names: [Reñaca], score: 100}
    - {names: [Viña del Mar], score: 96}
    - {names: [Concón], score: 92}
    - {names: [Valparaíso], score: 88}
    - {names: [Quilpué, Villa Alemana], score: 78}
  other_chile: false       # false rejects any other Chilean city
  santiago: {min_score: 85, score: 40}   # eligible only if the final score reaches the gate
  remote: 80               # false disables remote; a number is its modality score
```

Profiles without `location_policy` keep the original rules.
- The file hash is the profile hash, so the LLM cache invalidates when the profile changes.

**2. `guia-laboral` AsciiDoc (the original flow).** The source files are:

- `cv/cv-es.adoc` for structured fields, skills and projects;
- `resume/resume-es.adoc` for the curated resume and the LLM context.

Resolution order: `JOB_HARBOR_PROFILE_PATH` (file or directory), then `profile.yaml` inside the
resolved repository, then `guia-laboral/cv/cv-es.adoc` and `resume/resume-es.adoc`.
`GUIA_LABORAL_PATH` keeps working as the repository path.

The PDF files in `dist/`, the cover letters and the reference sheets are **not** input for the
matcher. The profile does not use target roles or role-specific resume variants.

**Local mode:** It looks for `../guia-laboral` (sibling directory). If the repo is elsewhere, set
`GUIA_LABORAL_PATH` in `.env`. When `GUIA_LABORAL_PATH` is set, the loader uses that path and does not
silently search another checkout.

**GitHub Actions:** The workflow checks out `MatiAlevMe/guia-laboral` as a sibling directory. If the
profile repo is private, add a `GH_PAT` secret with read access to it.

**Required mode:** Set `JOB_HARBOR_REQUIRE_PROFILE=1` to fail when the repository or a source file is
missing. The private runner enables this mode and sets `JOB_HARBOR_EXPERIENCE_YEARS` explicitly.

**Fallback:** Without required mode, if no `guia-laboral` repo is found, a minimal default profile is
used. The fallback does not contain roles or role variants.

## Search sources and queries

`config.yaml` (or the file in `JOB_HARBOR_CONFIG_PATH`) declares which sources run and what each one
searches. Every key is optional: omitted values fall back to the engine defaults, which preserve the
original behavior of the scrapers.

```yaml
sources:
  enabled: [remoteok, himalayas, remotive, getonboard, vacantesdigitales, jooble, linkedin, ats]
  limit: 20
  linkedin:
    queries:
      - [developer, Chile]
      - [engineer, Remote]
    title_keywords: [engineer, developer, qa]
  jooble:
    queries: [backend engineer, QA automation engineer]
    exclude_title_words: [sales, nurse]
preferences:
  locations: [Viña del Mar, Valparaíso, Santiago]
  min_match_score: 30
```

- Lists replace the default list; dictionaries merge with the defaults. A config that only tunes
  Jooble keeps the LinkedIn defaults.
- `sources.enabled` only accepts known source names; anything else fails the run.
- `sources.limit` caps the offers requested per source.
- `linkedin.queries` holds `[keyword, location]` pairs. `linkedin.title_keywords` decides which
  titles survive the search card filter.
- `jooble.exclude_title_words: []` disables the English non-tech title filter, which is required for
  profiles outside software.
- `preferences.locations` is informational for now; the matcher uses the locations declared in the
  profile.

`sources.chiletrabajos` is opt-in: it is not part of the default `enabled` list and it requires at
least one query. `region` is the board's numeric region code (`1014` is Valparaíso). The scraper
fetches the first few detail pages to replace the search snippet with the full description.

`title_keywords` is optional and keeps only the cards whose title mentions one of the terms, accent
insensitive. It exists because a broad query such as `laboratorio clínico` also returns secretaries,
nursing assistants and sales roles; without the key every card of an accepted page is kept.

```yaml
sources:
  enabled: [chiletrabajos]
  chiletrabajos:
    queries: [tecnólogo médico, citología, vendedora]
    region: 1014
    title_keywords: [tecnólogo, citodiagnóstico, histotecnología]
```

`bne` and `computrabajo` are also opt-in and also require at least one query. They add two more
inventories for the Valparaíso job market:

```yaml
sources:
  enabled: [bne, computrabajo]
  bne:
    queries: [vendedor, tecnólogo médico]
    region: 375
  computrabajo:
    queries: [vendedor, tecnólogo médico]
```

- `bne` reads the board's JSON search API (`POST /api/ofertas/busqueda`) with one request per query.
  `region` is the numeric region id; `375` is Valparaíso and the default. Descriptions come from the
  search payload and the public URL is `https://www.bne.gob.cl/ofertas/{id}`.
- `computrabajo` is fixed to Valparaíso. It reads the HTML search page at
  `/trabajo-de-{keyword}-en-valparaiso` and parses one card per offer. The list carries no snippet,
  so the description is built from title, company and location; relative dates ("Hace 2 horas",
  "Ayer") become ISO dates. Only the public HTML is fetched: the endpoints disallowed by robots
  (`/_services/`, `/Ajax/`) are never called.
- When a local search finds nothing, the board's own page may show offers from other regions; the
  location policy in the matcher decides which locations are acceptable.
- An enabled opt-in source without queries fails the run instead of searching with an empty list.

## Generic OpenAI-compatible provider (Groq)

Any service with the OpenAI chat schema works. The provider is skipped when `OPENAI_COMPATIBLE_API_KEY`
or `OPENAI_COMPATIBLE_BASE_URL` is missing, so it can be enabled per repository with secrets.

```bash
OPENAI_COMPATIBLE_BASE_URL=https://api.groq.com/openai/v1
OPENAI_COMPATIBLE_MODELS=openai/gpt-oss-120b
OPENAI_COMPATIBLE_API_KEY=<key>
OPENAI_COMPATIBLE_RATE_SECONDS=20
```

Groq's free tier allows 100 requests per day but only 8K tokens per minute, so a run of 20 offers needs
spacing. With `--llm auto` the chain is Gemini, then this provider, then OpenCode Go, then Ollama; each
one is skipped when it has no key or is unreachable.

## Direct ATS sources

The engine can query company job boards directly through Greenhouse, Lever, Ashby, Workable and
Teamtailor. Each adapter normalizes the posting into the same `Job` model, so ATS offers go through
the same dedupe, eligibility and scoring path as the aggregators.

The list of companies is **private configuration**. The public repo ships only
`config/companies.example.yaml` with fictional companies:

```yaml
companies:
  - name: Acme
    ats: greenhouse
    slug: acme
    priority: 1
    careers_url: https://example.com/careers
    watchlist: true
    enabled: true
```

- `ats`: `greenhouse`, `lever`, `ashby`, `workable` or `teamtailor`.
- `slug`: the company identifier used by that ATS.
- `priority`: query/log order only; it **does not** add score.
- `watchlist`: reserves up to 5 places in the LLM batch; it **does not** add score.
- `enabled`: `false` skips the company without deleting it.

Resolution order: `JOB_HARBOR_COMPANIES_PATH`, then `config/companies.yaml` next to `config.yaml`.
A missing default file means "no ATS sources"; a missing or invalid explicit path fails the run.

Each board is queried once with a per-company cap (`JOB_HARBOR_ATS_MAX_PER_COMPANY`, default 10) and
the shared HTTP client applies the per-host rate limit and retry policy. A failing board is reported
and skipped; it does not abort the other sources. Duplicate offers are merged with the aggregators by
company, title and location.

## LLM Configuration

### Option A: Gemini API (online, free tier)

1. Go to https://aistudio.google.com/apikey
2. Click "Create API Key"
3. Copy the key
4. Add to `.env`:

```
GEMINI_API_KEY=AIzaSy...
```

**Fallback chain:** set `GEMINI_MODELS` with comma-separated models. The first one is tried first;
if it returns 429/5xx, a retired model or invalid JSON, the next one is used.

```env
GEMINI_API_KEY=...
GEMINI_MODELS=gemini-3.5-flash-lite,gemini-3.1-flash-lite
```

`GEMINI_MODEL` remains supported for a single model. `gemini-2.0-flash-lite` is retired.
Strict JSON mode (`GEMINI_JSON_MODE=1`) is optional and **off by default**: some Gemini models
reject `responseMimeType`; the prompt already requests JSON and the parser tolerates fences.

### Option B: OpenCode Go (fallback after Gemini)

OpenCode Go is an OpenAI-compatible gateway. It is optional: the chain skips it when
`OPENCODE_API_KEY` is empty.

```env
OPENCODE_API_KEY=...
OPENCODE_GO_BASE_URL=https://opencode.ai/inference/go
OPENCODE_GO_MODELS=deepseek-v4.1-flash,mimo-v2.6-flash
```

- `deepseek-v4.1-flash` is the primary Go fallback; `mimo-v2.6-flash` is the secondary.
- The provider sends `x-opencode-session` and a `job-harbor` user agent.
- Use only models with acceptable retention for profile data; do not use `*-free` models.

### Option C: Ollama (local, fully offline)

Use Ollama with a model you already have installed:

```bash
ollama run phi4-mini
```

Configure `.env`:

```env
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=phi4-mini
```

Run with:

```bash
python -m job_harbor run --llm ollama
```

Other models: `qwen3:1.7b` (lighter), `qwen3:8b` (better quality), `deepseek-r1:7b`.

### Option D: No LLM (keyword matching only)

Just don't use `--llm`, or pass `--llm none`. The keyword matcher runs by default.

```bash
python -m job_harbor run
python -m job_harbor run --llm none
```

### Fallback, rate limits and cache

- `--llm auto` (default when the flag is used without a value): Gemini → OpenCode Go → Ollama.
- `--llm gemini`, `--llm opencode`, `--llm ollama`: force one provider.
- 429/5xx/timeouts are retried with exponential backoff and jitter; `Retry-After` is respected.
- Each model has a circuit breaker: after 3 consecutive retryable failures it is skipped for 15 minutes.
- At most 25 jobs and 60 calls per run. Evaluations are cached by description + profile + model +
  rubric for 30 days.
- If every provider fails, the keyword score is preserved.

## Profile Configuration

The profile is automatically loaded from `guia-laboral/cv/cv-es.adoc` and
`guia-laboral/resume/resume-es.adoc`. If the repo is not at the default location, set
`GUIA_LABORAL_PATH` in `.env`.

You can override preferences in `config.yaml` (auto-created on first run):

```yaml
preferences:
  locations:
    - "Viña del Mar"
    - "Valparaíso"
    - "Reñaca"
    - "Santiago"
    - "Remoto Chile"
    - "Remoto Mundial"
  min_match_score: 30
```

There is no `keywords` list and no target-role list. The score is based on skills, experience,
seniority, location, salary and recency.

## Running

```bash
# Basic run (keyword matching only, no LLM)
python -m job_harbor run

# Full fallback chain: Gemini -> OpenCode Go -> Ollama
python -m job_harbor run --llm
python -m job_harbor run --llm auto

# Force one backend
python -m job_harbor run --llm gemini
python -m job_harbor run --llm opencode
python -m job_harbor run --llm ollama

# Explicit keyword-only mode
python -m job_harbor run --llm none

# Show all stored jobs
python -m job_harbor list

# Show match history
python -m job_harbor history

# Markdown summary of the latest run (or a specific one)
python -m job_harbor summary
python -m job_harbor summary --run-id 12 --limit 10
python -m job_harbor summary --output summary.md
```

## Observability

Every run opens a row in `runs` before scraping and closes it with counts and metadata:

| Column | Meaning |
|---|---|
| `profile_sha`, `engine_sha` | SHA-256 of the loaded profile and engine commit |
| `llm_model` | Effective model(s) used; empty for keyword-only runs |
| `llm_calls`, `llm_failures`, `llm_cached`, `llm_skipped` | LLM budget telemetry |
| `sources_json` | Per-source counts and errors |
| `eligible_jobs` | Eligible offers in this run |
| `started_at`, `finished_at` | Run duration |

Each `jobs` row also keeps `profile_sha`, `first_seen_run`, `llm_model`, `llm_score`, `eligible`,
`eligibility_reason` and the JSON `score_breakdown`. Migrations are idempotent: opening an old
`jobs.db` adds the missing columns without touching existing rows.

`python -m job_harbor summary` renders the same Markdown the workflow appends to
`$GITHUB_STEP_SUMMARY`: run metadata, totals, top offers with modality/source/reason, and per-source
counts or errors. It never prints API keys, profile contents, contact data or full descriptions.
Use `--db <path>` to read an artifact from another directory.

## GitHub Actions Setup

The workflow runs automatically Mon-Fri at 9 AM Chile time.

### Setup steps:

1. Keep `guia-laboral` accessible to the runner.
   - If it is public, no token is needed for checkout.
   - If it is private, add `GH_PAT` as a repository secret with read access to it.
2. Go to your repo → Settings → Secrets and variables → Actions
3. Add `GEMINI_API_KEY` as a repository secret (optional, needed only for Gemini matching)
4. Optionally add `OPENCODE_API_KEY` for the OpenCode Go fallback
5. Optionally add `GEMINI_MODELS` and `OPENCODE_GO_MODELS` to override the default chains
6. Optionally set `LLM_MAX_JOBS`, `LLM_MIN_KEYWORD_SCORE`, `LLM_MAX_CALLS` and
   `LLM_CACHE_TTL_DAYS`
7. Set `JOB_HARBOR_REQUIRE_PROFILE=1` in the workflow and declare
   `JOB_HARBOR_EXPERIENCE_YEARS` explicitly for the private runner.

### Where do results go?

| Output | Location | How to access |
|--------|----------|---------------|
| **Database** | GitHub Actions cache | Persists between runs automatically |
| **Artifact** | Actions → Run → Artifacts | Download `job-results` (the `jobs.db` file) |
| **Summary** | Actions → Run → Summary | Run metadata plus top 15, generated by `python -m job_harbor summary` |
| **Notifications** | ❌ Not included (v2) | Planned: Telegram/WhatsApp via OpenClaw |

### Understanding job-match scores from GitHub Actions

The Step Summary is generated by `python -m job_harbor summary` and shows the run metadata, totals,
the top 15 offers and per-source results:

```
## Job Harbor Results

**Ejecución:** #8 · 2026-12-01T13:00:00 UTC · 12m 34s
**Perfil:** `ab12cd34` · **Motor:** `ef56gh78`
**LLM:** gemini-3.5-flash-lite · llamadas 25 · caché 8 · fallos 0 · omitidas 2
```

Each workflow run also:
- Caches the SQLite DB so duplicates aren't re-saved
- Uploads the DB as an artifact for 30 days
- Records model, cache, failures, sources and SHA in `runs`

## Post-MVP (Future)

See `docs/PLAN.md` for the full roadmap. Planned improvements:

- **v1.1** Streamlit UI (web dashboard) — already scaffolded as `app.py`
- **v2.0** OpenClaw skill + Telegram/WhatsApp alerts
- **v3.0** More sources (Kibernum, Globant, Accenture direct scraping; AngelList, WeWorkRemotely)

## Streamlit UI (v1.1, optional)

```bash
streamlit run app.py
```

Deploy to Streamlit Community Cloud:
1. Push repo to GitHub
2. Go to https://streamlit.io/cloud
3. Connect repo and deploy
4. Add `GEMINI_API_KEY` as a Streamlit secret
