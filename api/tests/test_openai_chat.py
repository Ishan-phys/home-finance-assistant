"""Chat with an OpenAI key: ADK's own adapter over the real OpenAI SDK, answered by a fake server.

ADK declares support for openai 2 and this app runs openai 3, so these tests go through the real
request and response code of both and would show a break after an upgrade."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx2
import pytest
from cfo.api.app import build_chat_model, create_app
from cfo.api.config import Settings
from cfo.api.sample import load_sample_into
from cfo.ledger.repositories.db import Database
from cfo.testing import SeedClient
from cfo.testing.api import person_client
from openai import AsyncOpenAI

TODAY = date(2026, 10, 3)
Reply = Callable[[dict[str, Any]], httpx2.Response]


def response(output: list[dict[str, Any]], **extra: Any) -> httpx2.Response:
    body = {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "gpt-5.5",
        "status": "completed",
        "output": output,
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }
    return httpx2.Response(200, json=body | extra)


def says(text: str) -> httpx2.Response:
    content = [{"type": "output_text", "text": text, "annotations": []}]
    return response(
        [
            {
                "type": "message",
                "id": "m1",
                "role": "assistant",
                "status": "completed",
                "content": content,
            }
        ]
    )


@pytest.fixture
def ask(database: Database, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    sent: list[dict[str, Any]] = []

    def run(reply: Reply) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        def handle(request: httpx2.Request) -> httpx2.Response:
            assert request.url == "https://api.openai.com/v1/responses"
            sent.append(json.loads(request.content))
            return reply(sent[-1])

        model = build_chat_model(Settings.from_env())
        transport = httpx2.MockTransport(handle)
        model.client = AsyncOpenAI(  # type: ignore[attr-defined]
            max_retries=0, http_client=httpx2.AsyncClient(transport=transport)
        )
        app = create_app(db=database, client=SeedClient(), clock=lambda: TODAY, chat_model=model)
        api = person_client(database, app)
        load_sample_into(database, database.default_scope, TODAY)
        r = api.post("/chat", json={"message": "How much can I safely spend?"})
        lines = [x for x in r.text.splitlines() if x.startswith("data: ")]
        return [json.loads(x[6:]) for x in lines], sent

    return run


def test_a_question_runs_a_tool_and_streams_the_reply(ask: Any) -> None:
    def reply(body: dict[str, Any]) -> httpx2.Response:
        results = [i for i in body["input"] if i.get("type") == "function_call_output"]
        if results:
            assert results[0]["call_id"] == "call_1"
            paid = json.loads(results[0]["output"])["amount"]["formatted"]
            return says(f"You can spend {paid}.")
        call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "status": "completed"}
        return response([call | {"name": "get_safe_to_spend", "arguments": "{}"}])

    events, sent = ask(reply)
    assert [e["type"] for e in events] == ["session", "tool", "text", "done"]
    assert events[1]["name"] == "get_safe_to_spend"
    assert "₹" in events[2]["text"]
    assert len(sent) == 2
    assert sent[0]["model"] == "gpt-5.5" and sent[0]["instructions"]
    assert "get_safe_to_spend" in {t["name"] for t in sent[0]["tools"]}


def test_openai_is_told_not_to_keep_the_conversation(ask: Any) -> None:
    _, sent = ask(lambda _: says("Hello."))
    assert sent and all(body["store"] is False for body in sent)


def test_a_refused_key_is_reported_without_details(ask: Any) -> None:
    error = {"error": {"message": "Incorrect API key provided: sk-test"}}
    events, _ = ask(lambda _: httpx2.Response(401, json=error))
    assert [e["type"] for e in events] == ["session", "error", "done"]
    assert "sk-test" not in json.dumps(events)


def test_a_failure_inside_a_good_reply_is_reported_too(ask: Any) -> None:
    error = {"code": "server_error", "message": "internal detail"}
    events, _ = ask(lambda _: response([], status="failed", error=error))
    assert [e["type"] for e in events] == ["session", "error", "done"]
    assert "internal detail" not in json.dumps(events)
