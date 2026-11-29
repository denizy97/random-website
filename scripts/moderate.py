"""Manage the blocklist and look at user reports.

    python scripts/moderate.py reports            # list reports, most reported first
    python scripts/moderate.py block example.com [--reason "phishing"]
    python scripts/moderate.py unblock example.com
    python scripts/moderate.py blocked            # list blocked domains

Blocked domains are never returned by the API. Blocking takes effect immediately
and survives database rebuilds.
"""

import argparse
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import common  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("reports")
    sub.add_parser("blocked")
    b = sub.add_parser("block")
    b.add_argument("domains", nargs="+")
    b.add_argument("--reason")
    u = sub.add_parser("unblock")
    u.add_argument("domains", nargs="+")
    args = parser.parse_args()

    with closing(common.open_state_db()) as con, con:
        if args.cmd == "reports":
            rows = con.execute(
                """SELECT r.name, COUNT(*), MAX(r.created_at), b.name IS NOT NULL
                   FROM reports r LEFT JOIN blocked b ON b.name = r.name
                   GROUP BY r.name ORDER BY COUNT(*) DESC, MAX(r.created_at) DESC"""
            ).fetchall()
            for name, count, last, blocked in rows:
                print(f"{count:>4}x  {name:<50} last {last}{'  [blocked]' if blocked else ''}")
            if not rows:
                print("No reports.")
        elif args.cmd == "blocked":
            for name, reason, added in con.execute("SELECT name, reason, added_at FROM blocked ORDER BY added_at"):
                print(f"{name:<50} {added}  {reason or ''}")
        elif args.cmd == "block":
            for raw in args.domains:
                name = common.normalize_domain(raw)
                if not name:
                    print(f"Skipping invalid domain: {raw}")
                    continue
                con.execute("INSERT OR REPLACE INTO blocked (name, reason) VALUES (?, ?)", (name, args.reason))
                print(f"Blocked {name}")
        elif args.cmd == "unblock":
            for raw in args.domains:
                name = common.normalize_domain(raw) or raw
                con.execute("DELETE FROM blocked WHERE name = ?", (name,))
                print(f"Unblocked {name}")


if __name__ == "__main__":
    main()
