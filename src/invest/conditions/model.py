"""Pure calculations for shared economic, volatility, event and sector conditions."""

import itertools
import math
from dataclasses import dataclass


def average(values: list[float]) -> float:
    """Return the arithmetic mean of values."""
    if not values:
        raise ValueError("average requires at least one value")
    return sum(values) / len(values)


def standard_deviation(values: list[float]) -> float:
    """Return the sample standard deviation of values."""
    if len(values) < 2:
        return 0.0
    mean = average(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(max(0.0, variance))


def percentile_rank(values: list[float], target: float) -> float:
    """Return the share of values less than or equal to the target."""
    if not values:
        return 0.0
    return sum(1 for value in values if value <= target) / len(values)


def trailing_return(values: list[float], sessions: int) -> float | None:
    """Return total return over the last N price sessions."""
    if sessions <= 0 or len(values) <= sessions:
        return None
    start = values[-sessions - 1]
    if start == 0:
        return None
    return values[-1] / start - 1.0


def drawdown_from_peak(values: list[float]) -> float | None:
    """Return current drawdown from the trailing peak as a negative or zero ratio."""
    if not values:
        return None
    peak = max(values)
    if peak == 0:
        return None
    return values[-1] / peak - 1.0


def moving_average(values: list[float], window: int) -> float | None:
    """Return the latest simple moving average if enough observations exist."""
    if window <= 0 or len(values) < window:
        return None
    return average(values[-window:])


def log_returns(values: list[float]) -> list[float]:
    """Return log returns for a price series."""
    returns = []
    for previous, current in itertools.pairwise(values):
        if previous > 0 and current > 0:
            returns.append(math.log(current / previous))
    return returns


def realized_volatility(
    values: list[float],
    *,
    window: int = 20,
    periods_per_year: int = 252,
) -> float | None:
    """Return annualized realized volatility in percentage points."""
    returns = log_returns(values)
    if len(returns) < window:
        return None
    sample = returns[-window:]
    return standard_deviation(sample) * math.sqrt(periods_per_year) * 100.0


def uncertainty_interval(values: list[float], center: float | None = None) -> dict:
    """Return observed low/high/median bounds for uncertainty display."""
    if not values:
        return {"low": None, "high": None, "median": None, "basis": "missing"}
    ordered = sorted(values)
    mid = center if center is not None else ordered[len(ordered) // 2]
    return {
        "low": ordered[0],
        "high": ordered[-1],
        "median": ordered[len(ordered) // 2],
        "center": mid,
        "basis": "observed_history_range",
    }


@dataclass(frozen=True)
class DurationBranch:
    """One labelled resolution branch for an event duration model."""

    resolution_month: float
    weight: float
    label: str = ""

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "resolution_month": self.resolution_month,
            "weight": self.weight,
            "label": self.label,
        }


def event_duration_metrics(
    branches: list[DurationBranch],
    *,
    horizons: tuple[float, ...] = (1.0, 3.0, 6.0, 12.0),
    survived_months: float = 0.0,
) -> dict:
    """Compute expected duration, survival probabilities and conditional weights."""
    if not branches or any(branch.weight <= 0 for branch in branches):
        raise ValueError("event duration requires positive branch weights")
    total_weight = sum(branch.weight for branch in branches)
    if total_weight <= 0:
        raise ValueError("event duration weights must sum to a positive value")
    weights = [branch.weight / total_weight for branch in branches]
    expected_duration = sum(branch.resolution_month * weight for branch, weight in zip(branches, weights, strict=True))
    survival = {
        str(horizon): sum(
            weight for branch, weight in zip(branches, weights, strict=True) if branch.resolution_month > horizon
        )
        for horizon in horizons
    }
    ordered = sorted(branches, key=lambda branch: branch.resolution_month)
    cumulative = 0.0
    median_month = ordered[-1].resolution_month
    for branch, weight in zip(ordered, weights, strict=True):
        cumulative += weight
        if cumulative >= 0.5:
            median_month = branch.resolution_month
            break
    result = {
        "expected_duration_months": expected_duration,
        "median_duration_months": median_month,
        "range_months": [ordered[0].resolution_month, ordered[-1].resolution_month],
        "survival_probabilities": survival,
        "branches": [branch.to_dict() for branch in branches],
    }
    if survived_months > 0:
        surviving = [
            (branch, weight)
            for branch, weight in zip(branches, weights, strict=True)
            if branch.resolution_month > survived_months
        ]
        surviving_weight = sum(weight for _, weight in surviving)
        if surviving_weight > 0:
            conditional = [
                {
                    "resolution_month": branch.resolution_month,
                    "conditional_weight": weight / surviving_weight,
                    "label": branch.label,
                }
                for branch, weight in surviving
            ]
            result.update(
                {
                    "survived_months": survived_months,
                    "survival_probability_to_date": surviving_weight,
                    "conditional_branches": conditional,
                    "conditional_expected_total_months": sum(
                        branch.resolution_month * weight / surviving_weight for branch, weight in surviving
                    ),
                    "conditional_expected_remaining_months": sum(
                        (branch.resolution_month - survived_months) * weight / surviving_weight
                        for branch, weight in surviving
                    ),
                    "forward_survival_probabilities": {
                        str(horizon): sum(
                            weight
                            for branch, weight in surviving
                            if branch.resolution_month - survived_months > horizon
                        )
                        / surviving_weight
                        for horizon in horizons
                    },
                }
            )
        else:
            result.update(
                {
                    "survived_months": survived_months,
                    "survival_probability_to_date": 0.0,
                    "conditional_branches": [],
                }
            )
    return result


def classify_sector(price_momentum: float | None, operating_momentum: float | None) -> str:
    """Classify a sector cycle from price momentum and operating direction."""
    if price_momentum is None:
        return "insufficient_price_evidence"
    if operating_momentum is None:
        return "price_only_operating_missing"
    if price_momentum >= 0 and operating_momentum >= 0:
        return "expansion"
    if price_momentum < 0 and operating_momentum < 0:
        return "contraction"
    if price_momentum < 0 <= operating_momentum:
        return "recovery_candidate"
    return "valuation_review"


SECTOR_CYCLE_CLASSIFICATIONS = (
    "contraction",
    "stabilization",
    "recovery",
    "expansion",
    "insufficient_evidence",
    "mixed",
)


def classify_operating_cycle(
    *,
    level_score: float | None,
    momentum_score: float | None,
    improving_count: int,
    deteriorating_count: int,
    valid_count: int,
) -> str:
    """Classify a sector from independent operating indicators only."""
    if valid_count < 2 or level_score is None or momentum_score is None:
        return "insufficient_evidence"
    classification = "mixed"
    if improving_count >= 2:
        classification = "expansion" if level_score >= 0.55 else "recovery"
    elif deteriorating_count >= 2:
        classification = "contraction"
    elif improving_count > 0 and deteriorating_count > 0:
        classification = "mixed"
    elif abs(momentum_score - 0.5) <= 0.12 or (improving_count == 0 and deteriorating_count == 0):
        classification = "stabilization"
    return classification
