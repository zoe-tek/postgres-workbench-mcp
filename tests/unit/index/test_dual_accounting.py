from dataclasses import replace
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import humanize
import pytest
from dual_accounting import Competition
from shadow_storage import MIB

from postgres_mcp.index.dta_calc import DatabaseTuningAdvisor
from postgres_mcp.index.dta_calc import IndexRecommendation
from postgres_mcp.index.index_opt_base import IndexTuningResult
from postgres_mcp.index.presentation import TextPresentation

TRAP = Competition(10 * MIB, (100, 60, 70, 45, 72, 48, 40, 35), (4 * MIB, MIB, MIB), (MIB, MIB, MIB))


class CachedAdvisor(DatabaseTuningAdvisor):
    async def search(self, keys, group, experiment=TRAP):
        self._table_size_cache["probe"] = experiment.base
        self._size_estimate_cache.update(zip(keys, experiment.charges))
        for mask, cost in enumerate(experiment.costs):
            self.cost_cache[frozenset(k for i, k in enumerate(keys) if mask & (1 << i))] = cost
        return await self._enumerate_greedy([], set(), experiment.costs[0], group)

    async def format_choice(self, choice, cost, keys, experiment=TRAP):
        result = await self._format_recommendations([], (choice, cost))
        assert self._size_estimate_cache == dict(zip(keys, experiment.charges))
        return result


@pytest.mark.asyncio
async def test_recovered_pair_uses_cached_charges_and_public_sizes(monkeypatch):
    driver = MagicMock()
    advisor = CachedAdvisor(driver, budget_mb=4, max_runtime_seconds=0)
    exp = Competition(4 * MIB, (100, 60, 60, 30), (2 * MIB, 2 * MIB), (MIB, MIB))
    candidates = sorted([IndexRecommendation("probe", (key,)) for key in "ba"], key=lambda c: c.definition)
    keys = [c.index_definition for c in candidates]
    selected, cost = await advisor.search(keys, set(candidates), exp)
    assert not selected and cost == exp.costs[0]
    cached = advisor.cost_cache.copy()
    mask = exp.fallback(4 * MIB, 0, completed=True, load=lambda: exp.expected)
    assert mask == 3
    formatted = await advisor.format_choice(set(candidates), exp.costs[mask], keys, exp)
    assert advisor.cost_cache == cached
    session = IndexTuningResult("fallback", 4, recommendations=formatted)
    monkeypatch.setattr(advisor, "analyze_workload", AsyncMock(return_value=session))
    presentation = TextPresentation(driver, advisor)
    monkeypatch.setattr(presentation, "_generate_query_impact", AsyncMock(return_value=[]))
    response = await presentation.analyze_queries(["SELECT * FROM probe WHERE a=1 OR b=1"], max_index_size_mb=4)
    summary, items = response["summary"], response["recommendations"]
    assert isinstance(summary, dict) and isinstance(items, list)
    assert summary["total_size_bytes"] == humanize.naturalsize(4 * MIB)
    assert [item["index_estimated_size"] for item in items] == [humanize.naturalsize(2 * MIB)] * 2
    driver.execute_query.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("expired", [False, True])
async def test_production_search_and_final_charge(reverse, expired, monkeypatch):
    driver = MagicMock()
    advisor = CachedAdvisor(driver, budget_mb=4)
    monkeypatch.setattr(advisor, "_check_time", lambda: expired)
    candidates = [IndexRecommendation("probe", (key,)) for key in "abc"]
    keys = [c.index_definition for c in candidates]
    group = set(reversed(candidates) if reverse else candidates)
    selected, cost = await advisor.search(keys, group)
    mask = sum(1 << keys.index(c.index_definition) for c in selected)
    assert mask == (2 if expired else TRAP.greedy(4 * MIB, soft=False))
    assert cost == TRAP.costs[mask]
    split = TRAP.greedy(4 * MIB, soft=True)
    choice = {c for i, c in enumerate(candidates) if split & (1 << i)}
    formatted = await advisor.format_choice(choice, TRAP.costs[split], keys)
    assert [r.estimated_size_bytes for r in formatted] == [4 * MIB]
    session = IndexTuningResult("split", 4, recommendations=formatted)
    monkeypatch.setattr(advisor, "analyze_workload", AsyncMock(return_value=session))
    presentation = TextPresentation(driver, advisor)
    monkeypatch.setattr(presentation, "_generate_query_impact", AsyncMock(return_value=[]))
    response = await presentation.analyze_queries(["SELECT * FROM probe WHERE a=1"], max_index_size_mb=4)
    summary, items = response["summary"], response["recommendations"]
    assert isinstance(summary, dict) and isinstance(items, list)
    assert summary["total_size_bytes"] == humanize.naturalsize(4 * MIB)
    assert items[0]["index_estimated_size"] == humanize.naturalsize(4 * MIB)
    advisor.budget_mb = 3
    assert not await advisor.format_choice(choice, TRAP.costs[split], keys)
    driver.execute_query.assert_not_called()


def test_displacement_is_visible_even_without_overrun():
    result = TRAP.compare(4 * MIB, TRAP.expected)
    assert result["baseline_mask"] == result["best_cost_mask"] == 6
    assert result["split_mask"] == 1
    assert result["split_cost_ratio"] == 1.5
    assert result["split_charge"] == 4 * MIB and result["split_expected"] == MIB
    assert result["split_overrun_bytes"] == 0
    assert result["best_split_mask"] == 6


@pytest.mark.parametrize("limit", range(1, 7))
def test_parity_and_oracle_isolation(limit):
    equal = replace(TRAP, expected=TRAP.charges)
    budget = limit * MIB
    assert equal.greedy(budget, soft=False) == equal.greedy(budget, soft=True) == equal.greedy(budget, soft=True, discount_budget=True)
    small = TRAP.compare(budget, TRAP.expected)
    large = TRAP.compare(budget, (9 * MIB,) * 3)
    for mode in ("baseline", "split", "discounted"):
        assert small[mode + "_mask"] == large[mode + "_mask"]
    assert large["split_charge"] <= budget and large["split_overrun_bytes"] > 0


def test_cost_ties_and_exact_budget():
    pair = Competition(10 * MIB, (100, 40, 40, 40), (2 * MIB, 2 * MIB), (2 * MIB, MIB))
    assert pair.greedy(2 * MIB, soft=False) == 1
    assert pair.greedy(2 * MIB, soft=True) == 2
    assert pair.greedy(2 * MIB - 1, soft=True) == 0
    assert pair.greedy(MIB, soft=True, discount_budget=True) == 2
    assert replace(pair, alpha=0).greedy(2 * MIB, soft=True) == 1


def test_reject_bad_measurements():
    with pytest.raises(ValueError, match="cost"):
        replace(TRAP, costs=(float("inf"),) * 8)
    with pytest.raises(ValueError, match="Incomplete"):
        replace(TRAP, costs=(100, 60))
    with pytest.raises(ValueError, match="storage"):
        replace(TRAP, expected=(5 * MIB, MIB, MIB))
    with pytest.raises(ValueError, match="physical"):
        TRAP.compare(MIB, (MIB,))
