"""Runtime configuration for search sources, queries and preferences.

Values that used to be hardcoded in the scrapers and the CLI live here as
defaults, so an existing checkout keeps its behavior. A repository can override
any subset from ``config.yaml`` (or the file in ``JOB_HARBOR_CONFIG_PATH``).

The merge is deliberately shallow for lists: a declared list replaces the
default list instead of appending to it. Dictionaries merge recursively so a
config that only tunes Jooble keeps the LinkedIn defaults.
"""

from __future__ import annotations

import os
from copy import deepcopy
from pathlib import Path
from typing import Any, Optional

import yaml

from .profile.loader import DEFAULT_LOCATIONS
from .scrapers.jooble import NON_TECH_TITLE_WORDS, SEARCH_QUERIES
from .scrapers.linkedin import QUERIES, TECH_KEYWORDS

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config.yaml"
CONFIG_PATH_ENV = "JOB_HARBOR_CONFIG_PATH"

# Order matters: the engine queries sources in this sequence.
SOURCE_ORDER = [
    "remoteok",
    "himalayas",
    "remotive",
    "getonboard",
    "vacantesdigitales",
    "jooble",
    "linkedin",
    "chiletrabajos",
    "bne",
    "computrabajo",
    "empleos_publicos",
    "ats",
]

# General-purpose Chilean boards, BNE and Empleos Públicos are opt-in: enabling
# any of them by default would change the behavior of existing checkouts, and
# they need explicit queries.
OPT_IN_SOURCES = ("chiletrabajos", "bne", "computrabajo", "empleos_publicos")

DEFAULT_ENABLED = [name for name in SOURCE_ORDER if name not in OPT_IN_SOURCES]

DEFAULT_CONFIG: dict[str, Any] = {
    "preferences": {
        "locations": list(DEFAULT_LOCATIONS),
        "min_match_score": 30,
    },
    "sources": {
        "enabled": list(DEFAULT_ENABLED),
        "limit": 20,
        "linkedin": {
            "queries": [list(pair) for pair in QUERIES],
            "title_keywords": list(TECH_KEYWORDS),
        },
        "jooble": {
            "queries": list(SEARCH_QUERIES),
            "exclude_title_words": list(NON_TECH_TITLE_WORDS),
        },
        "chiletrabajos": {
            "queries": [],
            "region": None,
        },
        "bne": {
            "queries": [],
            "region": None,
        },
        "computrabajo": {
            "queries": [],
        },
        "empleos_publicos": {
            "queries": [],
            "region": None,
        },
    },
}


def config_path() -> Path:
    """Return the active config path, honoring the environment override."""
    override = os.environ.get(CONFIG_PATH_ENV, "").strip()
    return Path(override).expanduser() if override else DEFAULT_CONFIG_PATH


def _merge(base: dict, override: dict) -> dict:
    merged = deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = deepcopy(value)
    return merged


def _validate_sources(config: dict) -> None:
    sources = config.get("sources") or {}
    enabled = sources.get("enabled", DEFAULT_ENABLED)
    if not isinstance(enabled, list):
        raise ValueError("sources.enabled debe ser una lista de fuentes")
    unknown = [name for name in enabled if name not in SOURCE_ORDER]
    if unknown:
        raise ValueError(
            "Fuentes desconocidas en config: " + ", ".join(str(name) for name in unknown)
        )
    for name in ("linkedin", "jooble", *OPT_IN_SOURCES):
        options = sources.get(name) or {}
        if not isinstance(options, dict):
            raise ValueError(f"sources.{name} debe ser un mapa")
        queries = options.get("queries")
        if queries is not None and not isinstance(queries, list):
            raise ValueError(f"sources.{name}.queries debe ser una lista")
    for name in OPT_IN_SOURCES:
        if name not in enabled:
            continue
        queries = (sources.get(name) or {}).get("queries") or []
        if not queries:
            raise ValueError(
                f"sources.{name} requiere al menos una query cuando está habilitada"
            )
    for name in ("chiletrabajos", "bne"):
        region = (sources.get(name) or {}).get("region")
        if region is not None and not isinstance(region, int):
            raise ValueError(f"sources.{name}.region debe ser un entero")
    title_keywords = (sources.get("chiletrabajos") or {}).get("title_keywords")
    if title_keywords is not None and not isinstance(title_keywords, list):
        raise ValueError("sources.chiletrabajos.title_keywords debe ser una lista")
    region = (sources.get("empleos_publicos") or {}).get("region")
    if region is not None and not isinstance(region, str):
        raise ValueError("sources.empleos_publicos.region debe ser un texto")


def ensure_config() -> Path:
    """Return the config path, creating the default file when it is safe.

    A missing default ``config.yaml`` is created. A missing explicit
    ``JOB_HARBOR_CONFIG_PATH`` fails loudly so a misconfigured runner never
    falls back to another profile's queries.
    """
    path = config_path()
    if path.exists():
        return path
    if os.environ.get(CONFIG_PATH_ENV, "").strip():
        raise FileNotFoundError(f"No se encontró el config declarado: {path}")
    return save_default_config(path)


def load_config(path: Optional[Path] = None) -> dict:
    """Load ``config.yaml`` merged over the defaults.

    A missing default file is not an error: the caller may create it. An
    explicit ``JOB_HARBOR_CONFIG_PATH`` that does not exist fails loudly so a
    misconfigured runner never falls back to another profile's queries.
    """
    target = path or config_path()
    explicit_env = bool(os.environ.get(CONFIG_PATH_ENV, "").strip())
    config = deepcopy(DEFAULT_CONFIG)

    if target.exists():
        with open(target, encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        if not isinstance(data, dict):
            raise ValueError(f"{target} debe contener un mapa YAML")
        config = _merge(config, data)
    elif explicit_env and path is None:
        raise FileNotFoundError(f"No se encontró el config declarado: {target}")

    _validate_sources(config)
    return config


def save_default_config(path: Optional[Path] = None) -> Path:
    """Write the full default config, including sources, and return its path."""
    target = path or config_path()
    with open(target, "w", encoding="utf-8") as handle:
        yaml.dump(deepcopy(DEFAULT_CONFIG), handle, allow_unicode=True, sort_keys=False)
    return target
