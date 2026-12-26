"""Shared paths and helpers."""

import json
import os
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("RW_DATA_DIR", ROOT / "data"))
ZONES_DIR = DATA_DIR / "zones"
DOMAINS_DB = DATA_DIR / "domains.sqlite"  # rebuilt from zone files
STATE_DB = DATA_DIR / "state.sqlite"  # blocklist + reports, never rebuilt
PARKING_CONFIG = ROOT / "config" / "parking.json"

DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")


def normalize_domain(value: str) -> str | None:
    """Lowercase, strip a trailing dot, and validate. Returns None if invalid."""
    name = value.strip().lower().rstrip(".")
    return name if DOMAIN_RE.match(name) else None


def load_parking_nameservers() -> tuple[str, ...]:
    with open(PARKING_CONFIG) as f:
        return tuple(s.lower().rstrip(".") for s in json.load(f)["nameservers"])


def is_parking_ns(ns: str, parking: tuple[str, ...]) -> bool:
    ns = ns.lower().rstrip(".")
    return any(ns == p or ns.endswith("." + p) for p in parking)


def open_state_db(path: Path | None = None) -> sqlite3.Connection:
    path = path or STATE_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS blocked (
            name TEXT PRIMARY KEY,
            reason TEXT,
            added_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            reason TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    return con
