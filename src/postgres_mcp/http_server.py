import asyncio
import logging
from types import FrameType

import uvicorn
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

logger = logging.getLogger(__name__)

DRAIN_SECONDS = 5


class DrainingServer(uvicorn.Server):
    """Give active MCP response streams time to deliver results before Uvicorn closes them."""

    def __init__(self, app: ASGIApp, host: str, port: int, log_level: str):
        self.app = app
        self.drain_deadline: float | None = None
        super().__init__(
            uvicorn.Config(self.admit_request, host=host, port=port, interface="asgi3", log_level=log_level, timeout_graceful_shutdown=3)
        )

    async def admit_request(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.drain_deadline is not None and scope["type"] == "http":
            request = Request(scope)
            # An existing session may need another protocol round trip to validate its result.
            existing_sse = scope["method"] == "POST" and scope["path"] == "/messages/" and "session_id" in request.query_params
            existing_http = scope["path"] == "/mcp" and "mcp-session-id" in request.headers
            if not (existing_sse or existing_http):
                await PlainTextResponse("Server shutting down", status_code=503)(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        if self.drain_deadline is None:
            self.drain_deadline = asyncio.get_running_loop().time() + DRAIN_SECONDS
            logger.info("Draining HTTP requests")
        else:
            self.should_exit = True

    async def on_tick(self, counter: int) -> bool:
        if self.drain_deadline is not None and (not self.server_state.tasks or asyncio.get_running_loop().time() >= self.drain_deadline):
            self.should_exit = True
        return await super().on_tick(counter)
