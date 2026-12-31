"""Offline controls: no database or external reports required."""

import asyncio
from dataclasses import replace
from unittest.mock import Mock

import pytest
from dual_accounting import Competition
from shadow_storage import MIB

# Run 52934031625, PostgreSQL 15. Costs in bitmask order, not independent-query approximations.
# Only alpha, base multipliers and the additional 6 MiB limit below are counterfactual.
MEASURED = Competition(
    5136384,
    (
        4048.466666666666,
        2728.253333333333,
        3244.4266666666663,
        1924.2133333333331,
        3328.2866666666664,
        2008.073333333333,
        2524.2466666666664,
        1204.0333333333333,
    ),
    (5251072, 1089536, 1089536),
    (1097728, 401408, 401408),
)
PHYSICAL = (385024, 360448, 344064)


@pytest.mark.parametrize(("alpha", "multiple"), [(0.75, 1), (1, 1), (2, 2), (2, 4)])
def test_measured_displacement(alpha, multiple):
    exp = replace(MEASURED, base=multiple * MEASURED.base, alpha=alpha)
    limit = 6 * MIB
    assert sum(exp.charges[:2]) == limit + 48 * 1024
    result = exp.compare(limit, PHYSICAL)
    assert result["baseline_mask"] == result["fallback_mask"] == 6  # B+C
    assert result["split_mask"] == 1  # A
    assert result["split_cost_ratio"] == pytest.approx(1.0808188317570655)
    assert result["fallback_cost_ratio"] == 1
    assert result["fallback_physical_objective"] < result["split_physical_objective"]


def test_measured_overlap_model_reverses_physical_order():
    # Same report, bits are (a), (a,b), (b). The composite is not discounted.
    exp = Competition(
        3375104, (3497.77, 980.605, 340.385, 336.385, 1463.515, 417.97, 340.385, 336.385), (2154496, 2695168, 2154496), (753664, 2695168, 761856)
    )
    physical = (688128, 778240, 696320)
    for mib in (5, 8, 12):
        result = exp.compare(mib * MIB, physical)
        assert result["fallback_mask"] == result["baseline_mask"] == result["best_physical_mask"] == 2
        assert result["best_split_mask"] == 5
        assert exp.objective(5, exp.expected) < exp.objective(2, exp.expected)
        assert result["fallback_physical"] < result["best_split_physical"]
        assert result["fallback_cost"] < result["best_split_cost"]


PAIR = Competition(4 * MIB, (100, 60, 60, 30), (2 * MIB, 2 * MIB), (MIB, MIB))


@pytest.mark.parametrize(
    ("exp", "limit", "completed"),
    [
        (MEASURED, MIB, True),  # budget alone
        (replace(PAIR, costs=(100, 95, 95, 30)), 4 * MIB, True),  # insufficient individual gain
        (PAIR, 4 * MIB, False),  # incomplete baseline
        (replace(PAIR, alpha=0), 4 * MIB, True),
        (replace(MEASURED, alpha=1), 6 * MIB, True),  # nonempty despite competing discounts
    ],
)
def test_no_optional_batch(exp, limit, completed):
    baseline = exp.greedy(limit, soft=False)
    load = Mock(side_effect=AssertionError("unnecessary metadata"))
    assert exp.fallback(limit, baseline, completed=completed, load=load) == baseline
    load.assert_not_called()


@pytest.mark.parametrize("sizes", [None, (), (MIB,), (0, MIB), (MIB, 3 * MIB), (True, MIB), PAIR.charges])
def test_unavailable_invalid_or_undiscounted(sizes):
    load = Mock(return_value=sizes)
    assert PAIR.fallback(4 * MIB, 0, completed=True, load=load) == 0
    load.assert_called_once_with()


def test_one_batch_per_analysis_and_stable_tie_order():
    assert PAIR.greedy(4 * MIB, soft=False) == 0
    load = Mock(side_effect=[PAIR.expected, (2 * MIB, MIB), PAIR.expected])
    assert PAIR.fallback(2 * MIB, 0, completed=True, load=load) == 1
    assert PAIR.fallback(2 * MIB, 0, completed=True, load=load) == 2
    assert PAIR.fallback(4 * MIB, 0, completed=True, load=load) == 3
    assert load.call_count == 3
    assert PAIR.charges == (2 * MIB, 2 * MIB)


@pytest.mark.parametrize("stop", [0, 1, 2, 3])
def test_deadline_discards_partial_search(stop):
    load = Mock(return_value=PAIR.expected)
    expired = Mock()
    expired.side_effect = lambda: expired.call_count > stop
    assert PAIR.fallback(4 * MIB, 0, completed=True, load=load, expired=expired) == 0
    assert load.call_count == int(stop > 0)


@pytest.mark.parametrize("error", [asyncio.CancelledError, PermissionError])
def test_cancellation_and_safety_errors_propagate(error):
    with pytest.raises(error):
        PAIR.fallback(4 * MIB, 0, completed=True, load=Mock(side_effect=error))
