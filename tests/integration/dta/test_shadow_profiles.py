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
    ("nullable", 51001, "CASE WHEN i % 5 <> 0 THEN i % 43 END AS a", "uncertain"),
    ("mostly_null", 49009, "CASE WHEN i % 10 = 0 THEN i % 43 END AS a", "uncertain"),
    ("missing", 35003, "i % 47 AS a", "missing"),
    ("stale", 23003, "i % 47 AS a", "layout"),
    ("override", 69001, "i AS a", "uncertain"),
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


async def decisions(owner, case, keys, sizes, record):
    """Isolate the default candidate after physical teardown. Never inject shadow bytes."""
    estimate, shadow, physical = sizes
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
    assert candidate.estimated_size_bytes == estimate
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
    for label, size in zip(("production", "shadow", "physical"), sizes):
        record(prefix + label + "_alpha", math.log(base / indexed) / math.log1p(size / storage))
    advisor.budget_mb = -1
    record(prefix + "default_selected", int(await advisor.selected(workload, base, candidate)))
    advisor.pareto_alpha = 0.0
    for mib in boundaries(physical):
        advisor.budget_mb = mib
        chosen = await advisor.selected(workload, base, candidate)
        limit = mib * MIB
        assert bool(chosen) == (eligible and estimate <= limit)
        record(f"{prefix}{mib}mib_selected", int(bool(chosen)))
        record(f"{prefix}{mib}mib_shadow_selected", int(eligible and shadow <= limit))


async def measure(owner, keys, metadata, enabled):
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
        baseline = result[0].cells["bytes"]
    finally:
        await admin.execute("SELECT hypopg_reset()")
    shadow, reason = shadow_bytes(baseline, [metadata[k] for k in keys], deduplicate=enabled)
    assert 0 < shadow <= baseline
    if reason != "modeled":
        assert shadow == baseline
    await owner.execute_query(ddl + (" WITH (deduplicate_items=on)" if enabled else " WITH (deduplicate_items=off)"))
    try:
        physical = await owner.execute_query("SELECT pg_relation_size('public.shadow_idx') AS bytes")
        assert physical and physical[0].cells["bytes"] > 0
        return (baseline, shadow, physical[0].cells["bytes"]), reason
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
            for field in ("reltuples", "n_distinct", "avg_width", "null_frac", "relpages", "heap_bytes"):
                if col[field] is not None:
                    record(f"{key}_{field}", col[field])
        keys = tuple(sorted(metadata))
        assert keys == (("a", "b") if case in ("pair", "joint", "cumulative") else ("a",))
        targets = [(key,) for key in keys] if case == "cumulative" else [keys]
        for enabled in (True, False):
            mode = "on" if enabled else "off"
            totals = [0, 0, 0]
            for target in targets:
                sizes, reason = await measure(owner, target, metadata, enabled)
                if enabled:
                    await decisions(owner, case, target, sizes, record)
                    # Validation only: never pass exact cardinality to the estimator.
                    columns = ", ".join(target)
                    oracle = await owner.execute_query(f"SELECT count(DISTINCT ({columns})) AS ndv FROM public.shadow_probe")
                    assert oracle
                    record("exact_" + "".join(target), oracle[0].cells["ndv"])
                tag = mode + "_" + "".join(target)
                record(f"{tag}_reason_{reason}", 1)
                if not enabled or expected:
                    assert reason == (expected if enabled else "unsupported")
                for metric, value in budget_metrics(*sizes).items():
                    record(f"{tag}_{metric}", value)
                for i, size in enumerate(sizes):
                    totals[i] += size
            if len(targets) > 1:
                for metric, value in budget_metrics(*totals).items():
                    record(f"{mode}_combined_{metric}", value)
    finally:
        await admin.execute("DROP TABLE public.shadow_probe")
