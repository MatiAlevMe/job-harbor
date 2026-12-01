"""Location, modality and eligibility rules."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..model import Job

COUNTRY_NAMES = [
    "usa",
    "u.s.a.",
    "united states",
    "estados unidos",
    "canada",
    "mexico",
    "brazil",
    "brasil",
    "argentina",
    "peru",
    "colombia",
    "uruguay",
    "paraguay",
    "bolivia",
    "ecuador",
    "venezuela",
    "uk",
    "u.k.",
    "united kingdom",
    "great britain",
    "england",
    "scotland",
    "ireland",
    "germany",
    "deutschland",
    "france",
    "spain",
    "españa",
    "italy",
    "portugal",
    "netherlands",
    "belgium",
    "switzerland",
    "austria",
    "sweden",
    "norway",
    "denmark",
    "finland",
    "poland",
    "czech",
    "romania",
    "bulgaria",
    "greece",
    "turkey",
    "ukraine",
    "russia",
    "india",
    "singapore",
    "australia",
    "new zealand",
    "japan",
    "china",
    "south korea",
    "taiwan",
    "philippines",
    "indonesia",
    "malaysia",
    "vietnam",
    "thailand",
    "israel",
    "uae",
    "united arab emirates",
    "saudi arabia",
    "qatar",
    "south africa",
    "nigeria",
    "kenya",
    "egypt",
    "morocco",
    "europe",
    "emea",
    "apac",
    "northern america",
    "north america",
]

COUNTRY_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(name) for name in COUNTRY_NAMES) + r")\b",
    re.IGNORECASE,
)
LATAM_RE = re.compile(
    r"\b(?:latam|latin america|south america|central america|americas)\b",
    re.IGNORECASE,
)
CHILE_RE = re.compile(
    r"\b(?:chile|santiago|viña del mar|vina del mar|valparaíso|valparaiso|"
    r"reñaca|renaca|quilpué|quilpue|quillota|provincia de santiago|"
    r"región metropolitana|region metropolitana)\b",
    re.IGNORECASE,
)
VALPO_RE = re.compile(
    r"\b(?:viña del mar|vina del mar|valparaíso|valparaiso|reñaca|renaca|"
    r"quilpué|quilpue|quillota)\b",
    re.IGNORECASE,
)
SANTIAGO_RE = re.compile(r"\bsantiago\b", re.IGNORECASE)
WORLDWIDE_RE = re.compile(
    r"\b(?:worldwide|world wide|anywhere|global|remoto mundial|"
    r"remote worldwide|work from anywhere)\b",
    re.IGNORECASE,
)
REMOTE_RE = re.compile(
    r"\b(?:remote|remoto|remota|teletrabajo|home office|work from home|wfh)\b",
    re.IGNORECASE,
)
HYBRID_RE = re.compile(
    r"\b(?:hybrid|híbrido|hibrido|mixed)\b",
    re.IGNORECASE,
)


@dataclass
class Eligibility:
    eligible: bool
    reason: str
    work_mode: str
    remote_scope: str
    modality_score: int
    country: str = ""


def assess_eligibility(job: Job) -> Eligibility:
    location = (job.location or "").strip()
    location_lower = location.lower()
    title_lower = (job.title or "").lower()
    description_lower = (job.description or "").lower()
    text = f"{location_lower} {title_lower} {description_lower}"

    is_hybrid = bool(
        HYBRID_RE.search(location_lower)
        or HYBRID_RE.search(title_lower)
        or ("presencial" in location_lower and REMOTE_RE.search(location_lower))
    )
    is_remote = bool(job.remote or REMOTE_RE.search(location_lower))
    if is_hybrid:
        work_mode = "hybrid"
    elif is_remote:
        work_mode = "remote"
    elif location_lower:
        work_mode = "onsite"
    else:
        work_mode = "unknown"

    country_match = COUNTRY_RE.search(location_lower)
    country = country_match.group(0) if country_match else ""
    in_chile = bool(CHILE_RE.search(location_lower))
    in_valpo = bool(VALPO_RE.search(location_lower))
    in_santiago = bool(SANTIAGO_RE.search(location_lower))

    if WORLDWIDE_RE.search(location_lower):
        scope = "worldwide"
    elif LATAM_RE.search(location_lower):
        scope = "latam"
    elif in_chile:
        scope = "chile"
    elif country:
        scope = f"country:{country}"
    else:
        scope = "unknown"

    if work_mode == "remote":
        if scope.startswith("country:") and not in_chile:
            return Eligibility(
                eligible=False,
                reason=f"No elegible: remoto restringido a {country or 'otro país'}",
                work_mode=work_mode,
                remote_scope=scope,
                modality_score=0,
                country=country,
            )
        if scope == "worldwide":
            return Eligibility(True, "Remoto Mundial", work_mode, scope, 100, country)
        if scope == "latam":
            return Eligibility(True, "Remoto LATAM", work_mode, scope, 95, country)
        if scope == "chile":
            return Eligibility(True, "Remoto Chile", work_mode, scope, 90, country)
        return Eligibility(True, "Remoto por revisar", work_mode, scope, 80, country)

    if work_mode == "hybrid":
        if in_valpo:
            return Eligibility(True, "Híbrido Valparaíso", work_mode, scope, 85, country)
        if in_santiago:
            return Eligibility(True, "Híbrido Santiago", work_mode, scope, 65, country)
        if in_chile:
            return Eligibility(True, "Híbrido Chile", work_mode, scope, 55, country)
        if country:
            return Eligibility(
                eligible=False,
                reason=f"No elegible: híbrido fuera de Chile ({country})",
                work_mode=work_mode,
                remote_scope=scope,
                modality_score=0,
                country=country,
            )
        return Eligibility(True, "Híbrido por revisar", work_mode, scope, 50, country)

    if work_mode == "onsite":
        if in_valpo:
            return Eligibility(True, "Presencial Valparaíso", work_mode, scope, 60, country)
        if in_santiago:
            return Eligibility(True, "Presencial Santiago", work_mode, scope, 40, country)
        if in_chile:
            return Eligibility(True, "Presencial Chile", work_mode, scope, 25, country)
        if country:
            return Eligibility(
                eligible=False,
                reason=f"No elegible: presencial fuera de Chile ({country})",
                work_mode=work_mode,
                remote_scope=scope,
                modality_score=0,
                country=country,
            )
        return Eligibility(True, "Presencial por revisar", work_mode, scope, 30, country)

    return Eligibility(True, "Ubicación por revisar", work_mode, scope, 50, country)
