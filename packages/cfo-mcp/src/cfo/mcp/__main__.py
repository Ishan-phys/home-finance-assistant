"""`python -m cfo.mcp` serves the ledger named by DATABASE_URL on port 8200."""

from __future__ import annotations

import os

import uvicorn
from cfo.ledger.repositories.db import Database
from cfo.mcp.app import create_app


def main() -> None:
    hosts = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
    app = create_app(
        Database(os.environ["DATABASE_URL"]),
        token=os.environ.get("MCP_TOKEN", "").strip(),
        allowed_hosts=hosts,
    )
    # Inside its container; Compose publishes the port on the host's loopback only.
    uvicorn.run(app, host="0.0.0.0", port=8200)


if __name__ == "__main__":
    main()
