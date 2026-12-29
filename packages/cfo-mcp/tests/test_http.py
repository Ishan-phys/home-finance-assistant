"""The network side: only a caller with the token, from a known host name, gets in."""

from __future__ import annotations

from typing import Any

import pytest
from cfo.ledger.repositories.db import Database
from cfo.mcp.app import create_app
from starlette.testclient import TestClient

TOKEN = "test-mcp-token-that-is-long-enough-0123456789"
HELLO = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}
ACCEPT = {"Accept": "application/json, text/event-stream"}


def post(
    database: Database,
    *,
    token: str = TOKEN,
    sent: str | None = TOKEN,
    host: str = "localhost:8200",
    extra: dict[str, str] | None = None,
) -> Any:
    app = create_app(database, token=token, allowed_hosts=("cfo.example.ts.net",))
    headers = ACCEPT | {"Host": host} | (extra or {})
    if sent is not None:
        headers["Authorization"] = f"Bearer {sent}"
    with TestClient(app) as client:
        return client.post("/mcp", json=HELLO, headers=headers)


@pytest.mark.parametrize(
    "host", ["localhost:8200", "cfo.example.ts.net", "cfo.example.ts.net:8443"]
)
def test_the_token_gets_in_under_a_known_host_name(database: Database, host: str) -> None:
    res = post(database, host=host)
    assert res.status_code == 200, res.text
    assert res.json()["result"]["serverInfo"]["name"] == "AI CFO"


@pytest.mark.parametrize("sent", [None, "", "wrong", TOKEN[:-1], "tökén"])
def test_without_the_right_token_nothing_is_served(database: Database, sent: str | None) -> None:
    headers: dict[str, Any] | None = None
    if sent:
        headers = {"Authorization": f"Bearer {sent}".encode()}
    assert post(database, sent=None, extra=headers).status_code == 401


@pytest.mark.parametrize("token", ["", "short"])
def test_a_missing_or_weak_token_locks_everyone_out(database: Database, token: str) -> None:
    res = post(database, token=token, sent=token)
    assert res.status_code == 503
    assert "MCP_TOKEN" in res.json()["error"]


def test_an_unknown_host_name_is_refused(database: Database) -> None:
    assert post(database, host="evil.example.com").status_code == 421


def test_a_browser_page_is_refused(database: Database) -> None:
    assert post(database, extra={"Origin": "https://evil.example.com"}).status_code == 403


def test_health_needs_no_token_and_tells_nothing(database: Database) -> None:
    app = create_app(database, token="", allowed_hosts=())
    with TestClient(app) as client:
        res = client.get("/health", headers={"Host": "localhost"})
    assert (res.status_code, res.json()) == (200, {"status": "ok"})
