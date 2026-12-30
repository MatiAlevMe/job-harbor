"""Mention rules for professional profiles with specialties.

A profile can declare which mentions are in scope and which are deferred. The
rule works on the offer text only and does not call the LLM, so it also applies
in keyword-only runs.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from ..model import Job, Profile


def _fold(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text or "")
    return normalized.encode("ascii", "ignore").decode().lower()


@dataclass
class MentionAssessment:
    deferred: bool
    reason: str
    term: str = ""


def assess_mention(job: Job, profile: Profile) -> MentionAssessment:
    """Return whether the offer belongs to a deferred mention.

    Order of precedence: an explicit required mention wins over a deferred one
    (a posting can list several), then a deferred mention excludes the offer,
    and finally the profile decides what to do when no mention is stated.
    """
    policy = profile.mention_policy or {}
    required = policy.get("required_any") or []
    deferred = policy.get("deferred_any") or []
    if not required and not deferred:
        return MentionAssessment(False, "")

    text = _fold(
        " ".join(
            [
                job.title or "",
                job.description or "",
                " ".join(job.requirements or []),
            ]
        )
    )

    required_hit = next(
        (str(term) for term in required if _fold(str(term)) in text), None
    )
    if required_hit:
        return MentionAssessment(False, f"Mención: {required_hit}")

    deferred_hit = next(
        (str(term) for term in deferred if _fold(str(term)) in text), None
    )
    if deferred_hit:
        return MentionAssessment(
            True, f"Mención diferida: {deferred_hit}", deferred_hit
        )

    default = str(policy.get("default") or "include").strip().lower()
    if default == "defer":
        return MentionAssessment(True, "Mención no identificada")
    return MentionAssessment(False, "")
