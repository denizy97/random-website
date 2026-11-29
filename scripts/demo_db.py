"""Build a tiny demo database so you can try the site before CZDS access arrives.

It writes a fake zone file with a handful of well-known domains (plus a few that
don't exist, to show the client rejecting them) and runs the normal build on it.

Usage:  python scripts/demo_db.py
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import common  # noqa: E402
from scripts.build_db import build  # noqa: E402

DEMO_DOMAINS = [
    "wikipedia.org", "archive.org", "mozilla.org", "python.org", "gnu.org",
    "openstreetmap.org", "eff.org", "w3.org", "apache.org", "kernel.org",
    "debian.org", "creativecommons.org", "gutenberg.org", "ietf.org", "icann.org",
    # These don't resolve, so the client should skip them:
    "this-domain-should-not-exist-7f3a.org", "no-such-site-zz91q.org",
]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        zone = Path(tmp) / "org.zone"
        zone.write_text(
            "".join(f"{d}.\t86400\tin\tns\tns1.example.net.\n" for d in DEMO_DOMAINS)
        )
        stats = build(Path(tmp), common.DOMAINS_DB, force=True)
    print(f"Demo database with {stats['count']} domains -> {common.DOMAINS_DB}")


if __name__ == "__main__":
    main()
