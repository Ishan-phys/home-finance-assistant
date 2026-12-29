"""What the MCP tools read. Everything returned here leaves the machine, so it is masked the same
way the in-app chat masks: account and custom category names become aliases, people become
Person_1, Person_2, and narrations lose names, handles and long numbers. Amounts stay as they are.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from cfo.agent.masking import build_masker
from cfo.agent.tools import build_tools
from cfo.core.dates import month_bounds, month_key
from cfo.core.ids import Id
from cfo.core.types import AccountRole, Scope, Transaction
from cfo.ledger import reports
from cfo.ledger.repositories.db import Database
from cfo.ledger.repositories.people import PeopleRepository
from cfo.redact.masker import Masker

Json = dict[str, Any]

FAMILY = "family"
PAGE_SIZE = 200


@dataclass(frozen=True, slots=True)
class Member:
    alias: str  # "Person_1": names are never sent
    scope: Scope


class Finance:
    def __init__(self, db: Database, clock: Callable[[], date]) -> None:
        self.db, self.clock = db, clock

    # who ------------------------------------------------------------------------------

    def _members(self) -> list[Member]:
        with self.db.transaction() as s:
            people = PeopleRepository(s).list_all()  # in the order they were added
        return [
            Member(f"Person_{n}", Scope.of(ledger.id)) for n, (_, ledger) in enumerate(people, 1)
        ]

    @staticmethod
    def _everyone(members: list[Member]) -> Scope:
        return Scope(frozenset(i for m in members for i in m.scope.ledger_ids))

    def _chosen(self, person: str | None) -> tuple[list[Member], Scope]:
        """The members asked for, and the one scope that covers them."""
        members = self._members()
        if not members:
            raise ValueError("nobody is set up in AI CFO yet")
        if person is None and len(members) > 1:
            names = ", ".join(m.alias for m in members)
            raise ValueError(f"say whose money: {names}, or {FAMILY} for everyone together")
        if person is None or person.lower() == FAMILY:
            return members, self._everyone(members)
        found = [m for m in members if m.alias.lower() == person.lower()]
        if not found:
            raise ValueError(f"unknown person {person}; call list_people")
        return found, found[0].scope

    def _masker(self) -> Masker:
        """Always built over everyone, so an alias means the same account in every view and every
        member's own redaction terms apply."""
        with self.db.transaction(self._everyone(self._members())) as s:
            return build_masker(s)

    def _data(self, scope: Scope) -> reports.Data:
        with self.db.transaction(scope) as s:
            return reports.load(s, self.clock())

    # the in-app chat's tools -----------------------------------------------------------

    def chat_tool(self, name: str, person: str | None, **arguments: Any) -> Json:
        """One of the chat's own tools. Claude asks for things by the aliases it was shown, so
        those are turned back into the ledger's names on the way in and masked again on the way
        out."""
        _, scope = self._chosen(person)
        masker = self._masker()
        tools = {t.__name__: t for t in build_tools(self.db, self.clock, scope)}
        real = {k: masker.unalias(v) if isinstance(v, str) else v for k, v in arguments.items()}
        return masker.payload(tools[name](**real))  # type: ignore[no-any-return]

    # people and categories -------------------------------------------------------------

    def people(self) -> Json:
        out = []
        for m in self._members():
            data = self._data(m.scope)
            months = sorted({month_key(t.date) for t in data.transactions if t.source == "import"})
            out.append(
                {
                    "person": m.alias,
                    "accounts": sum(a.role is AccountRole.REAL for a in data.accounts),
                    "first_month": months[0] if months else None,
                    "latest_month": months[-1] if months else None,
                }
            )
        return {"people": out, "family": f'pass person="{FAMILY}" to add everyone together'}

    def categories(self, person: str | None) -> Json:
        _, scope = self._chosen(person)
        data = self._data(scope)
        out: dict[str, dict[str, Json]] = {"out": {}, "in": {}}
        for a in sorted(data.accounts, key=lambda a: a.path):
            if a.role is AccountRole.CATEGORY and a.direction and a.active:
                out[a.direction.value][a.path] = {
                    "name": a.display_name,
                    "kind_of_money": a.heading.value,
                }
        return self._masker().payload(  # type: ignore[no-any-return]
            {"spending": list(out["out"].values()), "income": list(out["in"].values())}
        )

    # rows ------------------------------------------------------------------------------

    def _row(self, data: reports.Data, t: Transaction, masker: Masker) -> Json:
        full = reports.plain(reports.transaction_json(data, t))
        return masker.payload(  # type: ignore[no-any-return]
            {
                "date": full["date"],
                "payee": full["payee"],
                "description": full["narration"],
                "amount": full["amount"],
                "from": full["from"]["name"],
                "to": full["to"]["name"],
                "category": full["category"]["name"] if full["category"] else None,
            }
        )

    @staticmethod
    def _paged(rows: list[Json], page: int) -> Json:
        if page < 1:
            raise ValueError("page starts at 1")
        start = (page - 1) * PAGE_SIZE
        return {
            "total_rows": len(rows),
            "page": page,
            "pages": max(1, -(-len(rows) // PAGE_SIZE)),
            "rows": rows[start : start + PAGE_SIZE],
        }

    def transactions(
        self,
        person: str | None,
        month: str | None,
        category: str | None,
        account: str | None,
        search: str | None,
        page: int,
    ) -> Json:
        members, _ = self._chosen(person)
        bounds = month_bounds(month) if month else None
        masker = self._masker()
        found: list[tuple[date, str, Json]] = []
        known_category = known_account = False
        for m in members:
            data = self._data(m.scope)
            wanted: set[Id] | None = None
            held: set[Id] | None = None
            if category:
                key = category.casefold()
                wanted = {
                    a.id
                    for a in data.accounts
                    if a.role is not AccountRole.REAL
                    and (
                        masker.text(a.display_name).casefold() == key
                        or key in a.path.casefold().split(":")[1:]
                    )
                }
                known_category |= bool(wanted)
            if account:
                key = account.casefold()
                held = {
                    a.id
                    for a in data.accounts
                    if a.role is AccountRole.REAL and masker.text(a.display_name).casefold() == key
                }
                known_account |= bool(held)
            for t in data.transactions:
                touched = {p.account_id for p in t.postings}
                if bounds and not bounds[0] <= t.date <= bounds[1]:
                    continue
                if wanted is not None and not touched & wanted:
                    continue
                if held is not None and not touched & held:
                    continue
                if t.source == "system":
                    continue
                row = self._row(data, t, masker)
                # matched against what Claude sees, so a search cannot probe for a hidden name
                if (
                    search
                    and search.casefold() not in f"{row['payee']}\n{row['description']}".casefold()
                ):
                    continue
                if len(members) > 1:
                    row = {"person": m.alias} | row
                found.append((t.date, str(t.id), row))
        if category and not known_category:
            raise ValueError(f"unknown category {category}; call list_categories")
        if account and not known_account:
            raise ValueError(f"unknown account {account}; call get_net_worth for the accounts")
        found.sort(key=lambda f: f[:2], reverse=True)
        return self._paged([f[2] for f in found], page)

    # statements ------------------------------------------------------------------------

    def _statements(self, members: list[Member]) -> list[tuple[Member, reports.Data, Json]]:
        out = []
        for m in members:
            data = self._data(m.scope)
            out += [(m, data, st) for st in data.statements]
        return out

    def _statement_json(self, m: Member, data: reports.Data, st: Json, masker: Masker) -> Json:
        def optional(paise: int | None) -> Json | None:
            return None if paise is None else reports.money(paise)

        shown = masker.payload(
            {
                "person": m.alias,
                "account": data.name(st["account_id"]),
                "period_start": st["period_start"],
                "period_end": st["period_end"],
                "rows": st["rows_inserted"],
                "closing_balance": optional(st["closing_balance_paise"]),
                "balance_as_of": st["balance_as_of"],
                "amount_due": optional(st["amount_due_paise"]),
                "due_date": st["due_date"],
            }
        )
        # added after masking: an id has digit runs the masker would blank out. The file name is
        # left out, because banks put account numbers in it.
        return {"statement_id": str(st["id"]), **shown}

    def statements(self, person: str | None) -> Json:
        members, _ = self._chosen(person)
        masker = self._masker()
        rows = [self._statement_json(m, d, st, masker) for m, d, st in self._statements(members)]
        rows.sort(key=lambda r: r["period_end"] or "", reverse=True)
        return {"statements": rows}

    def statement(self, statement_id: str, page: int) -> Json:
        masker = self._masker()
        for m, data, st in self._statements(self._members()):
            if str(st["id"]) != statement_id:
                continue
            mine = sorted(
                (t for t in data.transactions if t.import_id == st["id"]),
                key=lambda t: (t.date, str(t.id)),
            )
            return {
                "statement": self._statement_json(m, data, st, masker),
            } | self._paged([self._row(data, t, masker) for t in mine], page)
        raise ValueError("unknown statement; call list_statements")
