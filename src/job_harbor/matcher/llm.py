"""LLM-based matcher.

The matcher owns the rubric and the cache identity. Provider selection, retries,
rate limiting and circuit breakers live in :mod:`job_harbor.providers`.
"""

from __future__ import annotations

import hashlib
import json
from typing import Optional

from ..model import Job, Profile
from ..providers import LLMResult, build_chain

RUBRIC_VERSION = "roleless-v2"


def _profile_hash(profile: Profile) -> str:
    if profile.profile_hash:
        return profile.profile_hash
    payload = {
        "title": profile.title,
        "skills": sorted(profile.skills),
        "experience_years": profile.experience_years,
        "education": profile.education,
        "locations": profile.locations,
        "raw_text": profile.raw_text,
        "project_stacks": profile.project_stacks,
        "evidence": profile.evidence,
    }
    encoded = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _description_hash(job: Job) -> str:
    payload = "\n".join(
        [
            job.title or "",
            job.company or "",
            job.location or "",
            job.description or "",
            "\n".join(job.requirements or []),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class LLMMatcher:
    def __init__(
        self,
        profile: Profile,
        backend: str = "auto",
        *,
        chain=None,
        session_id: Optional[str] = None,
    ):
        self.profile = profile
        self.backend = backend
        self.chain = chain or build_chain(backend, session_id=session_id)
        self.profile_hash = _profile_hash(profile)

    def _build_prompt(self, job: Job) -> str:
        raw = (self.profile.raw_text or "")[:3000]
        exp_years = self.profile.experience_years
        exp_text = f"{exp_years:g}" if exp_years > 0 else "no declarada"
        evidence_text = (
            "\n".join(f"- {item}" for item in self.profile.evidence[:8])
            or "Sin evidencia adicional."
        )

        if exp_years > 0:
            experience_rules = f"""1. Calcula el ratio = años requeridos / {exp_text} años del candidato.
2. Aplica SOLO la regla más severa que corresponda; no sumes el gap y el tope:
   - ratio >= 3: PUNTUACIÓN MÁXIMA = 45.
   - 2 <= ratio < 3: PUNTUACIÓN MÁXIMA = 55.
   - 1 < ratio < 2: resta 5 puntos.
   - ratio <= 1: sin penalización por años.
3. "3+ years" con un candidato de {exp_text} años es ratio 2.0 → tope 55, NO 45.
4. Si la oferta no declara años explícitos, no inventes un requisito ni apliques penalización por años.
5. Si ya aplicaste un tope por años, no apliques además la penalización por seniority de la sección siguiente: usa la más severa."""
        else:
            experience_rules = (
                "La experiencia del candidato no está declarada. No apliques "
                "penalizaciones por gap de años; sí puedes penalizar seniority "
                "explícita en el título o en la descripción."
            )

        return f"""Eres un reclutador experto evaluando qué tan bien calza una oferta con un perfil.

## Perfil estructurado del candidato
- Formación/título: {self.profile.title}
- Skills: {', '.join(self.profile.skills)}
- Años de experiencia: {exp_text}
- Educación: {self.profile.education}
- Ubicaciones preferidas: {', '.join(self.profile.locations)}

## Evidencia de proyectos
{evidence_text}

## Experiencia completa del candidato (Resume)
{raw}

## Oferta
- Título: {job.title}
- Empresa: {job.company}
- Ubicación: {job.location}
- Remoto: {job.remote}
- Descripción: {job.description[:2000]}

## Reglas de scoring (OBEDECÉ ESTAS REGLAS AL PIE DE LA LETRA)

### Criterio general
- No evalúes por familia de cargo ni por roles objetivo: no existe una lista de roles preferidos.
- Evalúa skills concretas, requisitos, experiencia, seniority, ubicación y condiciones.
- El título sirve para detectar seniority y tecnologías explícitas, no para premiar una familia de cargo.

### Penalización por experiencia requerida vs. experiencia real:
{experience_rules}

### Seniority explícita
- Detecta seniority explícita en el título o requisitos (Senior, Staff, Lead, Principal, Architect, Head, Chief, Director, VP) y aplica -15 puntos.
- Si ya aplicaste un tope por años, no sumes esta penalización: usa la más severa.
- No penalices seniority que no esté declarada explícitamente.

### Penalización por ubicación:
- Oferta presencial fuera de Chile: -20 puntos
- Oferta híbrida en Chile: -5 puntos
- Oferta remota sin restricción geográfica (Remoto Mundial): +10 puntos
- Oferta remota restringida a otro país: -15 puntos

### Stack principal
1. Identifica las tecnologías principales de la oferta a partir del título y la descripción (lenguajes de programación, frameworks, bases de datos, herramientas core). No incluyas metodologías ni conceptos genéricos (Scrum, Agile, Git, CI/CD, Postman, Office 365).
2. Si el stack principal no coincide con las skills del candidato, aplica el tope 50 UNA VEZ. No sumes -15 por cada tecnología del mismo stack ni -25 adicional. Las skills del candidato son: {', '.join(self.profile.skills)}.
3. Si el stack principal sí coincide, no apliques el tope; puedes restar -5 por una tecnología secundaria faltante, con un máximo de -10.
4. No penalices tecnologías genéricas ni metodologías.

### Otros factores:
- Skills del candidato presentes en la oferta: +3 puntos por cada skill (máx 30 puntos acumulables)
- Skills faltantes críticos no cubiertos por el stack principal: -5 puntos cada una, máximo -10

### Calibración del score
- Usa el rango completo: evita asignar 45 por defecto a todos los roles con 3+ años.
- Un rol con stack y ubicación que calzan, pero con un gap de experiencia de 2x, puede quedar en 55; uno con gap de 3x o más queda en 45.
- No dupliques penalizaciones por el mismo requisito.

## Instrucciones adicionales
- No existe una lista de roles preferidos; no la inventes ni premies una oferta por su familia de cargo.
- El candidato busca trabajo remoto mundial o presencial en Chile. NO califiques como alta una oferta presencial fuera de Chile solo porque las skills coinciden.
- Si la oferta pide más experiencia de la declarada, trata el requisito como un factor dominante.
- No ignores la seniority explícita ni la brecha de experiencia cuando los años estén declarados.

Devuelve SOLO un JSON válido en este formato (sin markdown, sin explicación adicional):
{{
  "score": <0-100>,
  "skills_match": ["skill1", "skill2"],
  "skills_gap": ["skill3", "skill4"],
  "reason": "explicación breve en español de por qué calza o no"
}}"""

    def evaluate(self, job: Job) -> Optional[LLMResult]:
        """Evaluate a job with the configured provider chain."""
        return self.chain.evaluate(self._build_prompt(job))

    def match(self, job: Job) -> tuple[float, str, list[str], list[str]]:
        """Backward-compatible tuple interface."""
        result = self.evaluate(job)
        if result is None:
            return (0.0, "LLM no disponible", [], [])
        return (
            result.score,
            f"✨ IA: {result.reason}",
            result.skills_match,
            result.skills_gap,
        )

    def cache_key(self, job: Job, model: str) -> str:
        payload = "|".join(
            [
                _description_hash(job),
                self.profile_hash,
                model,
                RUBRIC_VERSION,
            ]
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def cache_keys(self, job: Job) -> list[tuple[str, str]]:
        """Return ``(model, cache_key)`` in provider order."""
        return [
            (model, self.cache_key(job, model))
            for _, model in self.chain.model_names()
        ]

    def description_hash(self, job: Job) -> str:
        return _description_hash(job)

    @property
    def rubric_version(self) -> str:
        return RUBRIC_VERSION

    def close(self) -> None:
        self.chain.close()

    @property
    def stats(self):
        return self.chain.stats
