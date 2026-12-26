"""HTTP API + static frontend.

Run:  uvicorn backend.app:app --port 8000
"""

import os
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import common

MAX_BATCH = 20


class RateLimiter:
    """Token bucket per client: `capacity` requests, refilled at `per_second`."""

    def __init__(self, capacity: float, per_second: float):
        self.capacity = capacity
        self.per_second = per_second
        self.buckets: dict[str, tuple[float, float]] = {}
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            tokens, last = self.buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.per_second)
            allowed = tokens >= 1
            self.buckets[key] = (tokens - 1 if allowed else tokens, now)
            if len(self.buckets) > 100_000:  # crude memory cap
                self.buckets.clear()
            return allowed


class Report(BaseModel):
    domain: str = Field(max_length=253)
    reason: str | None = Field(default=None, max_length=500)


def create_app(
    domains_db: Path | None = None,
    state_db: Path | None = None,
    limiter: RateLimiter | None = None,
    trust_proxy: bool | None = None,
) -> FastAPI:
    domains_db = domains_db or common.DOMAINS_DB
    state_db = state_db or common.STATE_DB
    limiter = limiter or RateLimiter(capacity=20, per_second=1 / 3)
    if trust_proxy is None:
        trust_proxy = os.environ.get("RW_TRUST_PROXY") == "1"

    app = FastAPI(title="Random Website", docs_url=None, redoc_url=None)

    def client_key(request: Request) -> str:
        if trust_proxy and (fwd := request.headers.get("x-forwarded-for")):
            # The last entry is the one our proxy added; earlier ones are client-supplied
            # and could be faked to dodge the rate limit.
            return fwd.split(",")[-1].strip()
        return request.client.host if request.client else "unknown"

    def check_rate(request: Request) -> None:
        if not limiter.allow(client_key(request)):
            raise HTTPException(429, "Too many requests, slow down a little.")

    def open_domains() -> sqlite3.Connection:
        # A fresh read-only connection per request, so a rebuilt database that was
        # swapped in with os.replace() is picked up without restarting.
        if not domains_db.exists():
            raise HTTPException(503, "Domain list not built yet.")
        return sqlite3.connect(f"file:{domains_db}?mode=ro", uri=True)

    def open_state() -> sqlite3.Connection:
        return common.open_state_db(state_db)

    @app.get("/api/random")
    def random_domains(request: Request, n: int = Query(10, ge=1, le=MAX_BATCH)):
        """Return n domains, each drawn uniformly at random (with replacement).

        Blocked domains are rejected and redrawn, which keeps the draw uniform over
        all non-blocked domains. The client must use the results in this order.
        """
        check_rate(request)
        with closing(open_domains()) as con, closing(open_state()) as state:
            row = con.execute("SELECT value FROM meta WHERE key = 'count'").fetchone()
            total = int(row[0]) if row else 0
            if total == 0:
                raise HTTPException(503, "Domain list is empty.")
            picks: list[str] = []
            for _ in range(n * 100):  # bound the loop in case almost everything is blocked
                if len(picks) == n:
                    break
                (name,) = con.execute(
                    "SELECT name FROM domains WHERE id = ?", (secrets.randbelow(total) + 1,)
                ).fetchone()
                if state.execute("SELECT 1 FROM blocked WHERE name = ?", (name,)).fetchone():
                    continue
                picks.append(name)
        return {"domains": picks}

    @app.post("/api/report", status_code=204)
    def report(request: Request, body: Report):
        check_rate(request)
        name = common.normalize_domain(body.domain)
        name = name and common.normalize_domain(name.removeprefix("www."))
        if not name:
            raise HTTPException(400, "Invalid domain.")
        with closing(open_state()) as state, state:
            state.execute(
                "INSERT INTO reports (name, reason) VALUES (?, ?)", (name, body.reason)
            )

    @app.get("/parking.json")
    def parking():
        return FileResponse(common.PARKING_CONFIG, media_type="application/json")

    app.mount("/", StaticFiles(directory=common.ROOT / "frontend", html=True), name="frontend")
    return app


app = create_app()
