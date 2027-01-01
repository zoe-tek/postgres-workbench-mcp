import asyncio
import shutil

import psycopg
import pytest
from mcp import Client
from mcp import StdioServerParameters
from mcp.types import TextContent
from psycopg.rows import dict_row


@pytest.mark.asyncio
async def test_stdio_access_modes(test_postgres_connection_string):
    uri, _version = test_postgres_connection_string
    executable = shutil.which("postgres-mcp")
    assert executable is not None
    for mode in ("unrestricted", "restricted"):
        params = StdioServerParameters(
            command=executable, args=["--access-mode=unrestricted"] if mode == "unrestricted" else [], env={"DATABASE_URI": uri}
        )
        async with Client(params) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            annotations = tools["execute_sql"].annotations
            assert annotations is not None
            if mode == "unrestricted":
                assert annotations.destructive_hint is True
            else:
                assert annotations.read_only_hint is True

            query = await client.call_tool("execute_sql", {"sql": "SELECT 317 AS protocol_probe"})
            assert not query.is_error
            assert isinstance(query.content[0], TextContent)
            assert "317" in query.content[0].text

            table = f"stdio_probe_{mode}"
            write = await client.call_tool("execute_sql", {"sql": f"CREATE TABLE {table} (n integer)"})
            assert write.is_error == (mode == "restricted")
            listed = await client.call_tool("list_objects", {"schema_name": "public", "object_type": "table"})
            assert not listed.is_error
            assert isinstance(listed.content[0], TextContent)
            assert "stdio_probe_unrestricted" in listed.content[0].text
            assert "stdio_probe_restricted" not in listed.content[0].text


@pytest.mark.asyncio
async def test_restricted_session_recovers_and_preserves_values(test_postgres_connection_string):
    uri, _version = test_postgres_connection_string
    executable = shutil.which("postgres-mcp")
    assert executable is not None
    params = StdioServerParameters(command=executable, args=["--access-mode=restricted"], env={"DATABASE_URI": uri})
    async with Client(params) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        assert {
            "list_schemas",
            "list_objects",
            "get_object_details",
            "execute_sql",
            "explain_query",
            "analyze_workload_indexes",
            "analyze_query_indexes",
            "analyze_db_health",
            "get_top_queries",
        } <= tools
        for sql in ("CREATE TABLE rejected_probe (id integer)", "SELECT 1 / 0"):
            failed = await client.call_tool("execute_sql", {"sql": sql})
            assert failed.is_error
            query = "SELECT 'café 🐘' AS label, 9007199254740993::bigint AS exact_id, NULL::text AS missing"
            result = await client.call_tool("execute_sql", {"sql": query})
            assert not result.is_error
            assert isinstance(result.content[0], TextContent)
            text = result.content[0].text
            assert "café 🐘" in text
            assert "9007199254740993" in text
            assert "missing" in text and ("None" in text or "null" in text)
        listed = await client.call_tool("list_objects", {"schema_name": "public", "object_type": "table"})
        assert not listed.is_error
        assert isinstance(listed.content[0], TextContent)
        assert "rejected_probe" not in listed.content[0].text


@pytest.mark.asyncio
async def test_concurrent_sessions_keep_results_separate(test_postgres_connection_string):
    uri, _version = test_postgres_connection_string
    executable = shutil.which("postgres-mcp")
    assert executable is not None

    async def read_batch(marker: str, other: str):
        params = StdioServerParameters(command=executable, args=[], env={"DATABASE_URI": uri})
        async with Client(params) as client:
            sql = f"SELECT '{marker}' AS batch, n AS item FROM generate_series(1, 1000) AS n ORDER BY n"
            result = await client.call_tool("execute_sql", {"sql": sql})
            assert not result.is_error
            assert isinstance(result.content[0], TextContent)
            text = result.content[0].text
            assert text.count(marker) == 1000
            assert other not in text
            assert "1000" in text

    async with asyncio.timeout(45), asyncio.TaskGroup() as group:
        group.create_task(read_batch("batch_alpha", "batch_beta"))
        group.create_task(read_batch("batch_beta", "batch_alpha"))


@pytest.mark.asyncio
async def test_missing_extensions_do_not_break_session(test_postgres_connection_string):
    uri, _version = test_postgres_connection_string
    executable = shutil.which("postgres-mcp")
    assert executable is not None
    # Use a fresh database in this disposable container, not the extension-enabled fixture database.
    async with await psycopg.AsyncConnection.connect(uri, autocommit=True) as conn:
        await conn.execute("CREATE DATABASE without_stats TEMPLATE template0")
    empty_uri = uri.rsplit("/", 1)[0] + "/without_stats"
    params = StdioServerParameters(command=executable, args=[], env={"DATABASE_URI": empty_uri})
    async with Client(params) as client:
        for sort_by in ("resources", "mean_time", "total_time"):
            result = await client.call_tool("get_top_queries", {"sort_by": sort_by})
            assert isinstance(result.content[0], TextContent)
            assert "pg_stat_statements" in result.content[0].text
            assert "not currently installed" in result.content[0].text
            assert "database administrator" in result.content[0].text
        plan = await client.call_tool(
            "explain_query",
            {"sql": "SELECT relname FROM pg_class", "hypothetical_indexes": [{"table": "pg_class", "columns": ["relname"]}]},
        )
        assert isinstance(plan.content[0], TextContent)
        assert "hypopg" in plan.content[0].text.lower()
        assert "not currently installed" in plan.content[0].text
        assert "execute_query" not in plan.content[0].text
        check = await client.call_tool("execute_sql", {"sql": "SELECT 317 AS still_usable"})
        assert not check.is_error
        assert isinstance(check.content[0], TextContent)
        assert "317" in check.content[0].text


@pytest.mark.asyncio
async def test_restricted_stdio_preserves_postgres_types(test_postgres_connection_string):
    uri, _version = test_postgres_connection_string
    executable = shutil.which("postgres-mcp")
    assert executable is not None
    sql = """
        SELECT 12345678901234567890.012300::numeric AS amount,
               '01234567-89ab-cdef-0123-456789abcdef'::uuid AS identifier,
               '{"items": [true, null, "café"]}'::jsonb AS document,
               '{1,NULL,3}'::integer[] AS numbers, '{}'::integer[] AS empty_array,
               DATE '2024-02-29' AS leap_day, TIMESTAMPTZ '2024-02-29 23:59:59.123456+05:30' AS instant,
               INTERVAL '2 days 03:04:05' AS duration, '192.0.2.1'::inet AS address,
               FALSE AS flag, ''::text AS empty_text, NULL::text AS missing
    """
    # The RC renders a list of row dictionaries. Compare every value, including precision and nested NULLs.
    async with await psycopg.AsyncConnection.connect(uri) as conn, conn.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(sql)
        expected = await cursor.fetchall()
    assert len(expected) == 1
    params = StdioServerParameters(command=executable, args=["--access-mode=restricted"], env={"DATABASE_URI": uri})
    async with Client(params) as client:
        result = await client.call_tool("execute_sql", {"sql": sql})
        assert not result.is_error
        assert isinstance(result.content[0], TextContent)
        assert result.content[0].text == str(expected)
