"""BNE scraper — Bolsa Nacional de Empleo (public JSON API, no auth).

The board exposes a Spring page at ``POST /api/ofertas/busqueda`` with the
search text in the body and the region id as ``idsRegion``. The API is not
documented, so the parser accepts either ``content`` or ``ofertas`` and reads
nested objects defensively. Queries and the region id come from the runtime
config; the source is opt-in.
"""

import datetime
from typing import Optional

from .base import Scraper
from ..model import Job

BASE_URL = "https://www.bne.gob.cl"
SEARCH_URL = f"{BASE_URL}/api/ofertas/busqueda"
OFFER_URL = f"{BASE_URL}/ofertas/{{id}}"

# Valparaíso. The API expects the numeric region id, not the board name.
DEFAULT_REGION = 375
MAX_PAGE_SIZE = 100

# The API sits behind an Azure Application Gateway that rejects the default
# ``python-requests`` user agent with a 403.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "es-CL,es;q=0.9",
    "Origin": BASE_URL,
    "Referer": f"{BASE_URL}/",
}

REMOTE_WORDS = ("remoto", "remota", "teletrabajo", "home office", "teleworking")


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def _nested(entry: dict, key: str, field: str) -> str:
    value = entry.get(key)
    if not isinstance(value, dict):
        return ""
    return _text(value.get(field))


def _salary(value) -> Optional[str]:
    """Read ``rangoSalarial`` as a string or as a nested object."""
    if isinstance(value, dict):
        for key in ("nombre", "descripcion", "rango", "valor"):
            text = _text(value.get(key))
            if text:
                return text
        return None
    text = _text(value)
    return text or None


def parse_offer_url(offer_id) -> str:
    return OFFER_URL.format(id=offer_id)


def has_offer_list(data) -> bool:
    """Tell a changed payload apart from a legitimately empty page."""
    if not isinstance(data, dict):
        return False
    return any(
        isinstance(data.get(key), list)
        for key in ("content", "ofertas", "results")
    )


def _iso_date(value) -> Optional[str]:
    text = _text(value)[:10]
    if not text:
        return None
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return None
    return text


def is_remote(entry: dict) -> bool:
    modality = " ".join(
        [
            _nested(entry, "tipoTrabajo", "nombre"),
            _nested(entry, "jornadaLaboral", "nombre"),
        ]
    ).lower()
    title = _text(entry.get("nombrePuesto")).lower()
    if any(word in title or word in modality for word in REMOTE_WORDS):
        return True
    if modality.strip():
        # The structured modality is authoritative: a description that merely
        # mentions remote work does not turn an onsite offer into a remote one.
        return False
    description = _text(entry.get("descripcion")).lower()
    return any(word in description for word in REMOTE_WORDS)


def parse_offers(data) -> list[dict]:
    """Return the offer list from a page, tolerating the field name."""
    if not isinstance(data, dict):
        return []
    for key in ("content", "ofertas", "results"):
        entries = data.get(key)
        if isinstance(entries, list):
            return entries
    return []


class BNEScraper(Scraper):
    def __init__(
        self,
        headless: bool = True,
        http=None,
        queries: Optional[list[str]] = None,
        region: Optional[int] = None,
    ):
        super().__init__(headless=headless, http=http)
        self.queries = [str(query) for query in (queries or [])]
        self.region = int(region) if region else DEFAULT_REGION

    def scrape(self, query: Optional[str] = None, limit: int = 20) -> list[Job]:
        queries = [query] if query else self.queries
        if not queries:
            return []

        size = max(1, min(int(limit), MAX_PAGE_SIZE))
        per_query = max(3, limit // len(queries) + 1) if not query else limit
        jobs: list[Job] = []
        seen_urls: set[str] = set()
        errors: list[str] = []

        for keyword in queries:
            if len(jobs) >= limit:
                break
            payload = {"texto": keyword, "idsRegion": [self.region]}
            try:
                data = self.http.post_json(
                    SEARCH_URL,
                    payload,
                    params={"page": 0, "size": size},
                    headers=HEADERS,
                )
            except Exception as exc:  # noqa: BLE001 - source errors are reported by the caller
                errors.append(str(exc)[:160])
                continue

            collected = 0
            entries = parse_offers(data)
            if not entries and not has_offer_list(data):
                errors.append("respuesta sin lista de ofertas")
                continue
            for entry in entries:
                if collected >= per_query or len(jobs) >= limit:
                    break
                job = self._parse_offer(entry)
                if job is None or job.url in seen_urls:
                    continue
                seen_urls.add(job.url)
                jobs.append(job)
                collected += 1

        if not jobs and errors:
            raise RuntimeError("BNE no devolvió ofertas: " + "; ".join(errors[:2]))
        return jobs[:limit]

    def _parse_offer(self, entry) -> Optional[Job]:
        if not isinstance(entry, dict):
            return None

        offer_id = entry.get("id")
        title = _text(entry.get("nombrePuesto"))
        if not offer_id or not title:
            return None

        company = (
            _nested(entry, "empresario", "nombreComercial")
            or _nested(entry, "empresario", "razonSocial")
            or "Sin especificar"
        )
        region = _nested(entry, "region", "nombre")
        comuna = _nested(entry, "comuna", "nombre")
        location = ", ".join(part for part in (comuna, region) if part) or "Chile"

        description = " ".join(_text(entry.get("descripcion")).split())

        posted_date = _iso_date(entry.get("fechaPublicacion"))

        return Job(
            title=title,
            company=company,
            location=location,
            remote=is_remote(entry),
            url=parse_offer_url(offer_id),
            description=description[:3000],
            source="bne",
            salary_range=_salary(entry.get("rangoSalarial")),
            posted_date=posted_date,
        )
