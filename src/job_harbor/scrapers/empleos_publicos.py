"""Empleos Públicos scraper — CSV oficial del Servicio Civil y ficha de ``/pub/``.

El listado HTML del portal dejó de existir: ``/pub/convocatorias/convocatorias.aspx``
responde 301 a ``/index.aspx`` y las tarjetas se cargan por JavaScript desde
``/apiConvocatorias.ashx``, que el ``robots.txt`` excluye (``Allow: /pub/``,
``Allow: /documentos/``, ``Disallow: /``).

La vía permitida son dos piezas públicas:

* el CSV de convocatorias actuales que el Servicio Civil publica en
  ``reporte.serviciocivil.cl`` (su robots solo bloquea ``/wp-admin/``), que trae
  el universo con región, cargo, fechas y renta;
* la ficha ``/pub/convocatorias/avisotrabajoficha.aspx?i=…``, que sigue
  sirviendo el detalle con requisitos y funciones.

El CSV no marca vigencia: se deriva entre la fecha de inicio y la de cierre. La
``URL Base`` del CSV apunta a ``convFicha.aspx``, hoy un cascarón sin contenido,
así que se reescribe a la ficha viva. La fuente es opt-in y nunca toca la API.
"""

import csv
import datetime
import io
import re
import unicodedata
from typing import Optional

from bs4 import BeautifulSoup

from .base import Scraper
from ..model import Job

BASE_URL = "https://www.empleospublicos.cl"
DATASET_URL = (
    "https://reporte.serviciocivil.cl/wp-content/uploads/datasets/"
    "eepp_convocatorias.csv"
)
FICHA_URL = f"{BASE_URL}/pub/convocatorias/avisotrabajoficha.aspx?i={{id}}"

DEFAULT_REGION = "Región de Valparaíso"

# A changed header is a broken source, not an empty result.
REQUIRED_COLUMNS = (
    "ID Convocatoria",
    "Cargo",
    "Región del Cargo",
    "Fecha Inicio Convocatoria",
    "Fecha Cierre Convocatoria",
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/csv,text/html;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-CL,es;q=0.9",
}

REMOTE_WORDS = ("remoto", "remota", "teletrabajo", "home office")
DETAIL_SECTIONS = ("requisito", "funcion", "principales funciones", "descripcion")


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def _fold(value) -> str:
    """Lowercase and strip accents so ``Técnico`` matches ``tecnico``."""
    decomposed = unicodedata.normalize("NFKD", _text(value))
    return decomposed.encode("ascii", "ignore").decode("ascii").lower()


def _iso_date(value) -> Optional[str]:
    text = _text(value)[:10]
    if not text:
        return None
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return None
    return text


def parse_convocatorias(text: str) -> tuple[list[str], list[dict]]:
    """Return the header and the rows of the dataset."""
    clean = _text(text).lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(clean))
    return list(reader.fieldnames or []), list(reader)


def has_convocatorias(fieldnames) -> bool:
    """Tell a changed dataset apart from a legitimately empty one."""
    return all(column in (fieldnames or []) for column in REQUIRED_COLUMNS)


def convocatoria_id(row: dict) -> str:
    """Read the id from the column or, failing that, from the ``URL Base``."""
    identifier = _text(row.get("ID Convocatoria"))
    if identifier:
        return identifier
    match = re.search(r"[?&]i=(\d+)", _text(row.get("URL Base")))
    return match.group(1) if match else ""


def ficha_url(row: dict) -> str:
    """Build the live ficha URL from a dataset row."""
    identifier = convocatoria_id(row)
    return FICHA_URL.format(id=identifier) if identifier else ""


def is_open(row: dict, today: Optional[datetime.date] = None) -> bool:
    """True when ``today`` falls inside the postulation window."""
    base = today or datetime.date.today()
    starts = _iso_date(row.get("Fecha Inicio Convocatoria"))
    closes = _iso_date(row.get("Fecha Cierre Convocatoria"))
    if not starts or not closes:
        return False
    return (
        datetime.date.fromisoformat(starts)
        <= base
        <= datetime.date.fromisoformat(closes)
    )


def matches_region(row: dict, region: str) -> bool:
    """Compare region names tolerating the ``Región de`` prefix."""
    expected = _fold(region)
    current = _fold(row.get("Región del Cargo"))
    if not expected or not current:
        return False
    return current == expected or expected in current or current in expected


def matches_cargo(row: dict, queries) -> bool:
    """Match any query against the cargo title, accent-insensitively."""
    cargo = _fold(row.get("Cargo"))
    if not cargo:
        return False
    return any(_fold(query) in cargo for query in queries if _text(query))


def format_salary(value) -> Optional[str]:
    """Turn ``740558`` into ``$740.558``; keep an already formatted string."""
    text = _text(value)
    if not text:
        return None
    digits = re.sub(r"\D", "", text)
    if not digits:
        return text
    return "$" + f"{int(digits):,}".replace(",", ".")


def is_remote(row: dict) -> bool:
    haystack = _fold(_text(row.get("Cargo")) + " " + _text(row.get("Tipo de Vacante")))
    return any(word in haystack for word in REMOTE_WORDS)


