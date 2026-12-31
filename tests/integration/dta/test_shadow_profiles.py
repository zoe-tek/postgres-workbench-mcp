"""Independent physical controls for a test-only model. No DATABASE_URI input."""

import math

import psycopg
import pytest
from pglast import parse_sql
from pglast.ast import SelectStmt
from shadow_storage import JOINT
from shadow_storage import METADATA
from shadow_storage import MIB
from shadow_storage import boundaries
from shadow_storage import budget_metrics
from shadow_storage import shadow_bytes

from postgres_mcp.index.dta_calc import DatabaseTuningAdvisor
from postgres_mcp.sql import IndexDefinition
from postgres_mcp.sql import SafeSqlDriver
from postgres_mcp.sql import SqlDriver

# Fixed test SQL only. The model never sees the generator, exact count, or actual index bytes.
CASES = [
    ("prime", 47321, "i % 613 AS a", "modeled"),
    ("collation", 39019, "(i % 61)::text AS a", "unsupported"),
    ("large", 160003, "(i % 4093)::bigint AS a", "modeled"),
    ("mixed", 83009, "CASE WHEN i % 7 = 0 THEN i ELSE i % 37 END AS a", None),
    ("date", 71003, "DATE '2022-01-01' + (i % 887) AS a", "modeled"),
    ("unique", 71111, "i AS a", "cardinality"),
    ("utf8", 52003, "(repeat('界', i % 29) || (i % 29)::text)::varchar(40) COLLATE \"C\" AS a", "modeled"),
    ("wide", 41011, "(repeat('w', i % 200) || (i % 200)::text)::varchar(224) COLLATE \"C\" AS a", "unsupported"),
    ("nullable", 51001, "CASE WHEN i % 5 <> 0 THEN i % 43 END AS a", "nulls"),
    ("mostly_null", 49009, "CASE WHEN i % 10 = 0 THEN i % 43 END AS a", "nulls"),
    ("missing", 35003, "i % 47 AS a", "missing"),
    ("stale", 23003, "i % 47 AS a", "layout"),
    ("override", 69001, "i AS a", "override"),
    ("pair", 67003, "i % 31 AS a, i % 93 AS b", "unsupported"),
    ("joint", 67003, "i % 31 AS a, i % 93 AS b", "unsupported"),
    ("cumulative", 93001, "i % 127 AS a, (i % 421)::bigint AS b", "modeled"),
]


class ProbeAdvisor(DatabaseTuningAdvisor):
    """Expose the unmodified single-candidate search and its storage denominator."""

    async def selected(self, workload, base, candidate):
        chosen, _ = await self._enumerate_greedy(workload, set(), base, {candidate})
        return bool(chosen)

    async def storage(self, candidate):
        return await self._get_table_size(candidate.table)


async def decisions(owner, case, keys, record):
    """Capture real selections before any build can refresh relation statistics."""
    literal = {"date": "DATE '2022-01-02'", "utf8": "'界1'", "wide": "'w1'", "collation": "'1'"}.get(case, "1")
    predicate = " AND ".join(f"{key} = {literal}" for key in keys)
    query = f"SELECT * FROM shadow_probe WHERE {predicate}"
    stmt = parse_sql(query)[0].stmt
    assert isinstance(stmt, SelectStmt)
    workload = [(query, stmt, 1.0)]
    advisor = ProbeAdvisor(sql_driver=owner)
    advisor.max_runtime_seconds = 0
    candidates = [c for c in await advisor.generate_candidates(workload, set()) if c.columns == keys]
    prefix = "advisor_" + "".join(keys) + "_"
    record(prefix + "generated", int(bool(candidates)))
    if not candidates:
        assert case in ("wide", "collation")
        return
    (candidate,) = candidates
    record(prefix + "bytes", candidate.estimated_size_bytes)
    costs = []
    for indexes in (frozenset(), frozenset({IndexDefinition("shadow_probe", keys)})):
        plan = await advisor.get_explain_plan_with_indexes(query, indexes)
        cost = advisor.extract_cost_from_json_plan(plan)
        assert math.isfinite(cost) and cost > 0
        costs.append(cost)
    base, indexed = costs
    eligible = (base - indexed) / base >= advisor.min_time_improvement
    record(prefix + "eligible", int(eligible))
    record(prefix + "base_cost", base)
    record(prefix + "indexed_cost", indexed)
    storage = await advisor.storage(candidate)
    record(prefix + "storage", storage)
    advisor.budget_mb = -1
    record(prefix + "default_selected", int(await advisor.selected(workload, base, candidate)))
    advisor.pareto_alpha = 0.0
    # A fixed grid independent of the oracle. Require coverage after measuring.
    selections = {}
    for mib in range(1, 9):
        advisor.budget_mb = mib
        selections[mib] = await advisor.selected(workload, base, candidate)
        record(f"{prefix}{mib}mib_selected", int(selections[mib]))
    return candidate.estimated_size_bytes, eligible, math.log(base / indexed), storage, selections


