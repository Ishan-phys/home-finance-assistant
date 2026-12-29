"""The MCP server over HTTP, reached through Tailscale. A caller needs the token in MCP_TOKEN and
a host name this server answers to; browser pages are refused outright."""

from __future__ import annotations

import hmac
from collections.abc import Callable, Sequence
from datetime import date

from cfo.core.dates import today_ist
from cfo.ledger.repositories.db import Database
from cfo.mcp.server import build_server
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from mcp.server.transport_security import TransportSecuritySettings

LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
MIN_TOKEN_LENGTH = 32


class TokenGate:
    """Lets a request through only with `Authorization: Bearer <MCP_TOKEN>`. With no usable
    token configured, nothing gets through."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app, self.token = app, token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # no websockets here
        if scope["path"] == "/health":
            await JSONResponse({"status": "ok"})(scope, receive, send)
            return
        if len(self.token) < MIN_TOKEN_LENGTH:
            message = f"MCP_TOKEN in .env must be at least {MIN_TOKEN_LENGTH} characters"
            await JSONResponse({"error": message}, status_code=503)(scope, receive, send)
            return
        sent = dict(scope["headers"]).get(b"authorization", b"")
        if not hmac.compare_digest(sent, f"Bearer {self.token}".encode()):
            await JSONResponse({"error": "not allowed"}, status_code=401)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def create_app(
    db: Database,
    *,
    token: str,
    allowed_hosts: Sequence[str],
    clock: Callable[[], date] = today_ist,
) -> ASGIApp:
    hosts = [h for name in (*LOCAL_HOSTS, *allowed_hosts) for h in (name, f"{name}:*")]
    app = build_server(db, clock).streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=[]),
    )
    return TokenGate(app, token)
