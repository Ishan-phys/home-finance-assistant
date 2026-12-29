# Use your books in Claude Desktop (MCP)

AI CFO includes a small server that lets Claude Desktop read your books, so you can plan with it:
where the money goes, what to cap, how much to save. It can only read.

```
Claude Desktop (your Mac) → mcp-remote → Tailscale → the mcp service (your server) → PostgreSQL
```

## Before you start

**What it reads is sent to Anthropic**: amounts, dates, merchants and category totals. It is masked
the same way the in-app chat masks (see [what Claude sees](#what-claude-sees)), and masking is
best-effort. In Claude, turn off the setting that lets your chats improve the models
(Settings → Privacy).

## On the server

1. Make a token and put it in `.env`:

   ```sh
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   ```
   MCP_TOKEN=the-value-you-just-made
   ALLOWED_HOSTS=your-server.your-tailnet.ts.net
   ```

   `ALLOWED_HOSTS` is the server's Tailscale name. If you already sign in to the cockpit by that
   name, it is set.

2. Build and start:

   ```sh
   make rebuild
   make ps          # mcp should be healthy
   ```

3. Publish it to your tailnet only (not the internet; never use `tailscale funnel` for this):

   ```sh
   sudo tailscale serve --bg --https=8443 http://127.0.0.1:8200
   tailscale serve status
   ```

   This needs HTTPS certificates switched on for your tailnet. Port 8443 leaves 443 free for the
   cockpit.

## On your Mac

You need Tailscale connected and [Node.js](https://nodejs.org) installed. In Claude Desktop, open
Settings → Developer → Edit Config, and add:

```json
{
  "mcpServers": {
    "ai-cfo": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote@0.20.0",
        "https://your-server.your-tailnet.ts.net:8443/mcp",
        "--transport",
        "http-only",
        "--header",
        "Authorization:${AUTH_HEADER}"
      ],
      "env": {
        "AUTH_HEADER": "Bearer the-value-of-MCP_TOKEN"
      }
    }
  }
}
```

Keep any servers already listed under `mcpServers`. Quit Claude Desktop fully and open it again.

A **custom connector** in Claude's settings will not work: those connect from Anthropic's cloud,
which cannot reach your tailnet.

## What you can ask

Three ready-made prompts are in the **+** menu: **Review one month of my money**, **Find where money
is leaking** and **Draft a family savings plan**. Or just ask. Behind them are these tools:

| Tool | Gives |
| --- | --- |
| `list_people` | Who has books here and which months are covered |
| `get_spending`, `get_trend`, `find_transactions`, `get_recurring_payments`, `get_account_activity`, `get_net_worth`, `get_leaks`, `get_safe_to_spend`, `get_inbox` | What the in-app chat can see |
| `list_categories` | Spending and income categories |
| `get_transactions` | Redacted rows, filtered by month, category, account or text |
| `list_statements`, `get_statement` | Each uploaded statement, row by row |

With more than one person, tools take `person`: `Person_1` is the first person you added,
`Person_2` the next, and `family` is everyone added together. Money one of you sends another then
shows as sent to and received from people; it is not counted as spending.

## What Claude sees

- Account names, institutions and categories you created appear as aliases such as
  `Liquid_Account_1` or `Category_1`. Tell Claude what an alias is if you want it to know.
- People are `Person_1`; a payee who is a person is a token such as `[PERSON:ab12]`. Your labels
  for those tokens are not sent.
- Statement file names and original narrations are not sent.
- Claude cannot change anything: every tool reads, and PostgreSQL refuses writes on the server's
  connection.

## If it does not work

| Claude Desktop shows | Cause |
| --- | --- |
| 401 | The token in the Mac config differs from `MCP_TOKEN` |
| 503 | `MCP_TOKEN` is empty or shorter than 32 characters; run `make up` after editing `.env` |
| 421 | The server's Tailscale name is missing from `ALLOWED_HOSTS` |
| Cannot connect | Tailscale is off, or `tailscale serve status` does not list port 8443 |

Logs: `make logs s=mcp` on the server. To stop access, empty `MCP_TOKEN` and run `make up`, or
`sudo tailscale serve --https=8443 off`.
