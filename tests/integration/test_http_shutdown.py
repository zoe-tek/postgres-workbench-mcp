import asyncio
import json
import os
import secrets
import socket
import sys
import time

import httpx2
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent


@pytest.fixture(params=["shared", "oauth"])
def credentials(request, tmp_path, transport):
    if request.param == "shared":
        token = secrets.token_urlsafe(32)
        token_file = tmp_path / "token"
        token_file.write_text(token)
        return f"--auth-token-file={token_file}", token
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = json.loads(RSAAlgorithm.to_jwk(private.public_key()))
    key["kid"] = "one"
    (tmp_path / "keys.json").write_text(json.dumps({"keys": [key]}))
    config = tmp_path / "oauth.json"
    issuer = "https://issuer.example"
    resource = "https://db.example/" + ("sse" if transport == "sse" else "mcp")
    config.write_text(json.dumps({"issuer": issuer, "resource": resource, "jwks_file": "keys.json"}))
    now = int(time.time())
    claims = dict(iss=issuer, aud=resource, sub="operator", client_id="client", scope="postgres-mcp", iat=now, exp=now + 300, jti="id")
    token = jwt.encode(claims, private, algorithm="RS256", headers={"kid": "one", "typ": "at+jwt"})
    return f"--oauth-config={config}", token


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["sse", "streamable-http"])
async def test_http_shutdown_delivers_active_query(test_postgres_connection_string, transport, tmp_path, credentials):
    uri, _version = test_postgres_connection_string
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    url = f"http://127.0.0.1:{port}"
    sql = "SELECT 317 AS shutdown_probe FROM pg_sleep(2)"
    auth_flag, token = credentials
    headers = {"Authorization": f"Bearer {token}"}
    log_path = tmp_path / "server.log"
    with log_path.open("w") as log:
        server = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "from postgres_mcp import main; main()",
            auth_flag,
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
            async with httpx2.AsyncClient() as probe:
                path = "/messages/" if transport == "sse" else "/mcp"
                assert (await probe.post(url + path, json={})).status_code == 401
                invalid = secrets.token_urlsafe(32)
                denied = await probe.post(url + path, json={}, headers={"Authorization": f"Bearer {invalid}"})
                assert denied.status_code == 401
                assert invalid not in denied.text
                assert (await probe.get(url + ("/sse" if transport == "sse" else "/mcp"))).status_code == 401
            http = httpx2.AsyncClient(headers=headers)
            connection = sse_client(url + "/sse", headers=headers) if transport == "sse" else streamable_http_client(url + "/mcp", http_client=http)
            async with http, asyncio.timeout(12), connection as streams, ClientSession(streams[0], streams[1]) as client:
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
    assert token not in output
    assert invalid not in output
    assert "Closed database connections" in output
    assert "Traceback" not in output
