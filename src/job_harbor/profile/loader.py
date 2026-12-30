"""Load the professional profile from guia-laboral AsciiDoc files.

The profile is described by skills, experience, education, location and
evidence. It does not depend on target roles or role-specific resume variants.
"""

import hashlib
import os
import re
from typing import Optional

import yaml

from ..model import Profile

REQUIRE_PROFILE_ENV = "JOB_HARBOR_REQUIRE_PROFILE"
EXPERIENCE_YEARS_ENV = "JOB_HARBOR_EXPERIENCE_YEARS"
PROFILE_PATH_ENV = "JOB_HARBOR_PROFILE_PATH"
DEFAULT_EXPERIENCE_YEARS = 1.5

DEFAULT_LOCATIONS = [
    "Viña del Mar",
    "Valparaíso",
    "Reñaca",
    "Santiago",
    "Remoto Chile",
    "Remoto Mundial",
]


CORE_SKILLS = {
    "Python", "Ruby on Rails", "Ruby", "JavaScript", "TypeScript", "Java",
    "SQL", "React", "Next.js", "Node.js", "Angular", "Vue.js",
    "PostgreSQL", "MySQL", "MongoDB", "SQLite", "NoSQL",
    "AWS", "AWS EC2", "Azure", "GCP", "Docker", "Kubernetes", "CI/CD",
    "Git", "GitHub", "GitHub Actions", "GitLab", "Bitbucket",
    "Selenium", "Cucumber", "Playwright", "Jenkins", "Maven",
    "Postman", "SoapUI", "BrowserStack", "REST APIs", "GraphQL",
    "Machine Learning", "ETL", "Pandas",
    "Linux", "Bash", "Shell", "HTML", "CSS",
    "Rails", "Flask", "Django", "FastAPI",
    "Redis", "Kafka", "RabbitMQ", "Nginx",
    "Terraform", "Ansible", "Puppet", "Chef",
    "Prometheus", "Grafana", "Datadog",
    "Jira", "Bootstrap", "Data Science",
    "Chatbot", "API", "REST", "Excel", "Automation",
    "Testing", "Unit Test", "API Testing",
    "OpenLayers", "Chart.js", "Leaflet.js", "Vite", "PWA",
    "Service Workers", "IndexedDB", "NASA FIRMS", "Open-Meteo",
    "MCP", "Model Context Protocol", "Vercel AI", "Zavu API", "Faces.app AI",
    "RAG", "Retrieval Augmented Generation", "LLM", "Embeddings", "Qdrant",
    "NL2SQL", "Prompt Engineering",
    "Gemini API", "Ollama", "GHG Protocol", "Emission Factors",
    "Debian", "Ubuntu", "Sidekiq", "Kilo Code", "OpenCode CLI", "Gemini CLI",
    "AntiGravity", "ClickUp", "Redes Neuronales",
    "pandas", "scipy", "spm1d", "plotly", "matplotlib",
    "Tkinter", "PyInstaller", "LaTeX", "PL/pgSQL",
    "Google Cloud Translate", "Mobility", "i18n",
    "FOCUS FinOps", "SPSS", "PySpark", "Airflow",
    "MVP", "DDD", "POO", "SOLID",
    "SCRUM", "Kanban", "Agile", "GitOps",
    "CDN", "ORM", "API REST", "OAuth", "JWT",
    "npm", "yarn", "webpack", "Babel", "ESLint",
    "Figma", "Adobe XD", "Photoshop", "Illustrator",
    "Notion", "Confluence", "Slack", "Discord",
    "Stripe", "PayPal", "Mercado Pago",
    "iOS", "Android", "React Native", "Flutter",
    "WebSockets", "SSE", "gRPC",
    "Deep Learning", "NLP", "Computer Vision", "TensorFlow", "PyTorch",
    "Scikit-learn", "XGBoost", "LightGBM",
    "Tableau", "Power BI", "Looker",
    "SAP", "Salesforce", "HubSpot",
    "Google Analytics", "Google Tag Manager", "SEO", "SEM",
    "C", "C++", "C#", ".NET", "Go", "Rust", "PHP", "Scala", "Kotlin", "Swift",
    "R", "MATLAB", "Julia",
    "Hadoop", "Spark", "Kafka", "Flink",
    "Snowflake", "BigQuery", "Redshift",
    "CloudFormation", "CDK", "Pulumi",
    "Vagrant", "VirtualBox", "VMware",
    "RSpec", "Minitest", "E2E",
}

