"""HTTP authentication shared by the SSE and Streamable HTTP transports."""

import hmac
import json
import re
from pathlib import Path

import jwt
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend
from mcp.server.auth.middleware.bearer_auth import RequireAuthMiddleware
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.routes import build_resource_metadata_url
from mcp.server.auth.routes import create_protected_resource_routes
from mcp.server.transport_security import TransportSecurityMiddleware
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl
from pydantic import BaseModel
from pydantic import ConfigDict
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Router
from starlette.types import ASGIApp
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send


class OAuthConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", url_preserve_empty_path=True)
    issuer: AnyHttpUrl
    resource: AnyHttpUrl
    jwks_file: Path
    required_scope: str = "postgres-mcp"


class HttpAuth:
    def __init__(self, token_file: str | None, oauth_file: str | None):
        self.secret = b""
        self.config = None
        self.keys: dict[str, jwt.PyJWK] = {}
        if token_file:
            self.secret = Path(token_file).read_bytes().rstrip(b"\r\n")
            if not re.fullmatch(rb"[A-Za-z0-9._~+/-]{32,}=*", self.secret):
                raise ValueError("Invalid bearer token")
        elif oauth_file:
            config = OAuthConfig.model_validate_json(Path(oauth_file).read_bytes())
            for url in (config.issuer, config.resource):
                if url.scheme != "https" or url.username or url.password or url.query or url.fragment:
                    raise ValueError("Expected HTTPS URL")
            if not re.fullmatch(r"[\w.:-]+", config.required_scope, re.ASCII):
                raise ValueError("Invalid scope")
            data = json.loads((Path(oauth_file).parent / config.jwks_file).read_bytes())
            for key in data["keys"]:
                if key.get("kty") != "RSA" or key.get("use", "sig") != "sig" or key.get("alg", "RS256") != "RS256":
                    continue
                kid = key["kid"]
                if not isinstance(kid, str) or not kid or kid in self.keys or "d" in key or "verify" not in key.get("key_ops", ["verify"]):
                    raise ValueError("Invalid verification key")
                self.keys[kid] = jwt.PyJWK(key, algorithm="RS256")
            if not self.keys:
                raise ValueError("No signing keys")
            self.config = config
        else:
            raise ValueError("Missing authentication file")

    async def verify_token(self, token: str) -> AccessToken | None:
        if not self.config:
            if hmac.compare_digest(token.encode(), self.secret):
                return AccessToken(token=token, client_id="shared", scopes=[])
            return None
        try:
            header = jwt.get_unverified_header(token)
            if header.get("typ", "").lower() not in ("at+jwt", "application/at+jwt"):
                return None
            claims = jwt.decode(
                token,
                self.keys[header["kid"]],
                algorithms=["RS256"],
                issuer=str(self.config.issuer),
                audience=str(self.config.resource),
                options={"require": ["exp", "iat", "sub", "client_id", "iss", "aud", "jti"]},
            )
            if not all(isinstance(claims[k], str) and claims[k] for k in ("sub", "client_id", "jti")):
                return None
            return AccessToken(
                token=token,
                client_id=claims["client_id"],
                subject=claims["sub"],
                claims=claims,
                expires_at=claims["exp"],
                resource=str(self.config.resource),
                scopes=claims.get("scope", "").split(),
            )
        except (jwt.PyJWTError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
            return None

    def protect(self, app: ASGIApp, settings: TransportSecuritySettings) -> ASGIApp:
        security = TransportSecurityMiddleware(settings)
        routes = []
        scopes = []
        metadata = None
        if self.config:
            scopes = [self.config.required_scope]
            metadata = build_resource_metadata_url(self.config.resource)
            routes = create_protected_resource_routes(self.config.resource, [self.config.issuer], scopes)
        required = RequireAuthMiddleware(app, scopes, metadata, scopes_supported=scopes or None)
        protected = AuthenticationMiddleware(AuthContextMiddleware(required), backend=BearerAuthBackend(self))
        router = Router(routes=routes, default=protected, redirect_slashes=False)

        async def dispatch(scope: Scope, receive: Receive, send: Send) -> None:
            # The SDK owns lifespan startup and shutdown of its session manager.
            if scope["type"] == "lifespan":
                await app(scope, receive, send)
                return
            # Apply the same Host and Origin checks to public metadata and challenges.
            request = Request(scope)
            error = await security.validate_request(request)
            if error is not None:
                await error(scope, receive, send)
                return
            if len(request.headers.getlist("authorization")) > 1:
                await Response(status_code=400)(scope, receive, send)
                return
            await router(scope, receive, send)

        return dispatch
