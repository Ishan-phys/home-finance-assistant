<h1 align="center">AI CFO</h1>

<p align="center">
  <strong>A private, local-first personal finance ledger with an assistant that explains your money.</strong><br />
  Upload your bank statements. Get double-entry books, figures that always agree, and answers in plain words.
</p>

<p align="center">
  <a href="https://github.com/Ishan-phys/home-finance-assistant/actions/workflows/ci.yml"><img src="https://github.com/Ishan-phys/home-finance-assistant/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/Ishan-phys/home-finance-assistant/actions/workflows/codeql.yml"><img src="https://github.com/Ishan-phys/home-finance-assistant/actions/workflows/codeql.yml/badge.svg" alt="CodeQL" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license" /></a>
  <img src="https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white" alt="Python 3.13" />
  <img src="https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white" alt="Next.js 16" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
</p>

<p align="center">
  <a href="docs/getting-started.md">Getting started</a> ·
  <a href="docs/user-guide.md">User guide</a> ·
  <a href="docs/architecture.md">Architecture</a> ·
  <a href="docs/development.md">Development</a> ·
  <a href="docs/CONTRIBUTING.md">Contributing</a>
</p>

<p align="center">
  <img src="docs/images/overview.png" alt="The Overview page: net worth, money in and out for the month, safe to spend, and the inbox" width="900" />
</p>

> Every name, account and amount in these screenshots comes from the built-in synthetic sample.

## Why

Most finance apps either want your bank login or ask you to trust a model with your numbers. AI CFO
does neither. It runs on your machine, reads the statements you download, and keeps proper
double-entry books, so net worth, spending and savings are computed by tested code and always add
up. The model only sorts transactions into categories and explains the figures, and it never sees
your name, account numbers or phone number.

## Features

- **Double-entry books.** Every transaction moves money between two accounts and sums to zero, and
  the database enforces it. Card bill payments and moves between your own accounts pair up as
  transfers, never as spending.
- **Figures that agree.** Net worth, net in and net out, savings and safe to spend come from one set
  of books. Each month carries a check line proving that the change in net worth equals what you
  saved.
- **Private by design.** Personal details are redacted from every statement *before* anything is
  stored or sent to a model. Original narrations are encrypted at rest. The app listens on
  `127.0.0.1` only.
- **Categorization you control.** Your own rules come first ("if the narration contains this, use
  that category"), then your past choices, then the model. Tick **Always do this** on any
  transaction to make a rule.
- **An assistant that cannot make numbers up.** Ask "how much can I safely spend this month?" It
  answers with figures looked up by tools over your ledger, never invented by the model.
- **Plan with Claude Desktop.** A read-only [MCP server](docs/mcp.md) lets Claude on your own
  computer read masked figures and transactions over Tailscale.
- **Explains itself.** Every page opens with a short note on what it shows and what you can do
  there.
- **Indian banks first.** HDFC (account and credit card), SBI, Axis credit card and Groww (mutual
  funds and stocks), in XLS, XLSX, CSV and PDF. Adding a bank is a small, well-bounded change.

<table>
  <tr>
    <td><img src="docs/images/spending.png" alt="Spending: net in, net out and saved, with a category breakdown" /></td>
    <td><img src="docs/images/transactions.png" alt="Transactions: each row reads from one account to another" /></td>
  </tr>
  <tr>
    <td align="center">Spending: where the month's money came from and went</td>
    <td align="center">Transactions: every row reads From → To</td>
  </tr>
</table>

## Quick start

You need [Docker](https://docs.docker.com/get-docker/) running. Nothing else has to be installed.

```sh
git clone https://github.com/Ishan-phys/home-finance-assistant.git
cd home-finance-assistant
cp .env.example .env
```

Then set up your sign-in. Choose a username, make a password hash, and make a session secret:

```sh
docker compose run --rm --no-deps api python -m cfo.api.auth
docker compose run --rm --no-deps api python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Put the username in `OWNER_USERNAME`, the printed hash in `OWNER_PASSWORD_HASH` (inside single
quotes), and the secret in `SESSION_SECRET`, all in `.env`. Then start the app:

```sh
docker compose up -d --build   # web on http://127.0.0.1:3000, API on http://127.0.0.1:8000
```

Open http://127.0.0.1:3000 and sign in. The app asks your name, walks you through adding your
accounts and categories, then you upload statements. Or choose **Load sample statements** to look
around first. A model key (`OPENAI_API_KEY` **or** `ANTHROPIC_API_KEY`, never both) is optional:
without one everything works except chat and automatic categorization.

**[Getting started](docs/getting-started.md)** walks through every step with screenshots, what you
should see at each one, and what to do if it does not work.

## How it works

```mermaid
flowchart LR
    s["Statement<br/>XLS · CSV · PDF"] --> r["Redact<br/>personal details"] --> p["Parse<br/>per-bank adapter"]
    p --> c["Categorize<br/>rules → past choices → model"] --> j["Journal<br/>balanced, paired, checked"]
    j --> m["Metrics<br/>pure Python"] --> ui["Cockpit<br/>and assistant"]
```

A Python `uv` workspace of small packages with enforced import boundaries, a FastAPI service, a
Next.js cockpit, and PostgreSQL, all in Docker Compose. Read the [architecture](docs/architecture.md)
for the packages and the rules that hold them together.

| Layer | Built with |
| --- | --- |
| Web | Next.js 16, React 19, Tailwind CSS 4, shadcn/ui |
| API | FastAPI, Python 3.13 |
| Ledger | PostgreSQL 16, SQLAlchemy 2, Alembic |
| Assistant | Google ADK, calling the Claude or OpenAI SDK directly |
| Quality | pytest with testcontainers, Playwright, Ruff, strict mypy, CodeQL, gitleaks |

## Documentation

| | |
| --- | --- |
| [Getting started](docs/getting-started.md) | **Start here.** From install to your first answer, step by step with screenshots |
| [User guide](docs/user-guide.md) | Every page and feature explained |
| [Statements](docs/statements.md) | Which file to download for each bank, and fixing an upload |
| [The assistant](docs/assistant.md) | What you can ask, and how to read an answer |
| [Configuration](docs/configuration.md) | Settings, model keys, sign-in, backups and updating |
| [Troubleshooting and FAQ](docs/troubleshooting.md) | What to do when something goes wrong |
| [Glossary](docs/glossary.md) | Plain-English meanings of the words the app uses |
| [Development](docs/development.md) | Commands, tests and test data |
| [Architecture](docs/architecture.md) | Packages, a statement's journey, design rules |
| [HTTP API](docs/api.md) | Routes, amounts and errors |
| [Database migrations](docs/database-migrations.md) | Every revision and how to apply one |
| [Security](docs/SECURITY.md) | What is protected, the limits, and reporting |

## Contributing

Contributions are welcome, especially bank adapters and redaction improvements. Read
[CONTRIBUTING.md](docs/CONTRIBUTING.md) first. **Never commit real statements or personal data.**
AI coding agents should start with [AGENTS.md](AGENTS.md).

## Third-party marks

The small logos beside accounts (HDFC Bank, SBI, Axis Bank and Groww) are in
`web/public/institutions/`. They are trademarks of their owners and appear only to show which bank
or provider an account is with. See `web/src/lib/institutions.ts` to add another.

## License

[MIT](LICENSE) © Ishan Srivastava
