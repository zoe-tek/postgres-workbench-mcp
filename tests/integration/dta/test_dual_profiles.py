"""Bounded configuration benchmarks on the disposable HypoPG fixture only."""

import math
from contextlib import AsyncExitStack
from time import perf_counter_ns

import psycopg
import pytest
from dual_accounting import Competition
from dual_accounting import total
from pglast import parse_sql
from pglast.ast import SelectStmt
from shadow_storage import METADATA
from shadow_storage import MIB
from shadow_storage import shadow_bytes

from postgres_mcp.index.dta_calc import DatabaseTuningAdvisor
from postgres_mcp.sql import SafeSqlDriver
from postgres_mcp.sql import SqlDriver

# Fixed fixture SQL. Select metadata for both tables in one restricted call.
BATCH = METADATA.replace("SELECT a.attname", "SELECT c.relname, a.attname").replace(
    "c.relname = 'shadow_probe'", "c.relname IN ('dual_probe', 'dual_other')"
)
PAIR = "i % 127 AS a, (i % 421)::bigint AS b"
WIDE = "lpad((i % 617)::text, 64, '0')::varchar(64) COLLATE \"C\" AS a, i % 251 AS b"
CASES = {
    "equal": PAIR,
    "weighted": PAIR,
    "wide": WIDE,
    "trap": WIDE + ", i % 179 AS c",
    "overlap": "i % 41 AS a, i % 137 AS b",
    "tie": "i % 997 AS a, i % 997 AS b",
    "mixed": "i % 173 AS a, CASE WHEN i % 4 <> 0 THEN i % 139 END AS b",
    "tables": "i % 127 AS a",
    "stale": PAIR,
    "override": "i AS a, i % 139 AS b",
}


def queries(case):
    value = "'" + "0" * 63 + "1'" if case in ("wide", "trap") else "1"
    first = f"SELECT * FROM dual_probe WHERE a = {value}"
    other = "dual_other" if case == "tables" else "dual_probe"
    second = f"SELECT * FROM {other} WHERE b = 1"
    if case == "overlap":
        return [(first, 1), (first + " AND b = 1", 3)]
    if case == "trap":
        return [(first, 4), (second, 3), ("SELECT * FROM dual_probe WHERE c = 1", 3)]
    return [(first, 8 if case == "weighted" else 1), (second, 1)]


class Probe(DatabaseTuningAdvisor):
    async def freeze(self, workload, candidates, expected):
        tables = sorted({c.table for c in candidates})
        base = sum([await self._get_table_size(t) for t in tables])
        costs = []
        for mask in range(1 << len(candidates)):
            indexes = frozenset(c.index_definition for i, c in enumerate(candidates) if mask & (1 << i))
            costs.append(await self._evaluate_configuration_cost(workload, indexes))
        charges = tuple(c.estimated_size_bytes for c in candidates)
        return Competition(base, tuple(costs), charges, tuple(expected), self.pareto_alpha, self.min_time_improvement)

    async def verify(self, workload, candidates, experiment, mib):
        self.budget_mb = mib
        limit = mib * MIB
        selected, cost = await self._enumerate_greedy(workload, set(), experiment.costs[0], set(candidates))
        ids = {c.index_definition: i for i, c in enumerate(candidates)}
        actual = sum(1 << ids[c.index_definition] for c in selected)
        assert actual == experiment.greedy(limit, soft=False)
        assert cost == pytest.approx(experiment.costs[actual])
        split = experiment.greedy(limit, soft=True)
        # All policies share the frozen measurements; the production probe has no timeout.
        fallback = experiment.fallback(limit, actual, completed=True, load=lambda: experiment.expected)
        assert fallback == (actual or split)
        assert experiment.costs[fallback] <= cost
        for mask in {actual, split, fallback}:
            group = {c for i, c in enumerate(candidates) if mask & (1 << i)}
            formatted = await self._format_recommendations(workload, (group, experiment.costs[mask]))
            assert {r.definition for r in formatted} == {c.definition for c in group}
            assert sum(r.estimated_size_bytes for r in formatted) == total(mask, experiment.charges) <= limit
        return actual


async def setup_tables(admin, stack, case):
    tables = {"dual_probe": CASES[case]}
    if case == "tables":
        tables["dual_other"] = "(i % 421)::bigint AS b"
    for table, projection in tables.items():
        rows = 23003 if case == "stale" else 47003 if case == "trap" else 93001
        await admin.execute(f"CREATE TABLE public.{table} WITH (autovacuum_enabled=false) AS SELECT {projection} FROM generate_series(1,{rows}) g(i)")
        stack.push_async_callback(admin.execute, f"DROP TABLE public.{table}")
        if case == "override":
            await admin.execute("ALTER TABLE public.dual_probe ALTER COLUMN a SET (n_distinct=17)")
        await admin.execute(f"ANALYZE public.{table}")
        if case == "stale":
            await admin.execute("INSERT INTO public.dual_probe SELECT i,i FROM generate_series(100001,180000) g(i)")
        await admin.execute(f"GRANT SELECT ON public.{table} TO dual_reader")


