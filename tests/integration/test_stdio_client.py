import shutil

import pytest
from mcp import Client
from mcp import StdioServerParameters
from mcp.types import TextContent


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