async def hypothetical(owner, keys):
    # Use default hypothetical DDL as the unchanged baseline, even for the
    # dedup-off physical control. Reset on this same, dedicated connection.
    columns = ", ".join(keys)
    ddl = f"CREATE INDEX shadow_idx ON public.shadow_probe USING btree ({columns})"
    admin = owner.conn
    try:
        result = await SafeSqlDriver.execute_param_query(
            owner, "SELECT hypopg_reset(); SELECT hypopg_relation_size(indexrelid) AS bytes FROM hypopg_create_index({})", [ddl]
        )
        assert result and len(result) == 1
        return result[0].cells["bytes"]
    finally:
        await admin.execute("SELECT hypopg_reset()")


async def measure(owner, keys, enabled):
    admin = owner.conn
    columns = ", ".join(keys)
    ddl = f"CREATE INDEX shadow_idx ON public.shadow_probe USING btree ({columns})"
    await owner.execute_query(ddl + (" WITH (deduplicate_items=on)" if enabled else " WITH (deduplicate_items=off)"))
    try:
        physical = await owner.execute_query("SELECT pg_relation_size('public.shadow_idx') AS bytes")
        assert physical and physical[0].cells["bytes"] > 0
        return physical[0].cells["bytes"]
    finally:
        await admin.execute("DROP INDEX public.shadow_idx")


@pytest.mark.asyncio
@pytest.mark.parametrize(("case", "rows", "projection", "expected"), CASES, ids=[c[0] for c in CASES])
async def test_shadow_profiles(test_postgres_connection_string, record_testsuite_property, case, rows, projection, expected):
    uri, _ = test_postgres_connection_string

    def record(metric, value):
        record_testsuite_property(f"dta_shadow_{case}_{metric}", value)

    async with await psycopg.AsyncConnection.connect(uri, autocommit=True) as admin:
        owner = SqlDriver(admin)
        await owner.execute_query("CREATE EXTENSION IF NOT EXISTS hypopg")
        await owner.execute_query("CREATE ROLE shadow_reader NOLOGIN")
        icu = False
        try:
            if case == "collation":
                providers = await owner.execute_query("SELECT 1 FROM pg_catalog.pg_collation WHERE collprovider='i' LIMIT 1")
                if providers:
                    await admin.execute("CREATE COLLATION public.shadow_nd (provider=icu, locale='und', deterministic=false)")
                    icu = True
                    projection = "(i % 61)::varchar(12) COLLATE public.shadow_nd AS a"
                record("icu", int(icu))
            await run_profile(owner, uri, case, rows, projection, expected, record)
        finally:
            # SqlDriver discards its connection reference on a statement error.
            # Use the raw autocommit connection for cleanup even on that path.
            try:
                if icu:
                    await admin.execute("DROP COLLATION public.shadow_nd")
            finally:
                await admin.execute("DROP ROLE shadow_reader")


async def run_profile(owner, uri, case, rows, projection, expected, record):
    admin = owner.conn
    await owner.execute_query(
        f"""CREATE TABLE public.shadow_probe WITH (autovacuum_enabled=false) AS
            SELECT {projection} FROM generate_series(1, {rows}) AS g(i)"""
    )
    try:
        if case == "override":
            await owner.execute_query("ALTER TABLE public.shadow_probe ALTER COLUMN a SET (n_distinct=47)")
        if case == "joint":
            await owner.execute_query("CREATE STATISTICS shadow_joint (ndistinct) ON a,b FROM public.shadow_probe")
        if case != "missing":
            await owner.execute_query("ANALYZE public.shadow_probe")
        if case == "stale":
            await owner.execute_query("INSERT INTO public.shadow_probe SELECT generate_series(100001, 180000)")
        await owner.execute_query("GRANT SELECT ON public.shadow_probe TO shadow_reader")
        async with await psycopg.AsyncConnection.connect(uri, autocommit=True) as reader:
            await reader.execute("SET ROLE shadow_reader")
            restricted = SafeSqlDriver(SqlDriver(reader))
            identity = await restricted.execute_query("SELECT current_user AS who, current_setting('transaction_read_only') AS ro")
            assert identity and identity[0].cells == {"who": "shadow_reader", "ro": "on"}
            stats = await restricted.execute_query(METADATA)
            assert stats
            metadata = {r.cells["attname"]: r.cells for r in stats}
            if case in ("pair", "joint"):
                owner_joint = await owner.execute_query(JOINT)
                reader_joint = await restricted.execute_query(JOINT)
                assert bool(owner_joint and owner_joint[0].cells["available"]) == (case == "joint")
                record("joint_visible", int(bool(reader_joint and reader_joint[0].cells["available"])))
                assert not reader_joint

        for key, col in metadata.items():
            for field in ("reltuples", "n_distinct", "avg_width", "null_frac", "relpages", "heap_bytes", "option_count"):
                if col[field] is not None:
                    record(f"{key}_{field}", col[field])
            for field in ("options_null", "ndv_override", "zero_nulls", "collisdeterministic"):
                record(f"{key}_{field}", -1 if col[field] is None else int(col[field]))
            for field in ("attoptions", "null_frac", "ndv_override", "zero_nulls"):
                record(f"{key}_{field}_type_{type(col[field]).__name__}", 1)
            record(f"{key}_legacy_options_truthy", int(bool(col["attoptions"])))
            record(f"{key}_legacy_nonzero_fraction", int(col["null_frac"] != 0))
        keys = tuple(sorted(metadata))
        assert keys == (("a", "b") if case in ("pair", "joint", "cumulative") else ("a",))
        targets = [(key,) for key in keys] if case == "cumulative" else [keys]
        await benchmark(owner, case, targets, metadata, expected, record)
    finally:
        await admin.execute("DROP TABLE public.shadow_probe")