async def metadata(uri, record):
    async with await psycopg.AsyncConnection.connect(uri, autocommit=True) as reader:
        await reader.execute("SET ROLE dual_reader")
        restricted = SafeSqlDriver(SqlDriver(reader))
        identity = await restricted.execute_query("SELECT current_user AS who, current_setting('transaction_read_only') AS ro")
        assert identity and identity[0].cells == {"who": "dual_reader", "ro": "on"}
        start = perf_counter_ns()
        rows = await restricted.execute_query(BATCH)
        record("metadata_ns", perf_counter_ns() - start)
        assert rows
        stats = {(r.cells["relname"], r.cells["attname"]): r.cells for r in rows}
        assert len(rows) == len(stats)
        record("metadata_rows", len(rows))
        return stats


async def physical_bytes(admin, candidate):
    # Only use the fixed fixture identities validated below, never arbitrary DDL.
    columns = ", ".join(candidate.columns)
    await admin.execute(f"CREATE INDEX dual_idx ON public.{candidate.table} ({columns}) WITH (deduplicate_items=on)")
    try:
        cursor = await admin.execute("SELECT pg_relation_size('public.dual_idx')")
        row = await cursor.fetchone()
        assert row and row[0] > 0
        return row[0]
    finally:
        await admin.execute("DROP INDEX public.dual_idx")


@pytest.mark.asyncio
@pytest.mark.parametrize("case", list(CASES))
async def test_competing_candidates(test_postgres_connection_string, record_testsuite_property, case):
    uri, _ = test_postgres_connection_string

    def record(metric, value):
        assert math.isfinite(value)
        record_testsuite_property(f"dta_dual_{case}_{metric}", value)

    async with await psycopg.AsyncConnection.connect(uri, autocommit=True) as admin, AsyncExitStack() as stack:
        await admin.execute("CREATE EXTENSION IF NOT EXISTS hypopg")
        await admin.execute("CREATE ROLE dual_reader NOLOGIN")
        stack.push_async_callback(admin.execute, "DROP ROLE dual_reader")
        await setup_tables(admin, stack, case)
        stats = await metadata(uri, record)
        advisor = Probe(sql_driver=SqlDriver(admin), max_runtime_seconds=0, max_index_width=2 if case == "overlap" else 1)
        workload = []
        for query, weight in queries(case):
            stmt = parse_sql(query)[0].stmt
            assert isinstance(stmt, SelectStmt)
            workload.append((query, stmt, float(weight)))
        candidates = sorted(await advisor.generate_candidates(workload, set()), key=lambda c: c.definition)
        wanted: set[tuple[str, tuple[str, ...]]] = {("dual_probe", ("a",)), ("dual_other" if case == "tables" else "dual_probe", ("b",))}
        if case == "trap":
            wanted.add(("dual_probe", ("c",)))
        if case == "overlap":
            wanted.add(("dual_probe", ("a", "b")))
        assert len(candidates) == len(wanted) and {(c.table, c.columns) for c in candidates} == wanted
        expected = []
        for i, c in enumerate(candidates):
            assert c.using == "btree"
            size, reason = shadow_bytes(c.estimated_size_bytes, [stats[c.table, k] for k in c.columns], deduplicate=True)
            if len(c.columns) > 1 or case == "stale" or (case, c.columns) in {("override", ("a",)), ("mixed", ("b",))}:
                assert size == c.estimated_size_bytes and reason != "modeled"
            else:
                assert reason == "modeled" and size < c.estimated_size_bytes
            record(f"bit{i}_{c.table}_{''.join(c.columns)}_{reason}", 1)
            expected.append(size)
        exp = await advisor.freeze(workload, candidates, expected)
        record("base", exp.base)
        for mask, cost in enumerate(exp.costs):
            record(f"subset{mask}_cost", cost)
        budgets = (1, 2, 3, 4, 5, 6, 8, 12)
        decisions = {}
        for mib in budgets:
            record(f"mib{mib}_production", await advisor.verify(workload, candidates, exp, mib))
            decisions[mib] = exp.choices(mib * MIB)
        await admin.execute("SELECT hypopg_reset()")
        physical = tuple([await physical_bytes(admin, c) for c in candidates])
        for i, actual in enumerate(physical):
            record(f"bit{i}_physical", actual)
            record(f"bit{i}_charge", exp.charges[i])
            record(f"bit{i}_expected", exp.expected[i])
        for mib in budgets:
            for name, value in exp.compare(mib * MIB, physical, decisions[mib]).items():
                record(f"mib{mib}_{name}", value)