CORE_SKILLS_LOWER = {skill.lower(): skill for skill in CORE_SKILLS}
CORE_SKILLS_ORDERED = sorted(
    CORE_SKILLS_LOWER.items(),
    key=lambda item: (-len(item[0]), item[0]),
)

# Generic table labels and section words that must not become skills.
NON_SKILL_TERMS = {
    "Alcance",
    "Autoría",
    "Capa",
    "Características",
    "Categoría",
    "Componente",
    "Deploy",
    "Desarrollo",
    "Endpoint",
    "Enlace",
    "Estado",
    "Evento",
    "Fase",
    "Herramienta",
    "Mitigación",
    "Modelo",
    "Módulos",
    "Nota",
    "Package",
    "Presentación",
    "Repositorio",
    "Repositorios",
    "Riesgo",
    "Servicio",
    "Stack",
    "Tecnología",
    "Tipo",
    "Uso",
    "Video Demo",
    "XP",
    "RPG",
    "SDK",
}
NON_SKILL_TERMS_LOWER = {term.lower() for term in NON_SKILL_TERMS}

TECH_KEYWORDS = {
    "js", "ts", "py", "rb", "go", "rs", "vue",
    "api", "sdk", "cli", "ui", "ux", "db", "sql",
    "npm", "yarn", "pip", "gem", "cargo",
}


def _find_repo_path() -> Optional[str]:
    env_path = os.environ.get(PROFILE_PATH_ENV) or os.environ.get("GUIA_LABORAL_PATH")
    if env_path:
        return os.path.abspath(env_path) if os.path.isdir(env_path) else None

    candidates = [
        "guia-laboral",
        os.path.join("..", "guia-laboral"),
        os.path.join("..", "..", "guia-laboral"),
    ]
    for candidate in candidates:
        if os.path.isdir(candidate):
            return os.path.abspath(candidate)
    return None


def _parse_adoc_field(text: str, key: str) -> str:
    pattern = rf"- \*{re.escape(key)}\*: (.+)"
    match = re.search(pattern, text, re.IGNORECASE)
    return match.group(1).strip() if match else ""


def _strip_version(name: str) -> str:
    """Remove a trailing version and AsciiDoc line continuations.

    Keeps product names such as ``AWS EC2``, ``C++`` and ``C#`` intact.
    """
    name = name.strip()
    name = re.sub(r"\s+v?\d+(?:\.\d+)*$", "", name)
    name = re.sub(r"\s+\+\s*$", "", name)
    return name.strip(" .;,")


def _looks_like_tech(term: str) -> bool:
    if not term or len(term) <= 1 or len(term) > 40:
        return False
    if re.search(r"[\s—–:]", term):
        return False
    if term.count("/") > 1:
        return False
    if re.match(r"^[A-Z][a-z]", term):
        return True
    if re.match(r"^[A-Z]{2,}", term):
        return True
    if "." in term and not term.endswith("."):
        return True
    if term.lower() in TECH_KEYWORDS:
        return True
    return False


def _canonical_skill(term: str) -> Optional[str]:
    term_lower = term.lower()
    if term_lower in NON_SKILL_TERMS_LOWER:
        return None
    if term_lower in CORE_SKILLS_LOWER:
        return CORE_SKILLS_LOWER[term_lower]

    for core_lower, core_original in CORE_SKILLS_ORDERED:
        pattern = rf"(?<![a-z0-9]){re.escape(core_lower)}(?![a-z0-9])"
        if re.search(pattern, term_lower):
            return core_original

    if _looks_like_tech(term):
        return term
    return None


def _split_skill_values(value: str) -> list[str]:
    value = value.strip()
    parts = re.split(r"[,;·|•()\[\]—–]", value)
    return [part.strip(" .;,") for part in parts if part.strip(" .;,")]


PROJECT_IGNORED_SECTIONS = {
    "Índice",
    "Indice",
    "Resumen",
    "Resumen Visual",
}


def _split_stack_values(value: str) -> list[str]:
    # Project tables mix commas, colons and ampersands in one cell.
    normalized = value.replace(":", ",").replace("&", ",")
    return _split_skill_values(normalized)


