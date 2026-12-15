import asyncio
import os
import socket
import sys

import httpx2
import psycopg
import pytest
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["sse", "streamable-http"])
async def test_http_shutdown_delivers_active_query(test_postgres_connection_string, transport, tmp_path):
    uri, _version = test_postgres_connection_string
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    url = f"http://127.0.0.1:{port}"
    sql = "SELECT 317 AS shutdown_probe FROM pg_sleep(2)"
    log_path = tmp_path / "server.log"
    with log_path.open("w") as log:
        server = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "from postgres_mcp import main; main()",
            "--access-mode=unrestricted",
            f"--transport={transport}",
            f"--{transport}-host=127.0.0.1",
            f"--{transport}-port={port}",
            env={**os.environ, "DATABASE_URI": uri},
            stdout=log,
            stderr=log,
        )
        try:
            async with asyncio.timeout(15):
                while True:
                    try:
                        _, writer = await asyncio.open_connection("127.0.0.1", port)
                    except OSError:
                        assert server.returncode is None, log_path.read_text()
                        await asyncio.sleep(0.05)
                    else:
                        writer.close()
                        await writer.wait_closed()
                        break
            connection = sse_client(url + "/sse") if transport == "sse" else streamable_http_client(url + "/mcp")
            async with asyncio.timeout(12), connection as streams, ClientSession(streams[0], streams[1]) as client:
                await client.initialize()
                async with asyncio.TaskGroup() as group:
                    query = group.create_task(client.call_tool("execute_sql", {"sql": sql}))
                    async with await psycopg.AsyncConnection.connect(uri, autocommit=True) as monitor:
                        while True:
                            cursor = await monitor.execute(
                                "SELECT 1 FROM pg_stat_activity WHERE state='active' AND wait_event='PgSleep' AND query=%s", (sql,)
                            )
                            if await cursor.fetchone():
                                break
                            await asyncio.sleep(0.025)
                    server.terminate()
                    async with httpx2.AsyncClient() as probe:
                        response = await probe.post(url + "/mcp", json={})
                        assert response.status_code == 503
                result = query.result()
                assert not result.is_error
                assert isinstance(result.content[0], TextContent)
                assert "317" in result.content[0].text
            assert await asyncio.wait_for(server.wait(), 10) == 0
        finally:
            if server.returncode is None:
                server.kill()
                await server.wait()
    output = log_path.read_text()
    assert "Closed database connections" in output
    assert "Traceback" not in output
