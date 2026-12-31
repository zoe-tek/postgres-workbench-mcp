from unittest.mock import AsyncMock
from unittest.mock import Mock

import pytest
from shadow_storage import JOINT
from shadow_storage import METADATA
from shadow_storage import MIB
from shadow_storage import budget_metrics
from shadow_storage import shadow_bytes

from postgres_mcp.sql import SafeSqlDriver

INT = dict(
    reltuples=60000,
    relpages=500,
    heap_bytes=500 * 8192,
    block_size=8192,
    n_distinct=200,
    avg_width=4,
    attoptions=None,
    null_frac=0,
    atttypid=23,
    ndv_override=False,
    zero_nulls=True,
)


def test_replay_and_gates():
    baseline = 1392640
    assert shadow_bytes(baseline, [INT], deduplicate=True) == (499712, "modeled")
    assert shadow_bytes(baseline, [dict(INT, n_distinct=-200 / 60000)], deduplicate=True) == (499712, "modeled")
    assert shadow_bytes(baseline, [INT], deduplicate=False) == (baseline, "unsupported")
    assert shadow_bytes(baseline, [INT, INT], deduplicate=True) == (baseline, "unsupported")
    assert shadow_bytes(8192, [INT], deduplicate=True)[0] == 8192
    with pytest.raises(ValueError, match="baseline"):
        shadow_bytes(0, [INT], deduplicate=True)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"reltuples": -1}, "missing"),
        ({"n_distinct": None}, "missing"),
        ({"n_distinct": float("nan")}, "missing"),
        ({"avg_width": 0}, "missing"),
        ({"relpages": 499}, "layout"),
        ({"block_size": 16384}, "layout"),
        ({"n_distinct": -1}, "cardinality"),
        ({"n_distinct": 15000}, "cardinality"),
        ({"null_frac": 0.01, "zero_nulls": False}, "nulls"),
        ({"zero_nulls": None}, "unknown_nulls"),
        ({"ndv_override": "false"}, "unknown_options"),
        ({"attoptions": ["n_distinct=1"], "ndv_override": True}, "override"),
        ({"attoptions": "{n_distinct_inherited=-0.1}", "ndv_override": True}, "override"),
        ({"atttypid": 1700}, "unsupported"),
        ({"atttypid": 1043, "collisdeterministic": False}, "unsupported"),
        ({"atttypid": 1043, "collisdeterministic": True, "atttypmod": -1}, "unsupported"),
    ],
)
def test_no_discount(change, reason):
    assert shadow_bytes(MIB, [INT | change], deduplicate=True) == (MIB, reason)


@pytest.mark.parametrize("options", [None, [], "{}", ["other=1"]])
@pytest.mark.parametrize("fraction", [0.0, "0.0"])
def test_server_flags_not_driver_representation(options, fraction):
    col = dict(INT, attoptions=options, null_frac=fraction)
    assert shadow_bytes(MIB, [col], deduplicate=True) == (499712, "modeled")


def test_utf8_character_bound():
    text = dict(INT, atttypid=1043, collisdeterministic=True, atttypmod=68)
    size, reason = shadow_bytes(6 * MIB, [text], deduplicate=True)
    assert reason == "modeled" and 584 * 1024 < size < 6 * MIB


def test_invisible_staleness_is_not_a_safety_bound():
    # Same page count, wrong NDV, and no explicit override: the metadata
    # cannot distinguish these inputs from a genuinely repetitive column.
    baseline = 1360 * 1024
    estimate, _ = shadow_bytes(baseline, [INT], deduplicate=True)
    metrics = budget_metrics(baseline, estimate, 1328 * 1024)
    assert metrics["under_bytes"] == 840 * 1024
    assert metrics["1mib_new_overrun"] == 1


def test_boundary_classification():
    assert budget_metrics(MIB + 1, MIB, MIB)["1mib_recovered"] == 1
    assert budget_metrics(MIB + 1, MIB + 1, MIB)["1mib_missed"] == 1
    assert budget_metrics(MIB + 1, MIB, MIB + 1)["1mib_new_overrun"] == 1
    existing = budget_metrics(MIB, MIB, MIB + 1)
    assert existing["1mib_overrun"] == 1 and existing["1mib_new_overrun"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("query", [METADATA, JOINT, "SELECT current_user AS who, current_setting('transaction_read_only') AS ro"])
async def test_restricted_metadata(query):
    driver = Mock(execute_query=AsyncMock(return_value=[]))
    assert await SafeSqlDriver(driver).execute_query(query) == []
    assert driver.execute_query.await_args.kwargs["force_readonly"] is True
