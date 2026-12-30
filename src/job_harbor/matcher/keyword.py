"""Keyword matcher with eligibility, real gaps and a composite score."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field, replace
from typing import Optional

from ..model import Job, Profile
from .eligibility import Eligibility, assess_eligibility
from .experience import experience_cap
from .mentions import assess_mention
from .skills import SkillAssessment, assess_skills, requirements_text

SENIOR_PATTERNS = [
    (re.compile(r"\bsenior\b", re.IGNORECASE), 20),
    (re.compile(r"\bsr\.?\b", re.IGNORECASE), 20),
    (re.compile(r"\blead\b", re.IGNORECASE), 25),
    (re.compile(r"\bprincipal\b", re.IGNORECASE), 25),
    (re.compile(r"\bstaff\b", re.IGNORECASE), 25),
    (re.compile(r"\barchitect\b", re.IGNORECASE), 25),
    (re.compile(r"\bhead\b", re.IGNORECASE), 30),
    (re.compile(r"\bchief\b", re.IGNORECASE), 30),
    (re.compile(r"\bvp\b", re.IGNORECASE), 30),
    (re.compile(r"\bvice\s+president\b", re.IGNORECASE), 30),
    (re.compile(r"\bdirector\b", re.IGNORECASE), 30),
    (re.compile(r"\bexpert\b", re.IGNORECASE), 20),
]

EXP_RE = re.compile(
    r"(?<![\d.])(\d+)\+?\s*(?:year|yr|año)s?\s*(?:of\s+)?"
    r"(?:exp|experience|experiencia)?",
    re.IGNORECASE,
)

JUNIOR_RE = re.compile(
    r"\b(?:junior|jr\.?|trainee|entry|graduate|associate|inicial)\b",
    re.IGNORECASE,
)


@dataclass
class ScoreBreakdown:
    score: float
    technical: float
    seniority: float
    modality: float
    compensation: float
    recency: float
    eligible: bool
    eligibility_reason: str
    work_mode: str
    remote_scope: str
    skills_found: list[str] = field(default_factory=list)
    skills_gap: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    required_years: int = 0
    experience_cap: Optional[float] = None
    reason: str = ""

    def as_dict(self) -> dict:
        return {
            "technical": self.technical,
            "seniority": self.seniority,
            "modality": self.modality,
            "compensation": self.compensation,
            "recency": self.recency,
            "eligible": self.eligible,
            "eligibility_reason": self.eligibility_reason,
            "work_mode": self.work_mode,
            "remote_scope": self.remote_scope,
            "skills_found": self.skills_found,
            "skills_gap": self.skills_gap,
            "evidence": self.evidence,
            "required_years": self.required_years,
            "experience_cap": self.experience_cap,
        }


def _parse_salary_to_monthly_usd(
    salary_range: Optional[str],
) -> Optional[float]:
    if not salary_range:
        return None
    text = salary_range.strip()
    if not text:
        return None

    text_lower = text.lower()
    is_clp = bool(re.search(r"clp", text_lower))
    is_hourly = bool(re.search(r"(?:/hr|/hour|por hora|/h\b)", text_lower))
    is_yearly = bool(
        re.search(r"(?:/yr|/year|/año|anual|per year|per annum|/a\b)", text_lower)
    )

    all_nums = []
    for token in re.findall(r"\d[\d,]*(?:\.\d+)?k?", text_lower):
        try:
            val = token.lower()
            if val.endswith("k"):
                val_num = float(val[:-1].replace(",", "")) * 1000
            else:
                val_num = float(val.replace(",", ""))
            all_nums.append(val_num)
        except ValueError:
            continue

    if not all_nums:
        return None

    avg = sum(all_nums) / len(all_nums)
    monthly = avg

    if is_hourly:
        monthly *= 160
    elif is_yearly:
        monthly /= 12.0
    elif is_clp:
        monthly /= 850.0
    elif avg < 20000:
        pass
    else:
        monthly /= 12.0

    return round(monthly, 0)


def _compensation_score(salary_range: Optional[str]) -> float:
    monthly = _parse_salary_to_monthly_usd(salary_range)
    if monthly is None:
        return 50.0
    if monthly >= 3000:
        return 100.0
    if monthly >= 2000:
        return 80.0
    if monthly >= 1000:
        return 65.0
    return 40.0


def _recency_score(posted_date: Optional[str]) -> float:
    if not posted_date:
        return 50.0
    try:
        dt = datetime.datetime.strptime(str(posted_date)[:10], "%Y-%m-%d")
        days_ago = (datetime.datetime.now() - dt).days
    except (ValueError, TypeError):
        return 50.0
    if days_ago <= 3:
        return 100.0
    if days_ago <= 7:
        return 80.0
    if days_ago <= 14:
        return 65.0
    return 40.0


def _required_years(job: Job) -> int:
    text = f"{job.title or ''}\n{requirements_text(job)}"
    matches = [int(match.group(1)) for match in EXP_RE.finditer(text)]
    return max(matches) if matches else 0


class KeywordMatcher:
    WEIGHTS = {
        "technical": 0.40,
        "seniority": 0.20,
        "modality": 0.20,
        "compensation": 0.10,
        "recency": 0.10,
    }

    def __init__(self, profile: Profile):
        self.profile = profile

    def _seniority_fit(self, job: Job, required_years: int) -> tuple[float, list[str]]:
        title_lower = (job.title or "").lower()
        req_text = requirements_text(job)
        tags: list[str] = []
        penalty = 0

        for pattern, value in SENIOR_PATTERNS:
            if pattern.search(title_lower):
                penalty += value
                tags.append(f"+Senior({value})")
                break

        if required_years > 0 and self.profile.experience_years > 0:
            ratio = required_years / self.profile.experience_years
            if ratio >= 2:
                # The cap is applied once in main, after the LLM integration.
                # Do not add the gap/ratio penalties here: that was the double
                # penalty that pushed 2x and 3x offers far below their cap.
                pass
            else:
                gap = required_years - self.profile.experience_years
                if gap > 0:
                    if gap <= 1:
                        gap_penalty = 3
                    elif gap <= 2:
                        gap_penalty = 6
                    else:
                        gap_penalty = 9
                    penalty += gap_penalty
                    tags.append(f"+{required_years}a exp(-{gap_penalty})")

        if req_text and not tags:
            for pattern, value in SENIOR_PATTERNS:
                if pattern.search(req_text.lower()):
                    penalty += max(5, value // 2)
                    tags.append("+Senior en requisitos")
                    break

        if JUNIOR_RE.search(title_lower):
            penalty -= 5
            tags.append("-Junior")

        return max(0.0, min(100.0, 100.0 - penalty)), tags

    def evaluate(self, job: Job) -> ScoreBreakdown:
        eligibility: Eligibility = assess_eligibility(job, self.profile)
        skills: SkillAssessment = assess_skills(job, self.profile)
        mention = assess_mention(job, self.profile)
        if mention.deferred:
            eligibility = replace(
                eligibility,
                eligible=False,
                reason=mention.reason,
                modality_score=0,
            )
        elif self.profile.require_skill_match and skills.offer_total == 0:
            eligibility = replace(
                eligibility,
                eligible=False,
                reason="Sin skills del perfil",
                modality_score=0,
            )
        required_years = _required_years(job)
        seniority, seniority_tags = self._seniority_fit(job, required_years)
        compensation = _compensation_score(job.salary_range)
        recency = _recency_score(job.posted_date)

        technical = skills.technical_score
        composite = (
            self.WEIGHTS["technical"] * technical
            + self.WEIGHTS["seniority"] * seniority
            + self.WEIGHTS["modality"] * eligibility.modality_score
            + self.WEIGHTS["compensation"] * compensation
            + self.WEIGHTS["recency"] * recency
        )
        eligible = eligibility.eligible
        eligibility_reason = eligibility.reason
        score = round(composite) if eligible else 0.0
        gate = eligibility.min_score_gate
        if eligible and gate is not None and score < gate:
            eligible = False
            score = 0.0
            eligibility_reason = f"Santiago requiere score ≥ {gate}"
        cap = experience_cap(required_years, self.profile.experience_years)

        reason_parts: list[str] = []
        if skills.found:
            reason_parts.append(f"Skills: {', '.join(skills.found[:4])}")
        if skills.gap:
            reason_parts.append(f"Gaps: {', '.join(skills.gap[:3])}")
        reason_parts.append(eligibility.reason)
        reason_parts.extend(seniority_tags)
        if skills.evidence:
            reason_parts.append(f"Evidencia: {', '.join(skills.evidence[:2])}")
        if cap is not None:
            reason_parts.append(f"Tope {cap:.0f} ({required_years}/{self.profile.experience_years:g}x exp)")
        if eligible and compensation >= 80:
            reason_parts.append("Salario")
        if eligible and recency >= 80:
            reason_parts.append("Reciente")

        reason = " | ".join(reason_parts) if reason_parts else "General match"
        if not eligible:
            reason = f"No elegible: {eligibility_reason}"

        breakdown = ScoreBreakdown(
            score=score,
            technical=technical,
            seniority=seniority,
            modality=float(eligibility.modality_score),
            compensation=compensation,
            recency=recency,
            eligible=eligible,
            eligibility_reason=eligibility_reason,
            work_mode=eligibility.work_mode,
            remote_scope=eligibility.remote_scope,
            skills_found=skills.found,
            skills_gap=skills.gap,
            evidence=skills.evidence,
            required_years=required_years,
            experience_cap=cap,
            reason=reason,
        )

        job.match_score = breakdown.score
        job.match_reason = breakdown.reason
        job.skill_matches = breakdown.skills_found
        job.skill_gaps = breakdown.skills_gap
        job.eligible = breakdown.eligible
        job.eligibility_reason = breakdown.eligibility_reason
        job.score_breakdown = breakdown.as_dict()
        return breakdown

    def match(self, job: Job) -> tuple[float, str, list[str], list[str]]:
        breakdown = self.evaluate(job)
        return (
            breakdown.score,
            breakdown.reason,
            breakdown.skills_found,
            breakdown.skills_gap,
        )
