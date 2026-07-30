"""LLM-based matcher using Gemini API (free tier) or local Ollama.

Evaluates jobs semantically against the user's profile and provides
natural language reasoning for each match score.
"""

import os
import json
import re
import time
from typing import Optional

from ..model import Profile, Job

try:
    from google import genai
    HAS_GEMINI = True
except ImportError:
    HAS_GEMINI = False


GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")


class LLMMatcher:
    def __init__(self, profile: Profile, backend: str = "gemini"):
        self.profile = profile
        self.backend = backend

    @staticmethod
    def _detect_role(title: str) -> str:
        t = title.lower()
        if re.search(r'\b(qa\s*(automation|engineer|analyst)|test\s*(automation|engineer)|selenium|playwright|sdet)\b', t):
            return "qa-automation"
        if re.search(r'\b(mlops|ml\s*engineer|machine\s*learning\s*(engineer|ops|infra)|ai\s*platform)\b', t):
            return "mlops-engineer"
        if re.search(r'\b(ai\s*engineer|data\s*scientist|deep\s*learning|llm|rag|gen\s*ai)\b', t):
            return "ai-engineer"
        if re.search(r'\b(data\s*engineer|data\s*engineering|etl\s*engineer)\b', t):
            return "data-engineer"
        if re.search(r'\b(platform\s*engineer|devops\s*engineer|sre|site\s*reliability|infrastructure\s*engineer)\b', t):
            return "platform-engineer"
        if re.search(r'\b(full\s*stack|fullstack)\b', t):
            return "full-stack"
        if re.search(r'\b(back\s*end|backend)\b', t):
            return "backend"
        return "generic"

    def _build_prompt(self, job: Job) -> str:
        role = self._detect_role(job.title)
        raw = self.profile.resume_variants.get(role, self.profile.raw_text)
        raw = raw[:3000] if raw else ""
        exp_years = self.profile.experience_years
        return f"""Eres un reclutador experto evaluando qué tan bien calza una oferta con un perfil.

## Perfil estructurado del candidato
- Rol: {self.profile.title}
- Skills: {', '.join(self.profile.skills)}
- Años de experiencia: {exp_years}
- Educación: {self.profile.education}
- Ubicaciones preferidas: {', '.join(self.profile.locations)}
- Roles preferidos: {', '.join(self.profile.preferred_roles)}

## Experiencia completa del candidato (Resume)
{raw}

## Oferta
- Título: {job.title}
- Empresa: {job.company}
- Ubicación: {job.location}
- Remoto: {job.remote}
- Descripción: {job.description[:2000]}

## Reglas de scoring (OBEDECÉ ESTAS REGLAS AL PIE DE LA LETRA)

### Penalización por experiencia requerida vs. experiencia real:

1. Si la oferta requiere más experiencia de la que tiene el candidato:
   - Gap de 1 año o menos: restar 5 puntos
   - Gap de 2 a 3 años: restar 15 puntos
   - Gap de 4 a 6 años: restar 30 puntos
   - Gap de 7+ años: restar 45 puntos

2. Si la oferta requiere 3x o más de la experiencia del candidato (ej: requiere 6+ años y el candidato tiene 1.5):
   - PUNTUACIÓN MÁXIMA = 45, no importa cuántas skills coincidan

3. Si la oferta requiere 2x o más de la experiencia del candidato:
   - PUNTUACIÓN MÁXIMA = 55, no importa cuántas skills coincidan

4. Detecta seniority explícita en la descripción de la oferta (Senior, Staff, Lead, Principal, Architect, Head, Chief, Director, VP) y aplica penalización adicional de -15 puntos.

### Penalización por ubicación:
- Oferta presencial fuera de Chile: -20 puntos
- Oferta híbrida en Chile: -5 puntos
- Oferta remota sin restricción geográfica (Remoto Mundial): +10 puntos
- Oferta remota restringida a otro país: -15 puntos

### Penalización por stack principal de la oferta:
1. Identifica las tecnologías principales de la oferta a partir del título y la descripción (lenguajes de programación, frameworks, bases de datos, herramientas core). No incluyas metodologías ni conceptos genéricos (Scrum, Agile, Git, CI/CD, Postman, Office 365).
2. Por cada tecnología principal de la oferta que NO esté en las skills del candidato, aplica una penalización de -15 puntos. Las skills del candidato son: {', '.join(self.profile.skills)}.
3. Si el título del cargo incluye explícitamente tecnologías (ej: "Angular", "Node.js", "React", "Vue.js", "Python", "Ruby on Rails", "Java", "Go", "PHP", "C#", ".NET") y esa tecnología específica NO está en las skills del candidato, penaliza -25 puntos adicionales (stack mismatch grave).
4. Una oferta cuyo stack principal no coincide con el del candidato NO puede tener score superior a 50, incluso si las skills genéricas (JavaScript, SQL, Git, etc.) coinciden.

### Otros factores:
- Skills del candidato presentes en la oferta: +3 puntos por cada skill (máx 30 puntos acumulables)
- Skills faltantes críticos: -5 puntos cada uno

## Instrucciones adicionales
- El candidato tiene {exp_years} años de experiencia profesional. NO ignores la brecha de experiencia.
- El candidato busca trabajo remoto mundial o presencial en Chile. NO califiques como alta una oferta presencial fuera de Chile solo porque las skills coinciden.
- Si la oferta es "Full Stack Engineer" pero el candidato es junior (1.5 años), trata el requisito de experiencia como el factor dominante.

Devuelve SOLO un JSON válido en este formato (sin markdown, sin explicación adicional):
{{
  "score": <0-100>,
  "skills_match": ["skill1", "skill2"],
  "skills_gap": ["skill3", "skill4"],
  "reason": "explicación breve en español de por qué calza o no"
}}"""

    def match(self, job: Job) -> tuple[float, str, list[str], list[str]]:
        if self.backend == "ollama":
            return self._match_ollama(job)
        return self._match_gemini(job)

    def _match_gemini(self, job: Job) -> tuple[float, str, list[str], list[str]]:
        if not HAS_GEMINI:
            return self._fallback(job)

        api_key = os.environ.get("GEMINI_API_KEY", "")
        if not api_key:
            return self._fallback(job)

        for attempt in range(3):
            try:
                client = genai.Client(api_key=api_key)
                response = client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=self._build_prompt(job),
                )
                text = response.text.strip()
                text = text.replace("```json", "").replace("```", "").strip()
                data = json.loads(text)

                score = min(100, max(0, data.get("score", 0)))
                skills_match = data.get("skills_match", [])
                skills_gap = data.get("skills_gap", [])
                reason = data.get("reason", "Evaluado por Gemini")

                return score, f"✨ IA: {reason}", skills_match, skills_gap

            except Exception as e:
                estr = str(e)
                is_quota = "429" in estr or "RESOURCE_EXHAUSTED" in estr or "quota" in estr.lower()
                is_server_error = "500" in estr or "503" in estr or "INTERNAL" in estr or "unavailable" in estr.lower()
                if (is_quota or is_server_error) and attempt < 2:
                    m = re.search(r"retry in ([\d.]+)s", estr)
                    delay = float(m.group(1)) + 2 if m else (60 if is_server_error else 45)
                    tag = "server error" if is_server_error else "quota"
                    print(f"  [dim]Gemini {tag}, retrying in {delay:.0f}s...[/dim]")
                    time.sleep(delay)
                    continue
                print(f"  [dim]Gemini error: {e}[/dim]")
                return self._fallback(job)

        return self._fallback(job)

    def _match_ollama(self, job: Job) -> tuple[float, str, list[str], list[str]]:
        try:
            import requests
            base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
            model = os.environ.get("OLLAMA_MODEL", "phi4-mini")
            response = requests.post(
                f"{base_url}/api/generate",
                json={"model": model, "prompt": self._build_prompt(job), "stream": False},
                timeout=30,
            )
            text = response.json().get("response", "")
            text = text.replace("```json", "").replace("```", "").strip()
            data = json.loads(text)

            score = min(100, max(0, data.get("score", 0)))
            skills_match = data.get("skills_match", [])
            skills_gap = data.get("skills_gap", [])
            reason = data.get("reason", "Evaluado por Ollama")

            return score, f"✨ IA: {reason}", skills_match, skills_gap

        except Exception:
            return self._fallback(job)

    def _fallback(self, job: Job) -> tuple[float, str, list[str], list[str]]:
        return (0.0, "LLM no disponible", [], [])
