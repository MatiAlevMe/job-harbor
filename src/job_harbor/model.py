from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Profile:
    name: str = ""
    title: str = ""
    skills: list[str] = field(default_factory=list)
    cv_skills: list[str] = field(default_factory=list)
    skill_vocabulary: list[str] = field(default_factory=list)
    experience_years: float = 0.0
    seniority_level: str = "junior"
    education: str = ""
    projects: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    raw_text: str = ""
    project_stacks: dict[str, list[str]] = field(default_factory=dict)
    evidence: list[str] = field(default_factory=list)
    skill_vocabulary: list[str] = field(default_factory=list)
    empty_skill_score: float = 50.0
    require_skill_match: bool = False
    mention_policy: dict = field(default_factory=dict)
    location_policy: dict = field(default_factory=dict)
    profile_hash: str = ""


@dataclass
class Job:
    title: str
    company: str
    location: str
    remote: bool = False
    url: str = ""
    description: str = ""
    requirements: list[str] = field(default_factory=list)
    source: str = ""
    salary_range: Optional[str] = None
    posted_date: Optional[str] = None
    match_score: float = 0.0
    match_reason: str = ""
    skill_matches: list[str] = field(default_factory=list)
    skill_gaps: list[str] = field(default_factory=list)
    candidate_score: float = 0.0
    eligible: bool = True
    eligibility_reason: str = ""
    score_breakdown: dict = field(default_factory=dict)
