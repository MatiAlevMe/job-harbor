"""Single experience cap shared by the keyword and LLM paths.

The cap is a ``min``, not an extra subtraction: applying it twice is
idempotent. The keyword matcher no longer applies its own 3x cap and the LLM
prompt uses the same ratio rule, so a job cannot be penalised twice for the
same years requirement.
"""

from __future__ import annotations

from typing import Optional


def experience_cap(
    required_years: float, experience_years: float
) -> Optional[float]:
    """Return the score cap for an explicit years requirement.

    ``None`` means no cap: the offer does not declare years, the profile does
    not declare experience, or the ratio is below 2x.
    """
    required = float(required_years or 0)
    current = float(experience_years or 0)
    if required <= 0 or current <= 0:
        return None
    ratio = required / current
    if ratio >= 3:
        return 45.0
    if ratio >= 2:
        return 55.0
    return None


def apply_experience_cap(
    score: float, required_years: float, experience_years: float
) -> float:
    """Clamp ``score`` with the single experience cap, if any."""
    cap = experience_cap(required_years, experience_years)
    if cap is None:
        return float(score)
    return min(float(score), cap)