def _split_project_blocks(text: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    current: Optional[str] = None
    lines: list[str] = []

    for line in text.splitlines():
        match = re.match(r"^##\s+(.+?)\s*$", line)
        if match:
            if current:
                blocks[current] = "\n".join(lines)
            current = match.group(1).strip()
            lines = []
        elif current is not None:
            lines.append(line)

    if current:
        blocks[current] = "\n".join(lines)
    return blocks


def _parse_project_table(block: str) -> list[str]:
    skills = set()
    in_table = False
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            in_table = False
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if not in_table:
            in_table = True
            continue  # table header
        if all(set(cell) <= set("-: ") for cell in cells):
            continue

        value = cells[1]
        if value.lower().startswith(("http://", "https://", "www.")):
            continue
        value = re.sub(r"\*\*|`|\[|\]\([^)]*\)", "", value)
        for part in _split_stack_values(value):
            canonical = _canonical_skill(_strip_version(part))
            if canonical:
                skills.add(canonical)
    return sorted(skills)


def _extract_project_stacks(
    text: str,
) -> tuple[dict[str, list[str]], list[str]]:
    if not text:
        return {}, []

    stacks: dict[str, list[str]] = {}
    evidence: list[str] = []
    for project, block in _split_project_blocks(text).items():
        if project in PROJECT_IGNORED_SECTIONS:
            continue
        skills = _parse_project_table(block)
        if not skills:
            continue
        stacks[project] = skills
        evidence.append(f"{project}: {', '.join(skills[:6])}")
    return stacks, evidence


def _extract_named_section(text: str, section_name: str) -> str:
    pattern = rf"^(?:==|##)\s*{re.escape(section_name)}\s*$"
    match = re.search(pattern, text, re.MULTILINE | re.IGNORECASE)
    if not match:
        return ""

    start = match.end()
    next_section = re.search(r"^(?:==|##)\s+.+$", text[start:], re.MULTILINE)
    end = start + next_section.start() if next_section else len(text)
    return text[start:end]


def _extract_skills(
    cv_text: str,
    resume_text: str,
    project_stacks: Optional[dict[str, list[str]]] = None,
) -> list[str]:
    skills = set()
    patterns = [
        r"_Especialidades_: (.+)",
        r"_Stack(?: especializado)?_: (.+)",
        r"_AI Coding Workflows_: (.+)",
        r"Stack: (.+)",
        r"\*Stack\*: (.+)",
        r"\*Herramientas\*: (.+)",
    ]

    for pattern in patterns:
        for match in re.finditer(pattern, cv_text, re.IGNORECASE):
            for part in _split_skill_values(match.group(1)):
                canonical = _canonical_skill(_strip_version(part))
                if canonical:
                    skills.add(canonical)

    for section_name in ("Habilidades", "Skills"):
        block = _extract_named_section(resume_text, section_name)
        for line in block.splitlines():
            match = re.match(r"^\*([^*]+):\*\s*(.+)$", line.strip())
            if not match:
                continue
            for part in _split_skill_values(match.group(2)):
                canonical = _canonical_skill(_strip_version(part))
                if canonical:
                    skills.add(canonical)

    for project_skills in (project_stacks or {}).values():
        skills.update(project_skills)

    if not skills:
        return ["Python", "Ruby on Rails", "JavaScript", "SQL", "Selenium"]

    return sorted(skills)


def _extract_name(text: str) -> str:
    match = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    if not match:
        match = re.search(r"^=\s+(.+)$", text, re.MULTILINE)
    return match.group(1).strip() if match else ""


def _extract_title(text: str) -> str:
    match = re.search(r"^\*_(.+?)_\*\s*$", text, re.MULTILINE)
    if match:
        return match.group(1).strip()
    return "Ingeniero Civil Informático"


def _extract_projects(text: str) -> list[str]:
    block = _extract_named_section(text, "Proyectos")
    if not block:
        block = _extract_named_section(text, "Projects")
    if not block:
        return []
    return [match.strip() for match in re.findall(r"^###\s+(.+)$", block, re.MULTILINE)]


def _extract_education(text: str) -> str:
    match = re.search(
        r"\*\*Ingeniero Civil Informático\*\*.*?\((\d{4})\s*-\s*(\d{4})\)",
        text,
    )
    if match:
        return match.group(0).strip()
    return "Ingeniero Civil Informático — PUCV"


def _get_experience_years() -> float:
    raw = os.environ.get(EXPERIENCE_YEARS_ENV, "").strip()
    if raw:
        try:
            value = float(raw)
            if value >= 0:
                return value
        except ValueError:
            pass
    return DEFAULT_EXPERIENCE_YEARS


def _calc_seniority_level(experience_years: float) -> str:
    if experience_years <= 0:
        return "unknown"
    if experience_years < 2:
        return "junior"
    if experience_years < 5:
        return "mid"
    if experience_years < 8:
        return "senior"
    return "lead"


def _required_mode(required: Optional[bool]) -> bool:
    if required is not None:
        return required
    value = os.environ.get(REQUIRE_PROFILE_ENV, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8-sig") as handle:
        return handle.read()


def _locations(text: str) -> list[str]:
    city = _parse_adoc_field(text, "City")
    city_name = city.split(",")[0].strip() if city else ""
    locations = []
    if city_name:
        locations.append(city_name)
    for location in DEFAULT_LOCATIONS:
        if location.lower() not in {item.lower() for item in locations}:
            locations.append(location)
    return locations


def _string_list(value: object, field: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(f"El campo '{field}' del perfil debe ser una lista")
    items: list[str] = []
    for item in value:
        if isinstance(item, (dict, list)) or item is None:
            raise ValueError(f"El campo '{field}' contiene un valor inválido")
        text = str(item).strip()
        if text:
            items.append(text)
    return items


def _yaml_experience_years(raw: object) -> float:
    if raw is None or isinstance(raw, bool):
        return _get_experience_years()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return _get_experience_years()
    return value if value >= 0 else _get_experience_years()


def _yaml_score(raw: object, field: str, default: float) -> float:
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ValueError(f"El campo '{field}' del perfil debe ser un número")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"El campo '{field}' del perfil debe ser un número") from exc
    if not 0 <= value <= 100:
        raise ValueError(f"El campo '{field}' debe estar entre 0 y 100")
    return value


def _render_profile_text(
    name: str,
    title: str,
    education: str,
    experience_years: float,
    skills: list[str],
    languages: list[str],
    evidence: list[str],
    summary: str,
) -> str:
    """Build the plain-text context used by the LLM matcher."""
    lines = [name]
    if title:
        lines.append(title)
    if summary:
        lines.append(summary)
    if education:
        lines.append(f"Educación: {education}")
    if languages:
        lines.append(f"Idiomas: {', '.join(languages)}")
    lines.append(f"Experiencia: {experience_years} años")
    lines.append(f"Habilidades: {', '.join(skills)}")
    if evidence:
        lines.append("Evidencia: " + "; ".join(evidence))
    return "\n".join(line for line in lines if line.strip())


def _load_yaml_profile(path: str) -> Profile:
    """Load a declarative profile from ``profile.yaml``.

    The file is the source of truth for the matcher: name, title, skills,
    detection vocabulary, experience and locations. Contact data is not read.
    """
    with open(path, "rb") as handle:
        raw_bytes = handle.read()
    data = yaml.safe_load(raw_bytes.decode("utf-8-sig")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} debe contener un mapa YAML")

    name = str(data.get("name") or "").strip()
    skills = _string_list(data.get("skills"), "skills")
    if not name or not skills:
        raise ValueError(f"El perfil {path} requiere 'name' y al menos una 'skill'")

    title = str(data.get("title") or "").strip()
    education = str(data.get("education") or "").strip()
    summary = str(data.get("summary") or "").strip()
    languages = _string_list(data.get("languages"), "languages")
    evidence = _string_list(data.get("evidence"), "evidence")
    projects = _string_list(data.get("projects"), "projects")
    vocabulary = _string_list(data.get("skill_vocabulary"), "skill_vocabulary")
    locations = _string_list(data.get("locations"), "locations")
    experience_years = _yaml_experience_years(data.get("experience_years"))
    empty_skill_score = _yaml_score(
        data.get("empty_skill_score"), "empty_skill_score", 50.0
    )
    require_skill_match = data.get("require_skill_match", False)
    if not isinstance(require_skill_match, bool):
        raise ValueError(
            f"El campo 'require_skill_match' de {path} debe ser booleano"
        )
    mention_policy = data.get("mention_policy")
    if mention_policy is None:
        mention_policy = {}
    if not isinstance(mention_policy, dict):
        raise ValueError(f"El campo 'mention_policy' de {path} debe ser un mapa")
    for key in ("required_any", "deferred_any"):
        if key in mention_policy:
            mention_policy[key] = _string_list(
                mention_policy[key], f"mention_policy.{key}"
            )
    default_mention = mention_policy.get("default")
    if default_mention is not None and str(default_mention).lower() not in {
        "include",
        "defer",
    }:
        raise ValueError(
            "mention_policy.default debe ser 'include' o 'defer'"
        )
    location_policy = data.get("location_policy")
    if location_policy is None:
        location_policy = {}
    if not isinstance(location_policy, dict):
        raise ValueError(f"El campo 'location_policy' de {path} debe ser un mapa")

    return Profile(
        name=name,
        title=title,
        skills=list(skills),
        cv_skills=list(skills),
        experience_years=experience_years,
        seniority_level=_calc_seniority_level(experience_years),
        education=education,
        projects=projects[:6],
        locations=locations or list(DEFAULT_LOCATIONS),
        languages=languages,
        raw_text=_render_profile_text(
            name,
            title,
            education,
            experience_years,
            skills,
            languages,
            evidence,
            summary,
        ),
        evidence=evidence,
        skill_vocabulary=vocabulary or list(skills),
        empty_skill_score=empty_skill_score,
        require_skill_match=require_skill_match,
        mention_policy=mention_policy,
        location_policy=location_policy,
        profile_hash=hashlib.sha256(raw_bytes).hexdigest(),
    )


def _default_profile() -> Profile:
    experience_years = _get_experience_years()
    skills = ["Python", "Ruby on Rails", "JavaScript", "SQL", "Selenium"]
    return Profile(
        name="Candidato",
        title="Ingeniero Civil Informático",
        skills=list(skills),
        cv_skills=list(skills),
        experience_years=experience_years,
        seniority_level=_calc_seniority_level(experience_years),
        education="Ingeniero Civil Informático",
        projects=[],
        locations=list(DEFAULT_LOCATIONS),
        languages=["Spanish", "English C2"],
    )


def load_profile(
    cv_rel_path: Optional[str] = None,
    required: Optional[bool] = None,
) -> Profile:
    """Load the profile from ``guia-laboral``.

    ``required=True`` (or ``JOB_HARBOR_REQUIRE_PROFILE=1``) turns a missing
    repository or missing source file into ``FileNotFoundError`` instead of a
    silent hardcoded fallback. The private runner enables this mode.
    """
    must_exist = _required_mode(required)
    env_profile = os.environ.get(PROFILE_PATH_ENV, "").strip()
    repo_path = _find_repo_path()

    if env_profile:
        if os.path.isfile(env_profile):
            return _load_yaml_profile(os.path.abspath(env_profile))
        if not os.path.isdir(env_profile) and must_exist:
            raise FileNotFoundError(
                f"No se encontró el perfil declarado en {PROFILE_PATH_ENV}: {env_profile}"
            )

    if repo_path:
        yaml_profile = os.path.join(repo_path, "profile.yaml")
        if os.path.isfile(yaml_profile):
            return _load_yaml_profile(yaml_profile)

    if not repo_path:
        if must_exist:
            raise FileNotFoundError(
                "No se encontró guia-laboral ni profile.yaml. "
                f"Define GUIA_LABORAL_PATH o {PROFILE_PATH_ENV}."
            )
        return _default_profile()

    cv_path = cv_rel_path or os.path.join(repo_path, "cv", "cv-es.adoc")
    resume_path = os.path.join(repo_path, "resume", "resume-es.adoc")

    missing = [path for path in (cv_path, resume_path) if not os.path.isfile(path)]
    if missing and must_exist:
        raise FileNotFoundError(
            "Faltan archivos del perfil: " + ", ".join(missing)
        )

    cv_text = _read(cv_path) if os.path.isfile(cv_path) else ""
    resume_text = _read(resume_path) if os.path.isfile(resume_path) else ""
    stacks_path = os.path.join(repo_path, "docs", "project-stacks.md")
    stacks_text = _read(stacks_path) if os.path.isfile(stacks_path) else ""

    if not cv_text and not resume_text:
        if must_exist:
            raise FileNotFoundError(
                "El perfil no contiene cv-es.adoc ni resume-es.adoc legibles."
            )
        return _default_profile()

    project_stacks, evidence = _extract_project_stacks(stacks_text)
    text = cv_text + "\n" + resume_text
    experience_years = _get_experience_years()
    # Keep cv/resume skills separate: project-only skills are evidence, not a
    # direct CV claim, and the matcher weights them differently.
    cv_skills = _extract_skills(cv_text, resume_text)
    profile_hash = hashlib.sha256(
        (cv_text + "\0" + resume_text + "\0" + stacks_text).encode("utf-8")
    ).hexdigest()

    return Profile(
        name=_extract_name(text) or "Candidato",
        title=_extract_title(text),
        skills=_extract_skills(cv_text, resume_text, project_stacks),
        cv_skills=cv_skills,
        experience_years=experience_years,
        seniority_level=_calc_seniority_level(experience_years),
        education=_extract_education(text),
        projects=_extract_projects(text)[:6],
        locations=_locations(text),
        languages=["Spanish", "English C2"],
        raw_text=resume_text,
        project_stacks=project_stacks,
        evidence=evidence,
        profile_hash=profile_hash,
    )
