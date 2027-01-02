from unittest.mock import AsyncMock

import pytest
from pglast import parse_sql
from pglast.ast import IndexElem
from pglast.ast import IndexStmt
from pglast.ast import RangeVar

from postgres_mcp import server
from postgres_mcp.index.dta_calc import DatabaseTuningAdvisor
from postgres_mcp.sql import IndexDefinition


@pytest.mark.asyncio
@pytest.mark.parametrize("sql", ["", "-- comment", "SELECT (", "SELECT 1; SELECT 2", "SELECT 1\x00"])
async def test_invalid_analysis_inputs_rejected_before_connection(monkeypatch, sql):
    connect = AsyncMock()
    monkeypatch.setattr(server, "get_sql_driver", connect)
    explain = await server.explain_query(sql, False, [])
    advisor = await server.analyze_query_indexes(["SELECT 1", sql])
    for response in (explain, advisor):
        assert "exactly one" in response[0].text
    connect.assert_not_awaited()


@pytest.mark.asyncio
async def test_analysis_keeps_quoted_names_and_literal_case():
    sql = """SELECT "Event;Name" FROM "Audit"."Log Entries" WHERE "Event;Name" = 'User;Login';"""
    advisor = DatabaseTuningAdvisor(AsyncMock())
    workload = await advisor._validate_and_parse_workload([{"query": sql}])  # pyright: ignore[reportPrivateUsage]
    assert workload[0]["query"] == sql
    index = IndexDefinition('"Audit"."Log Entries"', ('"Event;Name"',))
    (parsed,) = parse_sql(index.definition)
    stmt = parsed.stmt
    assert isinstance(stmt, IndexStmt) and isinstance(stmt.relation, RangeVar)
    assert stmt.relation.schemaname == "Audit"
    assert stmt.relation.relname == "Log Entries"
    assert stmt.indexParams and isinstance(stmt.indexParams[0], IndexElem)
    assert stmt.indexParams[0].name == "Event;Name"
