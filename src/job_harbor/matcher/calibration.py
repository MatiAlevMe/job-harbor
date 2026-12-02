"""Bounded calibration of LLM scores.

The raw LLM score is not blended 50/50 with the keyword score: that made every
evaluated job lose ground against jobs that were never evaluated. Instead, the
LLM score is centered on a neutral value and can only move the keyword score
inside a small band. Clear mismatches (low LLM scores) still hit a hard cap, so
the LLM works as a filter and second opinion without replacing the keyword
ranking.
"""

from __future__ import annotations

DEFAULT_NEUTRAL_SCORE = 70.0
DEFAULT_WEIGHT = 0.30
DEFAULT_MAX_ADJUST = 10.0
DEFAULT_REJECT_THRESHOLD = 30.0
DEFAULT_REJECT_CAP = 40.0
DEFAULT_LOW_THRESHOLD = 50.0
DEFAULT_LOW_CAP = 60.0


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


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
    """Return the calibrated final score for one evaluated job.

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
