"""Small exhaustive DTA experiments. Bit i identifies the ith candidate in DDL order."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import replace


def total(mask: int, sizes: tuple[int, ...]) -> int:
    return sum(size for i, size in enumerate(sizes) if mask & (1 << i))


@dataclass(frozen=True)
class Competition:
    base: int
    costs: tuple[float, ...]  # One measured workload cost per subset, including empty.
    charges: tuple[int, ...]
    expected: tuple[int, ...]
    alpha: float = 2.0
    minimum: float = 0.1

    def __post_init__(self):
        n = len(self.charges)
        if not 1 <= n <= 3 or len(self.costs) != 1 << n or len(self.expected) != n:
            raise ValueError("Incomplete or oversized experiment")
        if self.base <= 0 or any(not 0 < s <= b for s, b in zip(self.expected, self.charges)):
            raise ValueError("Invalid storage")
        if not all(math.isfinite(c) and c > 0 for c in self.costs):
            raise ValueError("Invalid cost")

    def objective(self, mask: int, sizes: tuple[int, ...]) -> float:
        return math.log(self.costs[mask]) + self.alpha * math.log(self.base + total(mask, sizes))

    def greedy(self, limit: int, *, soft: bool, discount_budget: bool = False, expired: Callable[[], bool] | None = None) -> int:
        """Mirror empty-seed search. An interrupted optional pass cannot return partial choices."""
        billed = self.expected if discount_budget else self.charges
        scored = self.expected if soft else self.charges
        current = 0
        while True:
            if expired and expired():
                return 0
            best = current
            best_gain = 0.0
            objective = self.objective(current, scored)
            for i in range(len(billed)):
                trial = current | (1 << i)
                if trial == current or total(trial, billed) > limit:
                    continue
                gain = (self.costs[current] - self.costs[trial]) / self.costs[current]
                score = self.objective(trial, scored)
                if gain < self.minimum or score >= objective:
                    continue
                if gain > best_gain or (gain == best_gain and best != current and score < self.objective(best, scored)):
                    best, best_gain = trial, gain
            if best == current:
                return current
            current = best

    def fallback(
        self,
        limit: int,
        baseline: int,
        *,
        completed: bool,
        load: Callable[[], tuple[int, ...] | None],
        expired: Callable[[], bool] | None = None,
    ) -> int:
        """Use the raw search result, never an empty response from formatting or an error.

        The loader models an optional batch in this analysis's fixed candidate order.
        None denotes unavailable metadata; cancellation and driver errors propagate.
        """
        if baseline or not completed or self.alpha <= 0 or (expired and expired()):
            return baseline
        start = self.objective(0, self.charges)
        rejected = [
            i
            for i, charge in enumerate(self.charges)
            if charge <= limit
            and (self.costs[0] - self.costs[1 << i]) / self.costs[0] >= self.minimum
            and self.objective(1 << i, self.charges) >= start
        ]
        if not rejected:
            return baseline
        sizes = load()
        if sizes is None or len(sizes) != len(self.charges):
            return baseline
        if any(type(size) is not int or not 0 < size <= charge for size, charge in zip(sizes, self.charges)):
            return baseline
        if not any(sizes[i] < self.charges[i] for i in rejected):
            return baseline
        replay = replace(self, expected=sizes)
        result = replay.greedy(limit, soft=True, expired=expired)
        return baseline if expired and expired() else result

    def choices(self, limit: int) -> dict[str, int]:
        """Freeze all hypothetical decisions before physical DDL."""
        feasible = [m for m in range(len(self.costs)) if total(m, self.charges) <= limit]
        baseline = self.greedy(limit, soft=False)
        split = self.greedy(limit, soft=True)
        return {
            "baseline": baseline,
            "fallback": self.fallback(limit, baseline, completed=True, load=lambda: self.expected),
            "split": split,
            "discounted": self.greedy(limit, soft=True, discount_budget=True),
            "best_cost": min(feasible, key=lambda m: self.costs[m]),
            "best_split": min(feasible, key=lambda m: self.objective(m, self.expected)),
            "best_baseline": min(feasible, key=lambda m: self.objective(m, self.charges)),
        }

    def compare(self, limit: int, physical: tuple[int, ...], frozen: dict[str, int] | None = None) -> dict[str, int | float]:
        """Oracle subsets have no greedy path or per-step improvement constraint."""
        if len(physical) != len(self.charges) or min(physical) <= 0:
            raise ValueError("Missing physical control")
        fits = [m for m in range(len(self.costs)) if total(m, physical) <= limit]
        choices = dict(self.choices(limit) if frozen is None else frozen)
        choices["best_physical"] = min(fits, key=lambda m: self.objective(m, physical))
        baseline, split = choices["baseline"], choices["split"]
        metrics: dict[str, int | float] = {"split_cost_ratio": self.costs[split] / self.costs[baseline]}
        metrics["fallback_cost_ratio"] = self.costs[choices["fallback"]] / self.costs[baseline]
        for label, mask in choices.items():
            metrics[label + "_mask"] = mask
            metrics[label + "_cost"] = self.costs[mask]
            metrics[label + "_charge"] = total(mask, self.charges)
            metrics[label + "_expected"] = total(mask, self.expected)
            metrics[label + "_physical"] = total(mask, physical)
            metrics[label + "_physical_objective"] = self.objective(mask, physical)
            metrics[label + "_overrun_bytes"] = max(0, total(mask, physical) - limit)
        return metrics
