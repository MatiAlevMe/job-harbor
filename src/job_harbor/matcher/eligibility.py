"""Location, modality and eligibility rules."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from ..model import Job, Profile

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
    min_score_gate: Optional[int] = None


def _fold(text: str) -> str:
    """Lowercase and strip accents for location comparisons."""
    normalized = unicodedata.normalize("NFKD", text or "")
    return normalized.encode("ascii", "ignore").decode().lower()


def _policy_eligibility(
    policy: dict,
    work_mode: str,
    scope: str,
    location_lower: str,
    in_chile: bool,
    in_santiago: bool,
    country: str,
) -> Eligibility:
    """Apply a per-profile location policy instead of the hardcoded rules."""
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
        score = policy.get("remote")
        if score is None or score is False:
            return Eligibility(
                eligible=False,
                reason="No elegible: remoto no habilitado para este perfil",
                work_mode=work_mode,
                remote_scope=scope,
                modality_score=0,
                country=country,
            )
        return Eligibility(
            True, "Remoto (perfil)", work_mode, scope, int(score), country
        )

    label = "Híbrido" if work_mode == "hybrid" else "Presencial"
    folded_location = _fold(location_lower)
    for area in policy.get("onsite_areas") or []:
        names = area.get("names") or []
        if any(_fold(str(name)) in folded_location for name in names):
            return Eligibility(
                eligible=True,
                reason=f"{label} {names[0]}",
                work_mode=work_mode,
                remote_scope=scope,
                modality_score=int(area.get("score", 50)),
                country=country,
            )

    if in_santiago:
        santiago = policy.get("santiago") or {}
        min_score = santiago.get("min_score")
        if min_score is not None:
            return Eligibility(
                eligible=True,
                reason=f"{label} Santiago (score ≥ {min_score})",
                work_mode=work_mode,
                remote_scope=scope,
                modality_score=int(santiago.get("score", 40)),
                country=country,
                min_score_gate=int(min_score),
            )

    other_chile = policy.get("other_chile")
    if in_chile and other_chile not in (None, False):
        return Eligibility(
            eligible=True,
            reason=f"{label} otra ciudad de Chile",
            work_mode=work_mode,
            remote_scope=scope,
            modality_score=int(other_chile),
            country=country,
        )

    if country and not in_chile:
        return Eligibility(
            eligible=False,
            reason=f"No elegible: {label.lower()} fuera de Chile ({country})",
            work_mode=work_mode,
            remote_scope=scope,
            modality_score=0,
            country=country,
        )
    return Eligibility(
        eligible=False,
        reason="No elegible: fuera de las ubicaciones del perfil",
        work_mode=work_mode,
        remote_scope=scope,
        modality_score=0,
        country=country,
    )


def assess_eligibility(job: Job, profile: Optional[Profile] = None) -> Eligibility:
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

    policy = (profile.location_policy if profile else None) or {}
    if policy:
        return _policy_eligibility(
            policy,
            work_mode,
            scope,
            location_lower,
            in_chile,
            in_santiago,
            country,
        )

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