def parse_meta(html: str) -> dict[str, str]:
    """Read the ``<dt>/<dd>`` block of the ficha into a dict."""
    soup = BeautifulSoup(html or "", "html.parser")
    meta: dict[str, str] = {}
    for item in soup.select(".detail-template__meta-item"):
        label = item.find("dt")
        value = item.find("dd")
        if label is None or value is None:
            continue
        key = _text(label.get_text(" ", strip=True))
        if key:
            meta[key] = _text(value.get_text(" ", strip=True))
    return meta


def parse_sections(html: str) -> dict[str, str]:
    """Collect the body sections that matter for matching (requisitos, funciones)."""
    soup = BeautifulSoup(html or "", "html.parser")
    sections: dict[str, str] = {}
    for heading in soup.find_all(["h2", "h3"]):
        label = _fold(heading.get_text(" ", strip=True))
        if not label.startswith(DETAIL_SECTIONS):
            continue
        parts: list[str] = []
        node = heading.next_sibling
        while node is not None and getattr(node, "name", None) not in ("h2", "h3"):
            text = (
                node.get_text(" ", strip=True)
                if hasattr(node, "get_text")
                else _text(node)
            )
            if text:
                parts.append(text)
            node = node.next_sibling
        joined = " ".join(" ".join(parts).split())
        if joined:
            sections[label] = joined
    return sections


class EmpleosPublicosScraper(Scraper):
    def __init__(
        self,
        headless: bool = True,
        http=None,
        queries: Optional[list[str]] = None,
        region: Optional[str] = None,
        today: Optional[datetime.date] = None,
        dataset_url: Optional[str] = None,
    ):
        super().__init__(headless=headless, http=http)
        # The base class derives the name from the class, which would yield
        # ``empleospublicos``; the config and the stats use the snake_case name.
        self.name = "empleos_publicos"
        self.queries = [str(query) for query in (queries or []) if _text(query)]
        self.region = _text(region) or DEFAULT_REGION
        self.today = today
        self.dataset_url = dataset_url or DATASET_URL

    def scrape(self, query: Optional[str] = None, limit: int = 20) -> list[Job]:
        queries = [query] if query else self.queries
        if not queries:
            return []

        today = self.today or datetime.date.today()
        try:
            response = self.http.request("GET", self.dataset_url, headers=HEADERS)
        except Exception as exc:  # noqa: BLE001 - source errors are reported by the caller
            raise RuntimeError(
                f"Empleos Públicos no devolvió ofertas: {str(exc)[:160]}"
            ) from exc

        fieldnames, rows = parse_convocatorias(self._dataset_text(response))
        if not has_convocatorias(fieldnames):
            raise RuntimeError("Empleos Públicos: el CSV cambió de columnas")

        candidates = [
            row
            for row in rows
            if matches_region(row, self.region)
            and matches_cargo(row, queries)
            and is_open(row, today)
        ]
        candidates.sort(
            key=lambda row: (
                _text(row.get("Fecha Cierre Convocatoria")),
                _fold(row.get("Cargo")),
            )
        )

        jobs: list[Job] = []
        seen_urls: set[str] = set()
        for row in candidates:
            if len(jobs) >= limit:
                break
            job = self._parse_row(row)
            if job is None or job.url in seen_urls:
                continue
            seen_urls.add(job.url)
            self._apply_detail(job)
            jobs.append(job)

        return jobs[:limit]

    def _dataset_text(self, response) -> str:
        raw = getattr(response, "content", None)
        if raw:
            return raw.decode("utf-8-sig", errors="replace")
        return _text(getattr(response, "text", "")).lstrip("\ufeff")

    def _parse_row(self, row: dict) -> Optional[Job]:
        title = _text(row.get("Cargo"))
        url = ficha_url(row)
        if not title or not url:
            return None

        company = (
            _text(row.get("Entidad"))
            or _text(row.get("Servicio"))
            or "Sin especificar"
        )
        summary = " · ".join(
            part
            for part in (
                _text(row.get("Servicio")),
                _text(row.get("Área de Trabajo")),
                _text(row.get("Estamento")),
                format_salary(row.get("Renta Bruta")) or "",
            )
            if part
        )

        return Job(
            title=title,
            company=company,
            location=_text(row.get("Región del Cargo")) or "Chile",
            remote=is_remote(row),
            url=url,
            description=summary[:3000],
            source="empleos_publicos",
            salary_range=format_salary(row.get("Renta Bruta")),
            posted_date=_iso_date(row.get("Fecha Inicio Convocatoria")),
        )

    def _apply_detail(self, job: Job) -> None:
        """Enrich the offer with the ficha; a failed detail keeps the CSV data."""
        try:
            response = self.http.request("GET", job.url, headers=HEADERS)
        except Exception:  # noqa: BLE001 - the CSV row is already a usable offer
            return

        html = _text(getattr(response, "text", ""))
        if not html:
            return

        meta = parse_meta(html)
        city = meta.get("Ciudad", "")
        if city:
            job.location = f"{city}, {self.region}"
        if meta.get("Renta Bruta") and not job.salary_range:
            job.salary_range = meta["Renta Bruta"]

        sections = parse_sections(html)
        body = " ".join(
            sections[key]
            for key in ("requisitos generales", "principales funciones", "funciones")
            if key in sections
        )
        if not body:
            body = " ".join(
                f"{label}: {value}" for label, value in meta.items() if value
            )
        if body:
            job.description = body[:3000]
