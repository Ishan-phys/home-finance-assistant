"""What Claude Desktop can see and do, asked through a real MCP client."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Any

import pytest
from cfo.core.types import AccountRole, AccountType, Direction, Scope
from cfo.ingest.upload import upload_statement
from cfo.ledger.journal import recategorize
from cfo.ledger.repositories.accounts import AccountRepository, RedactionTermRepository
from cfo.ledger.repositories.db import Database
from cfo.ledger.repositories.people import PeopleRepository
from cfo.ledger.repositories.transactions import JournalRepository
from cfo.ledger.setup import AccountInput, CategoryInput, add_account, add_category
from cfo.mcp.server import build_server, read_only
from mcp import Client
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

TODAY = date(2026, 10, 3)

ACCOUNT_NAME = "Priya Regalia Savings"
INSTITUTION = "Acme Private Bank"
CATEGORY = "Maid Sunita salary"
PHONE = "9876543210"
FILE_NAME = "statement_50100123456789.csv"
PRIVATE = (ACCOUNT_NAME, INSTITUTION, CATEGORY, PHONE, FILE_NAME, "Zelda", "Voss", "okhdfc")

STATEMENT = (
    "Statement From : 01/09/2026 To : 30/09/2026\n"
    "Txn Date,Narration,Withdrawals,Deposits,Closing Balance\n"
    f'02/09/2026,UPI/{PHONE}/Rahul,500.00,,"99,500.00"\n'
    '03/09/2026,UPI/Swiggy/Order,250.00,,"99,250.00"\n'
    f"04/09/2026,UPI-ANITA SHARMA-anita.s@okhdfc-HDFC0001234-4012345678-Gift,100.00,,"
    '"99,150.00"\n'
).encode()


@pytest.fixture
def books(database: Database) -> Database:
    with database.transaction() as s:
        savings = add_account(
            s, AccountInput(AccountType.SAVINGS, INSTITUTION, ACCOUNT_NAME), TODAY, "hdfc_bank"
        )
        custom = add_category(s, CategoryInput(CATEGORY, Direction.OUT, "Monthly pay"))
    upload_statement(
        database, savings.id, FILE_NAME, STATEMENT, None, TODAY, scope=database.default_scope
    )
    with database.transaction() as s:
        dining = next(
            a
            for a in AccountRepository(s).list_all(AccountRole.CATEGORY)
            if a.path == "Expenses:Food:Dining"
        )
        for t in JournalRepository(s).list_all():
            if "Swiggy" in t.narration:
                recategorize(s, t.id, dining.id)
            elif "Rahul" in t.payee or "Rahul" in t.narration or "PERSON" in t.narration:
                recategorize(s, t.id, custom.id)
    return database


def call(database: Database, name: str, **arguments: Any) -> Any:
    async def run() -> Any:
        async with Client(build_server(database, clock=lambda: TODAY)) as client:
            result = await client.call_tool(name, arguments)
            assert not result.is_error, result.content
            return json.loads(result.content[0].text)

    return asyncio.run(run())


def listed(database: Database) -> tuple[Any, Any]:
    async def run() -> tuple[Any, Any]:
        async with Client(build_server(database, clock=lambda: TODAY)) as client:
            return (await client.list_tools()).tools, (await client.list_prompts()).prompts

    return asyncio.run(run())


def test_every_tool_is_marked_read_only_and_the_prompts_are_offered(database: Database) -> None:
    tools, prompts = listed(database)
    assert {t.name for t in tools} == {
        "list_people",
        "get_net_worth",
        "get_spending",
        "get_trend",
        "get_account_activity",
        "find_transactions",
        "get_recurring_payments",
        "get_leaks",
        "get_safe_to_spend",
        "get_inbox",
        "list_categories",
        "get_transactions",
        "list_statements",
        "get_statement",
    }
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)
    assert {p.name for p in prompts} == {"monthly_review", "find_leaks", "family_savings_plan"}


def test_no_private_string_reaches_claude_from_any_tool(books: Database) -> None:
    statement_id = call(books, "list_statements")["statements"][0]["statement_id"]
    calls: list[tuple[str, dict[str, Any]]] = [
        ("list_people", {}),
        ("get_net_worth", {}),
        ("get_spending", {"month": "2026-09"}),
        ("get_trend", {}),
        ("get_account_activity", {}),
        ("find_transactions", {"direction": "any"}),
        ("get_recurring_payments", {}),
        ("get_leaks", {}),
        ("get_safe_to_spend", {}),
        ("get_inbox", {}),
        ("list_categories", {}),
        ("get_transactions", {}),
        ("list_statements", {}),
        ("get_statement", {"statement_id": statement_id}),
    ]
    sent = json.dumps([call(books, name, **args) for name, args in calls])
    assert [p for p in PRIVATE if p.lower() in sent.lower()] == []


def test_a_statement_comes_back_whole_with_its_totals(books: Database) -> None:
    (entry,) = call(books, "list_statements")["statements"]
    assert (entry["period_start"], entry["period_end"], entry["rows"]) == (
        "2026-09-01",
        "2026-09-30",
        3,
    )
    assert entry["closing_balance"] == {"paise": 9_915_000, "formatted": "₹99,150.00"}
    assert entry["account"] == "Liquid_Account_1"
    got = call(books, "get_statement", statement_id=entry["statement_id"])
    assert got["total_rows"] == 3 and got["pages"] == 1
    assert [r["date"] for r in got["rows"]] == ["2026-09-02", "2026-09-03", "2026-09-04"]


def test_long_results_are_paged_and_say_so(
    books: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cfo.mcp.queries.PAGE_SIZE", 2)
    first = call(books, "get_transactions", month="2026-09")
    second = call(books, "get_transactions", month="2026-09", page=2)
    assert (first["total_rows"], first["pages"], len(first["rows"]), len(second["rows"])) == (
        3,
        2,
        2,
        1,
    )


def test_transactions_filter_by_category_using_the_alias_claude_was_given(books: Database) -> None:
    out = call(books, "list_categories")["spending"]
    custom = next(c["name"] for c in out if c["name"].startswith("Category_"))
    mine = call(books, "get_transactions", category=custom)
    assert mine["total_rows"] >= 1
    assert {r["category"] for r in mine["rows"]} == {custom}
    assert call(books, "get_transactions", category="Food")["total_rows"] == 1
    assert call(books, "get_transactions", search="swiggy")["total_rows"] == 1
    assert call(books, "get_transactions", account="Liquid_Account_1")["total_rows"] == 3


def test_the_chat_tools_accept_the_aliases_claude_was_given(books: Database) -> None:
    out = call(books, "list_categories")["spending"]
    custom = next(c["name"] for c in out if c["name"].startswith("Category_"))
    found = call(books, "find_transactions", category=custom, month="2026-09")["result"]
    assert found["count"] >= 1
    held = call(books, "find_transactions", account="Liquid_Account_1", month="2026-09")["result"]
    assert held["count"] == 3


def test_search_cannot_be_used_to_probe_for_a_hidden_word(books: Database) -> None:
    assert call(books, "get_transactions", search="Order")["total_rows"] == 1
    # a term the owner adds after the upload is still in the stored row, but not in what is sent
    with books.transaction() as s:
        RedactionTermRepository(s).replace(["Order"])
    assert call(books, "get_transactions", search="Order")["total_rows"] == 0


def test_family_view_adds_up_everyone_and_says_whose_row_it_is(books: Database) -> None:
    with books.transaction() as s:
        _, ledger = PeopleRepository(s).create("Omar Quill")
    other = Scope.of(ledger.id)
    with books.transaction(other) as s:
        account = add_account(
            s, AccountInput(AccountType.SAVINGS, "Acme Bank", "Omar Savings"), TODAY, "hdfc_bank"
        )
    upload_statement(books, account.id, "b.csv", STATEMENT, None, TODAY, scope=other)

    people = call(books, "list_people")["people"]
    assert [p["person"] for p in people] == ["Person_1", "Person_2"]
    assert "Omar" not in json.dumps(people)
    family = call(books, "get_transactions", person="family")
    assert family["total_rows"] == 6
    assert {r["person"] for r in family["rows"]} == {"Person_1", "Person_2"}
    assert call(books, "get_transactions", person="Person_2")["total_rows"] == 3
    assert len(call(books, "list_statements", person="family")["statements"]) == 2
    spent = call(books, "get_spending", person="family", month="2026-09")["result"]["spent"][
        "paise"
    ]
    one = call(books, "get_spending", person="Person_1", month="2026-09")["result"]["spent"][
        "paise"
    ]
    two = call(books, "get_spending", person="Person_2", month="2026-09")["result"]["spent"][
        "paise"
    ]
    assert spent == one + two


def test_with_two_people_a_tool_asks_which_one(books: Database) -> None:
    with books.transaction() as s:
        PeopleRepository(s).create("Omar Quill")
    assert "Person_1" in call(books, "get_spending")["error"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_spending", {"person": "Person_9"}),
        ("get_transactions", {"month": "September"}),
        ("get_transactions", {"page": 0}),
        ("get_transactions", {"category": "No such thing"}),
        ("get_transactions", {"account": "No such thing"}),
        ("get_statement", {"statement_id": "nonsense"}),
        ("get_trend", {"months": 0}),
    ],
)
def test_a_bad_argument_is_explained(books: Database, tool: str, arguments: dict[str, Any]) -> None:
    assert call(books, tool, **arguments)["error"]


def test_nothing_can_be_written_through_the_servers_database(migrated_url: str) -> None:
    db = read_only(Database(migrated_url))
    try:
        with pytest.raises(DBAPIError, match="read-only"):
            with db.transaction() as s:
                s.execute(text("DELETE FROM people"))
    finally:
        db.dispose()
