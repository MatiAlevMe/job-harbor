"""Offer skill extraction and real skill gaps."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..model import Job, Profile
from ..profile.loader import CORE_SKILLS_ORDERED

# Methodologies and generic concepts do not define a technical stack.
NON_STACK_SKILLS = {
    "Scrum",
    "Agile",
    "Kanban",
    "Git",
    "CI/CD",
    "Jira",
    "Confluence",
    "Slack",
    "MVP",
    "DDD",
    "POO",
    "SOLID",
    "GitOps",
    "Excel",
    "API",
    "REST",
    "Testing",
    "Automation",
}

REQUIREMENT_HEADINGS = (
    "requisito",
    "requirement",
    "must have",
    "necesario",
    "imprescindible",
    "lo que buscamos",
)

NICE_HEADINGS = (
    "nice to have",
    "deseable",
    "plus",
    "valoramos",
)


@dataclass
class SkillAssessment:
    found: list[str] = field(default_factory=list)
    gap: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    technical_score: float = 50.0
    offer_total: int = 0


def _heading_section(text: str, headings: tuple[str, ...]) -> str:
    if not text:
        return ""
    lines = text.splitlines()
    collecting = False
    buffer: list[str] = []
    for line in lines:
        if re.match(r"^#{1,4}\s+", line):
            collecting = any(heading in line.lower() for heading in headings)
            continue
        if collecting:
            buffer.append(line)
    return "\n".join(buffer)


def _requirements_text(job: Job) -> tuple[str, str]:
    description = job.description or ""
    must_section = _heading_section(description, REQUIREMENT_HEADINGS)
    nice_section = _heading_section(description, NICE_HEADINGS)
    explicit = "\n".join(
        line
        for line in description.splitlines()
        if re.search(
            r"\b(?:required|requires?|must|experiencia en|conocimientos? en|"
            r"requisitos?|imprescindible)\b",
            line,
            re.IGNORECASE,
        )
    )
    return "\n".join(
        [job.title or "", "\n".join(job.requirements or []), must_section, explicit]
    ), nice_section


def requirements_text(job: Job) -> str:
    """Return the offer text that contains explicit requirements."""
    return _requirements_text(job)[0]


def _has_skill(text: str, skill: str) -> bool:
    lower = skill.lower()
    pattern = (
        r"(?<![a-z0-9])"
        + re.escape(lower)
        + r"(?![a-z0-9])"
    )
    return bool(re.search(pattern, text))


def _vocabulary(profile: Profile) -> list[tuple[str, str]]:
    """Terms detected in offers.

    The default is the tech vocabulary. A declarative profile can declare its
    own domain terms; without them, a non-tech profile would never match.
    """
    terms = profile.skill_vocabulary
    if not terms:
        return CORE_SKILLS_ORDERED
    lowered = {term.lower(): term for term in terms}
    return sorted(lowered.items(), key=lambda item: (-len(item[0]), item[0]))


def _profile_skill_index(profile: Profile) -> dict[str, str]:
    """Skills claimed directly by cv/resume.

    Project-stacks skills are kept in ``Profile.skills`` for search, but a
    technology that only appears in a project is evidence, not a CV skill.
    """
    source = profile.cv_skills if profile.cv_skills else profile.skills
    return {skill.lower(): skill for skill in source}


def _evidence_index(profile: Profile) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for project, skills in (profile.project_stacks or {}).items():
        for skill in skills:
            index.setdefault(skill.lower(), []).append(project)
    return index


def assess_skills(job: Job, profile: Profile) -> SkillAssessment:
    """Compare the offer's stack with the profile and project evidence."""
    must_text, nice_text = _requirements_text(job)
    full_text = "\n".join(
        [
            job.title or "",
            "\n".join(job.requirements or []),
            job.description or "",
        ]
    )
    must_lower = must_text.lower()
    nice_lower = nice_text.lower()
    full_lower = full_text.lower()

    profile_index = _profile_skill_index(profile)
    evidence_index = _evidence_index(profile)

    matched_weight = 0.0
    total_weight = 0.0
    found: list[str] = []
    gap: list[str] = []
    evidence: list[str] = []
    gap_weights: dict[str, int] = {}

    for skill_lower, skill in _vocabulary(profile):
        if skill in NON_STACK_SKILLS or len(skill) <= 1:
            continue
        if not _has_skill(full_lower, skill_lower):
            continue

        if _has_skill(must_lower, skill_lower):
            weight = 3
        elif _has_skill(nice_lower, skill_lower):
            weight = 2
        else:
            weight = 1

        total_weight += weight
        if skill_lower in profile_index:
            found.append(profile_index[skill_lower])
            matched_weight += weight
        elif skill_lower in evidence_index:
            found.append(skill)
            matched_weight += weight * 0.75
            for project in evidence_index[skill_lower][:2]:
                evidence.append(f"{project} ({skill})")
        else:
            gap.append(skill)
            gap_weights[skill] = weight

    if total_weight <= 0:
        score = max(0.0, min(100.0, float(profile.empty_skill_score)))
        return SkillAssessment(technical_score=score, offer_total=0)

    gap.sort(key=lambda item: (-gap_weights.get(item, 0), item.lower()))
    technical = round(100.0 * matched_weight / total_weight, 1)

    return SkillAssessment(
        found=sorted(set(found)),
        gap=gap,
        evidence=sorted(set(evidence)),
        technical_score=min(100.0, max(0.0, technical)),
        offer_total=len(set(found) | set(gap)),
    )