async def snapshot(owner, phase, record):
    rows = await owner.execute_query(METADATA)
    assert rows
    for row in rows:
        col = row.cells
        for field in ("reltuples", "relpages", "heap_bytes", "n_distinct", "avg_width", "null_frac"):
            if col[field] is not None:
                record(f"{phase}_{col['attname']}_{field}", col[field])


async def benchmark(owner, case, targets, metadata, expected, record):
    # Freeze every key (including the second cumulative candidate) before DDL.
    await snapshot(owner, "before", record)
    baselines = {key: await hypothetical(owner, key) for key in targets}
    plans = {key: await decisions(owner, case, key, record) for key in targets}
    await owner.execute_query("SELECT hypopg_reset()")
    modes = {"on": True, "off": False}
    estimates = {}
    for key in targets:
        for mode, enabled in modes.items():
            shadow, reason = shadow_bytes(baselines[key], [metadata[k] for k in key], deduplicate=enabled)
            estimates[mode, key] = shadow, reason
            record(f"{mode}_{''.join(key)}_reason_{reason}", 1)

    physical = {}
    for mode, enabled in modes.items():
        totals = [0, 0, 0]
        for key in targets:
            tag = mode + "_" + "".join(key)
            physical[mode, key] = await measure(owner, key, enabled)
            sizes = baselines[key], estimates[mode, key][0], physical[mode, key]
            for metric, value in budget_metrics(*sizes).items():
                record(f"{tag}_{metric}", value)
            for i, size in enumerate(sizes):
                totals[i] += size
            await snapshot(owner, "after_" + tag, record)
            record(f"after_{tag}_hypopg", await hypothetical(owner, key))
        if len(targets) > 1:
            for metric, value in budget_metrics(*totals).items():
                record(f"{mode}_combined_{metric}", value)

    # Exact counts and main-fork sizes are validation oracles only.
    for key in targets:
        columns = ", ".join(key)
        oracle = await owner.execute_query(f"SELECT count(DISTINCT ({columns})) AS ndv FROM public.shadow_probe")
        assert oracle
        record("exact_" + "".join(key), oracle[0].cells["ndv"])
        plan = plans[key]
        if plan is not None:
            estimate, eligible, benefit, storage, selections = plan
            prefix = "advisor_" + "".join(key) + "_"
            shadow = estimates["on", key][0]
            for label, size in (("production", estimate), ("shadow", shadow), ("physical", physical["on", key])):
                record(prefix + label + "_alpha", benefit / math.log1p(size / storage))
            for mib in selections:
                record(f"{prefix}{mib}mib_shadow_selected", int(eligible and shadow <= mib * MIB))

    # Preserve diagnostics for both controls even when same-state sizing or a gate fails.
    for key in targets:
        plan = plans[key]
        if plan is not None:
            estimate, eligible, _, _, selections = plan
            assert estimate == baselines[key]
            assert set(boundaries(physical["on", key])) <= selections.keys()
            for mib, chosen in selections.items():
                assert chosen == (eligible and estimate <= mib * MIB)
        for mode, enabled in modes.items():
            shadow, reason = estimates[mode, key]
            assert 0 < shadow <= baselines[key]
            if reason != "modeled":
                assert shadow == baselines[key]
            if not enabled or expected:
                assert reason == (expected if enabled else "unsupported")
