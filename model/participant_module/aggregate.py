"""TRL decision from per-level probabilities, chosen to maximise the expected TRL score.

Scoring (PROBLEM_DESCRIPTION §13.2): exact 1.0, off by one 0.5, abstain 0.25, otherwise 0.
The true TRL is taken as the highest level that is met: P(TRL = L) is proportional to
p(L) * prod_{k > L} (1 - p(k)). The guess with the highest expected score is returned, unless
abstaining (0.25) is better.
"""

from __future__ import annotations

ABSTAIN_SCORE = 0.25


def trl_distribution(level_probability: dict[int, float]) -> dict[int, float]:
    levels = sorted(level_probability)
    weights: dict[int, float] = {}
    for level in levels:
        weight = level_probability[level]
        for higher in levels:
            if higher > level:
                weight *= 1.0 - level_probability[higher]
        weights[level] = weight
    total = sum(weights.values())
    if total <= 0:
        return {level: 1.0 / len(levels) for level in levels} if levels else {}
    return {level: weight / total for level, weight in weights.items()}


def expected_score(distribution: dict[int, float], guess: int) -> float:
    score = 0.0
    for level, probability in distribution.items():
        if level == guess:
            score += probability
        elif abs(level - guess) == 1:
            score += 0.5 * probability
    return score


def decide(level_probability: dict[int, float]) -> tuple[int | None, dict[int, float], float]:
    """Return (trl or None to abstain, distribution, expected score of the decision)."""
    distribution = trl_distribution(level_probability)
    if not distribution:
        return None, distribution, ABSTAIN_SCORE
    best = max(range(1, 10), key=lambda g: (expected_score(distribution, g), -abs(g - 6)))
    score = expected_score(distribution, best)
    if score < ABSTAIN_SCORE:
        return None, distribution, ABSTAIN_SCORE
    return best, distribution, score


def decide_from_distribution(
    distribution: dict[int, float],
) -> tuple[int | None, dict[int, float], float]:
    total = sum(distribution.values())
    if total <= 0:
        return None, distribution, ABSTAIN_SCORE
    distribution = {level: p / total for level, p in distribution.items()}
    best = max(range(1, 10), key=lambda g: (expected_score(distribution, g), -abs(g - 6)))
    score = expected_score(distribution, best)
    if score < ABSTAIN_SCORE:
        return None, distribution, ABSTAIN_SCORE
    return best, distribution, score


# ---------------------------------------------------------------- v4 experiments (off by default)
def apply_questions(
    distribution: dict[int, float], answers: dict[str, float], weights: dict[str, float]
) -> dict[int, float]:
    """Move probability between neighbouring levels from yes/no answers about the report.

    partial     (yes = validation only partial or not satisfactory): part of 6 moves to 5
    operational (yes = operated in the actual environment): the 6/7 split moves toward the answer
    qualified   (no = no qualification testing of a final version): part of 8 moves to 7
    A weight of 0 leaves the distribution unchanged.
    """
    d = {level: float(distribution.get(level, 0.0)) for level in range(1, 10)}
    w = weights.get("partial", 0.0)
    if w and "partial" in answers:
        moved = w * answers["partial"] * d[6]
        d[6] -= moved
        d[5] += moved
    w = weights.get("operational", 0.0)
    if w and "operational" in answers:
        pair = d[6] + d[7]
        if pair > 0:
            share7 = (1 - w) * (d[7] / pair) + w * answers["operational"]
            d[6], d[7] = pair * (1 - share7), pair * share7
    w = weights.get("qualified", 0.0)
    if w and "qualified" in answers:
        moved = w * (1 - answers["qualified"]) * d[8]
        d[8] -= moved
        d[7] += moved
    return d


def apply_min_trl(distribution: dict[int, float], minimum: int) -> dict[int, float]:
    """Drop levels below minimum (for a target the case defines as a deployed system)."""
    if not minimum:
        return distribution
    kept = {level: (p if level >= minimum else 0.0) for level, p in distribution.items()}
    return kept if sum(kept.values()) > 0 else distribution