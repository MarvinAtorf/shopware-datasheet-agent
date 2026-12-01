"""Pareto front for field accuracy against cost."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ParetoPoint:
    arm: str
    accuracy: float
    cost_p50: float


def pareto_front(points: list[ParetoPoint]) -> list[ParetoPoint]:
    """Return the non-dominated points, cheapest first.

    A point is dominated when another point is at least as accurate and
    no more expensive, and better on at least one of those.
    """
    front: list[ParetoPoint] = []
    for point in points:
        dominated = False
        for other in points:
            if other.arm == point.arm:
                continue
            cheaper_or_equal = other.cost_p50 <= point.cost_p50
            better_or_equal = other.accuracy >= point.accuracy
            strictly_better = (
                other.accuracy > point.accuracy or other.cost_p50 < point.cost_p50
            )
            if cheaper_or_equal and better_or_equal and strictly_better:
                dominated = True
                break
        if not dominated:
            front.append(point)
    return sorted(front, key=lambda item: (item.cost_p50, -item.accuracy))
