"""Offline evaluation metrics for the labelled gold set.

The functions here are deliberately independent from SQLite, providers and the
CLI so they can be unit-tested with known cases. The harness in
``job-harbor-priv/scripts/eval-gold.py`` builds the rankings and calls these
helpers.
"""

from __future__ import annotations

import math
import random
from statistics import NormalDist
from typing import Callable, Iterable, Sequence

DEFAULT_CONFIDENCE = 0.95
DEFAULT_ITERATIONS = 2000


def _binary(labels: Iterable[float]) -> list[int]:
    return [1 if float(value) else 0 for value in labels]


def precision_at_k(labels: Sequence[float], k: int) -> float:
    """Relevant items in the first ``k`` positions divided by the items seen.

    When the ranking has fewer than ``k`` items, the denominator is the
    ranking length instead of ``k`` so a short list is not punished as if it
    had missing rows.
    """
    if k <= 0:
        raise ValueError("k must be positive")
    top = _binary(labels[:k])
    return sum(top) / len(top) if top else 0.0


def recall_at_k(labels: Sequence[float], k: int) -> float:
    """Relevant items in the first ``k`` positions over all relevant items."""
    if k <= 0:
        raise ValueError("k must be positive")
    binary = _binary(labels)
    total = sum(binary)
    if total == 0:
        return 0.0
    return sum(binary[:k]) / total


def dcg_at_k(labels: Sequence[float], k: int) -> float:
    """Discounted cumulative gain with binary relevance and log2 discount."""
    return sum(
        gain / math.log2(index + 2)
        for index, gain in enumerate(_binary(labels[:k]))
    )


def ndcg_at_k(labels: Sequence[float], k: int) -> float:
    """Normalised DCG at ``k`` (1.0 means the ideal ordering)."""
    actual = dcg_at_k(labels, k)
    ideal = dcg_at_k(sorted(_binary(labels), reverse=True), k)
    return actual / ideal if ideal else 0.0


def _ranks(values: Sequence[float]) -> list[float]:
    """Average ranks for ties, preserving the input order."""
    count = len(values)
    order = sorted(range(count), key=lambda index: values[index])
    ranks = [0.0] * count
    position = 0
    while position < count:
        end = position
        while (
            end + 1 < count
            and values[order[end + 1]] == values[order[position]]
        ):
            end += 1
        average = (position + end) / 2.0 + 1.0
        for index in range(position, end + 1):
            ranks[order[index]] = average
        position = end + 1
    return ranks


def pearson(x: Sequence[float], y: Sequence[float]) -> float:
    """Pearson correlation; 0.0 for short or constant series."""
    if len(x) != len(y):
        raise ValueError("x and y must have the same length")
    count = len(x)
    if count < 2:
        return 0.0
    mean_x = sum(x) / count
    mean_y = sum(y) / count
    covariance = sum(
        (value_x - mean_x) * (value_y - mean_y)
        for value_x, value_y in zip(x, y)
    )
    variance_x = sum((value - mean_x) ** 2 for value in x)
    variance_y = sum((value - mean_y) ** 2 for value in y)
    if variance_x == 0 or variance_y == 0:
        return 0.0
    return covariance / math.sqrt(variance_x * variance_y)


def spearman(x: Sequence[float], y: Sequence[float]) -> float:
    """Spearman rank correlation (average ranks for ties)."""
    if len(x) != len(y):
        raise ValueError("x and y must have the same length")
    return pearson(_ranks(x), _ranks(y))


def mae(x: Sequence[float], y: Sequence[float]) -> float:
    """Mean absolute error between two paired series."""
    if len(x) != len(y):
        raise ValueError("x and y must have the same length")
    if not x:
        return 0.0
    return sum(abs(value_x - value_y) for value_x, value_y in zip(x, y)) / len(x)


def jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    """Jaccard similarity; two empty sets are considered identical."""
    set_left = set(left)
    set_right = set(right)
    union = set_left | set_right
    if not union:
        return 1.0
    return len(set_left & set_right) / len(union)


def wilson_interval(
    successes: float,
    total: int,
    confidence: float = DEFAULT_CONFIDENCE,
) -> tuple[float, float]:
    """Wilson score interval for a proportion.

    ``successes`` is a count (float accepted for convenience); ``total`` is
    the sample size. Returns ``(low, high)`` clamped to ``[0, 1]``.
    """
    if total <= 0:
        return (0.0, 0.0)
    if not 0 <= successes <= total:
        raise ValueError("successes must be between 0 and total")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be between 0 and 1")
    proportion = successes / total
    z_value = NormalDist().inv_cdf(1.0 - (1.0 - confidence) / 2.0)
    denominator = 1.0 + z_value * z_value / total
    centre = (proportion + z_value * z_value / (2.0 * total)) / denominator
    margin = (
        z_value
        * math.sqrt(
            proportion * (1.0 - proportion) / total
            + z_value * z_value / (4.0 * total * total)
        )
        / denominator
    )
    if successes == 0:
        return (0.0, min(1.0, centre + margin))
    if successes == total:
        return (max(0.0, centre - margin), 1.0)
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def bootstrap_interval(
    items: Sequence,
    statistic: Callable[[list], float],
    confidence: float = DEFAULT_CONFIDENCE,
    iterations: int = DEFAULT_ITERATIONS,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile bootstrap interval for an arbitrary statistic.

    ``statistic`` receives a resampled list (same length as ``items``) and
    returns a scalar. The seed makes the harness reproducible.
    """
    if not items:
        return (0.0, 0.0)
    if iterations <= 0:
        raise ValueError("iterations must be positive")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be between 0 and 1")
    generator = random.Random(seed)
    size = len(items)
    values = []
    for _ in range(iterations):
        sample = [items[generator.randrange(size)] for _ in range(size)]
        values.append(float(statistic(sample)))
    values.sort()
    alpha = (1.0 - confidence) / 2.0
    low_index = int(alpha * (len(values) - 1))
    high_index = int((1.0 - alpha) * (len(values) - 1))
    return (values[low_index], values[high_index])
