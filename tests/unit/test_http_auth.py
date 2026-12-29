import json
import secrets
import time
from unittest.mock import AsyncMock

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from starlette.responses import PlainTextResponse

from postgres_mcp import server
from postgres_mcp.allowed_hosts import host_check_settings
from postgres_mcp.http_auth import HttpAuth

ISSUER = "https://issuer.example"
RESOURCE = "https://db.example/mcp"


@pytest.mark.asyncio
async def test_oauth(tmp_path):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = json.loads(RSAAlgorithm.to_jwk(private.public_key()))
    key["kid"] = "one"
    (tmp_path / "keys.json").write_text(json.dumps({"keys": [key]}))
    path = tmp_path / "oauth.json"
    path.write_text(json.dumps({"issuer": ISSUER, "resource": RESOURCE, "jwks_file": "keys.json"}))
    auth = HttpAuth(None, str(path))
    app = auth.protect(PlainTextResponse("accepted"), host_check_settings(["db.example"]))
    now = int(time.time())
    claims = dict(iss=ISSUER, aud=RESOURCE, sub="operator", client_id="client", scope="postgres-mcp", iat=now, exp=now + 300, jti="id")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=RESOURCE) as client:
        response = await client.get(RESOURCE)
        assert response.status_code == 401
        metadata = "https://db.example/.well-known/oauth-protected-resource/mcp"
        assert metadata in response.headers["www-authenticate"]
        assert (await client.get(metadata, headers={"Host": "invalid.example"})).status_code == 421
        assert (await client.get(RESOURCE, headers={"Origin": "https://invalid.example"})).status_code == 403
        info = (await client.get(metadata)).json()
        assert info["resource"] == RESOURCE
        assert info["authorization_servers"] == [ISSUER]
        for changes, status in [
            ({}, 200),
            ({"aud": "elsewhere"}, 401),
            ({"iss": "elsewhere"}, 401),
            ({"exp": now - 1}, 401),
            ({"scope": "other"}, 403),
        ]:
            token = jwt.encode(claims | changes, private, algorithm="RS256", headers={"kid": "one", "typ": "at+jwt"})
            response = await client.post(RESOURCE, headers={"Authorization": f"Bearer {token}"})
            assert response.status_code == status
        assert await auth.verify_token(jwt.encode(claims, private, algorithm="RS256", headers={"kid": "one"})) is None
        assert await auth.verify_token("invalid") is None


@pytest.mark.asyncio
async def test_secret_file(tmp_path):
    path = tmp_path / "secret"
    secret = secrets.token_urlsafe(32)
    path.write_text(secret + "\n")
    auth = HttpAuth(str(path), None)
    assert await auth.verify_token(secret)
    assert await auth.verify_token("wrong") is None
    path.write_text("")
    with pytest.raises(ValueError):
        HttpAuth(str(path), None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "flags",
    [
        ["--auth-token-file=missing"],
        ["--transport=sse", "--oauth-config=missing"],
        ["--transport=streamable-http", "--auth-token-file=missing", "--oauth-config=missing"],
    ],
)
async def test_invalid_auth_exits_before_pool_connect(monkeypatch, flags):
    connect = AsyncMock()
    monkeypatch.setattr(server.db_connection, "pool_connect", connect)
    monkeypatch.setattr("sys.argv", ["postgres-mcp", *flags])
    with pytest.raises(SystemExit) as exc:
        await server.main()
    assert exc.value.code == 2
    connect.assert_not_awaited()
