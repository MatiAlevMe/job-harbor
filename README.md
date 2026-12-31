# 🦀 Job Harbor

> Encuentra las mejores ofertas de empleo tech alineadas a tu perfil profesional. Sin costo.

Job Harbor lee tu perfil desde [`guia-laboral`](https://github.com/MatiAlevMe/guia-laboral), busca ofertas en múltiples fuentes (LinkedIn, GetOnBoard, RemoteOK, Himalayas, Remotive, VacantesDigitales, Jooble), las matchea con keyword matching + una cadena LLM con fallback (Gemini free tier → OpenCode Go → Ollama) y te entrega un ranking de mejores oportunidades.

El perfil se describe por skills, experiencia, educación y ubicación. No usa roles objetivo ni
variantes de resume por rol; los PDF de `dist/` son artefactos para personas y no son entrada del
matcher.

**Costo total: $0**

## Stack

`Python` · `Playwright` · `Requests` + `BeautifulSoup` · `SQLite` · `Gemini API` · `OpenCode Go` · `Ollama` · `GitHub Actions`

## Arquitectura

```
┌─────────────────────────┐         ┌──────────────────────────┐
│  job-harbor (PÚBLICO)   │         │  guia-laboral (perfil)   │
│  ├─ scrapers/           │ ◄────── │  ├─ cv/cv-es.adoc        │
│  ├─ matcher/            │  lee    │  └─ resume/resume-es.adoc│
│  └─ main.py             │         └──────────────────────────┘
└─────────────────────────┘
           │
           │  (ejecutado por)
           ▼
┌─────────────────────────┐
│    job-harbor-priv      │  ← REPO PRIVADO
│  (P R I V A D O)        │     Solo este repo corre el daily
│  └─ .github/workflows/  │     scrape y guarda los resultados
│     scrape.yml          │     (no visible públicamente)
└─────────────────────────┘
```

El **código** vive en el repo público (para portfolio). El **daily scrape** y sus resultados corren en un repo privado separado, para que nadie más pueda ver ni disparar las búsquedas diarias.

## Inicio rápido (local)

```bash
git clone https://github.com/MatiAlevMe/job-harbor.git
cd job-harbor
python -m venv .venv && .venv\Scripts\activate   # o source .venv/bin/activate
pip install -e .
cp .env.example .env                              # configura GEMINI_API_KEY y JOOBLE_API_KEY
python -m job_harbor run
```

## Configurar el daily scrape (privado)

1. Crea un repo **privado** (ej: `MatiAlevMe/job-harbor-priv`).
2. Copia `.github/workflows/scrape.private-template.yml` a ese repo como `.github/workflows/scrape.yml`.
3. En el repo privado: `Settings → Secrets and variables → Actions` y agrega:
   - `GEMINI_API_KEY` — de https://aistudio.google.com/apikey
   - `OPENCODE_API_KEY` — clave de OpenCode Go para el fallback (opcional)
   - `JOOBLE_API_KEY` — de https://jooble.org/api/about
   - `GH_PAT` — Personal Access Token con acceso de lectura a `guia-laboral` (si el perfil es privado)
4. Listo: corre automáticamente Lun–Vie 9:00 AM (Chile). También puedes dispararlo manualmente con `workflow_dispatch`.

> 💡 El cron y la configuración ya vienen listos en el template. Solo necesitas el repo privado y sus secrets.

## Fuentes de ofertas

| Scraper | Alcance |
|---------|---------|
| `linkedin` | Chile + Remote (tech) |
| `getonboard` | LATAM (feed RSS) |
| `vacantesdigitales` | LATAM (API JSON) |
| `remoteok` / `remotive` / `himalayas` | Global remoto |
| `jooble` | Multi-país (API) |
| `chiletrabajos` | Chile general (opt-in, requiere queries y región; `title_keywords` opcional filtra títulos) |
| `bne` | Chile general (API JSON de BNE, opt-in, requiere queries; región opcional, 375) |
| `computrabajo` | Valparaíso (HTML, opt-in, requiere queries) |
| `empleos_publicos` | Valparaíso, sector público (CSV oficial del Servicio Civil + ficha de `/pub/`, opt-in, requiere queries; región opcional) |
| `ats` | Greenhouse, Lever, Ashby, Workable y Teamtailor (registro privado de empresas) |

## Motor LLM

- `--llm auto` (recomendado): Gemini free tier → OpenCode Go → Ollama.
- `--llm gemini`, `--llm opencode`, `--llm ollama`: fuerza un proveedor.
- `--llm none`: solo keywords.
- Rate limit por host/proveedor, backoff exponencial con jitter, `Retry-After` y circuit breaker por modelo.
- Máximo 25 ofertas y 60 llamadas por ejecución; caché de 30 días por descripción + perfil + modelo + rúbrica.
- Si todos los proveedores fallan, se conserva el score keyword.

## Observabilidad

Cada ejecución deja una fila en `runs` con SHA del perfil y del motor, modelo efectivo, llamadas,
caché, fallos, omitidas, fuentes y conteos. Las ofertas guardan `first_seen_run`, `profile_sha`,
`llm_model`, `llm_score` y el desglose del score.

```bash
# Markdown del último run (o de uno concreto)
python -m job_harbor summary
python -m job_harbor summary --run-id 12 --limit 10
python -m job_harbor summary --output summary.md
```

El resumen imprime conteos, top de ofertas, modelo/caché/fallos, SHA cortos y fuentes. No imprime
claves, CV, datos de contacto ni descripciones completas. El workflow privado lo agrega a
`$GITHUB_STEP_SUMMARY` sin Python inline.

## Documentación

- [Plan del MVP](/docs/PLAN.md)
- [Guía de configuración](/docs/CONFIGURATION.md)
- 🏗️ [Arquitectura](https://gitdiagram.com/matialevme/job-harbor) — Diagrama generado desde el código
- 🔎 [Índice de código](https://gitingest.com/matialevme/job-harbor) — Volcado navegable del repositorio

## Cómo ver los resultados (en job-harbor-priv)

```bash
# Últimos runs
gh run list --workflow "Daily Job Scrape (PRIVATE)" --limit 5

# Ver el resumen de un run (Step Summary generado por `python -m job_harbor summary`)
gh run view <run-id> --log | Select-String "Relevantes|Modelo|Fuentes|✨"

# Descargar la base de datos
gh run download <run-id>   # → job-results/jobs.db

# Consultar la DB
sqlite3 job-results/jobs.db "SELECT title, match_score, match_reason FROM jobs WHERE match_reason LIKE '%IA:%' ORDER BY match_score DESC;"
```

## Licencia

MIT
