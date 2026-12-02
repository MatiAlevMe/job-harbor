"""LLM score integration and offline calibration variants.

The daily path uses :func:`integrate_filter`: the keyword score is the base and
the LLM only vetoes clear mismatches or adds a small bounded bonus. The older
bounded-shift variant stays available for offline A/B comparisons on the gold
set, but it is not the default.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

DEFAULT_NEUTRAL_SCORE = 70.0
DEFAULT_WEIGHT = 0.30
DEFAULT_MAX_ADJUST = 10.0
DEFAULT_REJECT_THRESHOLD = 30.0
DEFAULT_REJECT_CAP = 40.0
DEFAULT_LOW_THRESHOLD = 50.0
DEFAULT_LOW_CAP = 60.0

DEFAULT_VETO_THRESHOLD = 30.0
DEFAULT_VETO_CAP = 40.0
DEFAULT_BONUS_THRESHOLD = 80.0
DEFAULT_MAX_BONUS = 5.0


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


@dataclass(frozen=True)
class Integration:
    """Result of integrating one LLM score into the keyword ranking."""

    keyword_score: float
    final_score: float
    veto: bool = False
    bonus: float = 0.0
    cap: Optional[float] = None

    @property
    def adjustment(self) -> float:
        """Applied difference, after veto, bonus and cap."""
        return round(self.final_score - self.keyword_score, 1)


def integrate_filter(
    keyword_score: float,
    llm_score: Optional[float],
    *,
    cap: Optional[float] = None,
    veto_threshold: float = DEFAULT_VETO_THRESHOLD,
    veto_cap: float = DEFAULT_VETO_CAP,
    bonus_threshold: float = DEFAULT_BONUS_THRESHOLD,
    max_bonus: float = DEFAULT_MAX_BONUS,
) -> Integration:
    """Integrate an LLM score without blending or penalising the middle band.

    - LLM below ``veto_threshold`` caps the final score at ``veto_cap``.
    - LLM at or above ``bonus_threshold`` adds up to ``max_bonus`` points.
    - The 30-80 band is left unchanged: it is where Gemini and MiMo disagree
      most, so a negative shift there would be noise, not signal.
    - The experience cap is applied last and only as a ``min``.
    """
    keyword = _clamp(float(keyword_score))
    final = keyword
    veto = False
    bonus = 0.0

    if llm_score is not None:
        llm = _clamp(float(llm_score))
        if llm < veto_threshold:
            final = min(final, float(veto_cap))
            veto = True
        elif llm >= bonus_threshold:
            # +5 at 90 or above; +2.5 at 85, matching the documented example.
            bonus = min(
                float(max_bonus),
                (llm - float(bonus_threshold)) * (float(max_bonus) / 10.0),
            )
            final = min(100.0, final + bonus)

    if cap is not None:
        final = min(final, float(cap))

    return Integration(
        keyword_score=round(keyword, 1),
        final_score=round(_clamp(final), 1),
        veto=veto,
        bonus=round(bonus, 1),
        cap=float(cap) if cap is not None else None,
    )


def calibrate_llm_score(
    keyword_score: float,
    llm_score: float,
    *,
    neutral: float = DEFAULT_NEUTRAL_SCORE,
    weight: float = DEFAULT_WEIGHT,
    max_adjust: float = DEFAULT_MAX_ADJUST,
    reject_threshold: float = DEFAULT_REJECT_THRESHOLD,
    reject_cap: float = DEFAULT_REJECT_CAP,
    low_threshold: float = DEFAULT_LOW_THRESHOLD,
    low_cap: float = DEFAULT_LOW_CAP,
) -> float:
    """Offline bounded-shift variant kept for gold-set comparisons.

    - ``neutral`` is the LLM score that leaves the keyword score untouched.
    - ``weight`` and ``max_adjust`` bound the positive/negative adjustment.
    - ``reject_threshold``/``reject_cap`` cap clear mismatches.
    - ``low_threshold``/``low_cap`` cap weak-but-not-rejected matches.
    """
    keyword = _clamp(float(keyword_score))
    llm = _clamp(float(llm_score))
    adjustment = weight * (llm - neutral)
    adjustment = max(-abs(max_adjust), min(abs(max_adjust), adjustment))
    final = keyword + adjustment
    if llm < reject_threshold:
        final = min(final, reject_cap)
    elif llm < low_threshold:
        final = min(final, low_cap)
    return round(_clamp(final), 1)
