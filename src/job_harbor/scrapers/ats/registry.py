"""Company registry for direct ATS sources.

The registry is private configuration: the public repo ships only
``config/companies.example.yaml`` with fictional companies. The private runner
points ``JOB_HARBOR_COMPANIES_PATH`` at its own file.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import yaml

from .base import Company

KNOWN_ATS = ("greenhouse", "lever", "ashby", "workable", "teamtailor")

_REPO_ROOT = Path(__file__).resolve().parents[4]


class CompanyRegistryError(ValueError):
    """Raised when the registry exists but is invalid."""


def default_registry_path() -> Path:
    return _REPO_ROOT / "config" / "companies.yaml"


def resolve_registry_path(path: Optional[str] = None) -> Optional[Path]:
    """Resolve the registry path without reading it.

    Explicit argument wins over ``JOB_HARBOR_COMPANIES_PATH``; otherwise the
    engine looks for ``config/companies.yaml`` next to ``config.yaml``.
    """
    if path:
        return Path(path).expanduser()
    env_path = os.environ.get("JOB_HARBOR_COMPANIES_PATH", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    candidate = default_registry_path()
    return candidate if candidate.exists() else None


def load_companies(path: Optional[str] = None) -> list[Company]:
    """Load and validate the company registry.

    A missing default file means "no ATS sources". A missing explicit path is an
    error: the runner asked for a registry and must not silently run without it.
    """
    explicit = bool(path) or bool(
        os.environ.get("JOB_HARBOR_COMPANIES_PATH", "").strip()
    )
    resolved = resolve_registry_path(path)
    if resolved is None:
        return []
    if not resolved.exists():
        if explicit:
            raise CompanyRegistryError(
                f"No existe el registro de empresas: {resolved}"
            )
        return []

    try:
        with open(resolved, encoding="utf-8-sig") as handle:
            data = yaml.safe_load(handle) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise CompanyRegistryError(
            f"No se pudo leer el registro {resolved}: {exc}"
        ) from exc

    if not isinstance(data, dict) or "companies" not in data:
        raise CompanyRegistryError(
            f"El registro {resolved} debe ser un mapa con la clave 'companies'"
        )

    entries = data.get("companies") or []
    if not isinstance(entries, list):
        raise CompanyRegistryError(
            f"'companies' debe ser una lista en {resolved}"
        )

    companies: list[Company] = []
    seen: set[tuple[str, str]] = set()
    for index, entry in enumerate(entries, start=1):
        company = _parse_company(entry, index, resolved)
        key = (company.ats, company.slug)
        if key in seen:
            raise CompanyRegistryError(
                f"Empresa duplicada en {resolved}: {company.ats}/{company.slug}"
            )
        seen.add(key)
        companies.append(company)

    companies.sort(key=lambda item: (item.priority, item.name.casefold()))
    return companies


def _parse_company(entry: object, index: int, path: Path) -> Company:
    if not isinstance(entry, dict):
        raise CompanyRegistryError(
            f"La empresa #{index} de {path} debe ser un mapa"
        )

    name = _required_text(entry, "name", index, path)
    ats = _required_text(entry, "ats", index, path).lower()
    slug = _required_text(entry, "slug", index, path)

    if ats not in KNOWN_ATS:
        raise CompanyRegistryError(
            f"ATS desconocido '{ats}' en la empresa #{index} de {path}; "
            f"válidos: {', '.join(KNOWN_ATS)}"
        )

    priority = entry.get("priority", 100)
    try:
        priority = int(priority)
    except (TypeError, ValueError) as exc:
        raise CompanyRegistryError(
            f"priority inválida en la empresa #{index} de {path}: {priority!r}"
        ) from exc

    return Company(
        name=name,
        ats=ats,
        slug=slug,
        priority=priority,
        careers_url=str(entry.get("careers_url") or "").strip(),
        watchlist=bool(entry.get("watchlist", False)),
        enabled=bool(entry.get("enabled", True)),
    )


def _required_text(
    entry: dict, key: str, index: int, path: Path
) -> str:
    value = str(entry.get(key) or "").strip()
    if not value:
        raise CompanyRegistryError(
            f"Falta '{key}' en la empresa #{index} de {path}"
        )
    return value
