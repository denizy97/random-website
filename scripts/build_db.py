"""Build data/domains.sqlite from the zone files in data/zones/.

Each zone file is named after its TLD (com.zone.gz, se.zone, ...). Every domain
with an NS record directly under the TLD counts as registered. Domains whose
nameservers belong to a known parking service (config/parking.json) are dropped.

The result is one table, numbered 1..N without gaps, so the API can pick a
uniformly random domain with a single random integer.

Sorting uses GNU sort on disk, so memory stays low even for .com (~160M names).

Usage:  python scripts/build_db.py [--zones DIR] [--out FILE] [--force]
"""

import argparse
import gzip
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import common  # noqa: E402

ZONE_SUFFIXES = (".zone.gz", ".txt.gz", ".zone", ".txt")


def tld_from_filename(path: Path) -> str | None:
    for suffix in ZONE_SUFFIXES:
        if path.name.endswith(suffix):
            return path.name[: -len(suffix)].lower()
    return None


def open_zone(path: Path):
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="ascii", errors="replace")
    return open(path, "rt", encoding="ascii", errors="replace")


def parse_ns_records(lines, tld: str):
    """Yield (domain, nameserver) for NS records of names directly under `tld`."""
    suffix = "." + tld + "."
    for line in lines:
        if not line or line[0] in ";$\n":
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        # Usual layout: owner ttl class type rdata. Find the type after the class.
        lowered = [p.lower() for p in parts[:4]]
        try:
            i = lowered.index("in")
        except ValueError:
            continue
        if i + 2 >= len(parts) or parts[i + 1].lower() != "ns":
            continue
        owner = parts[0].lower()
        if not owner.endswith(suffix):
            continue
        label = owner[: -len(suffix)]
        if not label or "." in label:  # the TLD itself, or a deeper name
            continue
        yield label + "." + tld, parts[i + 2].lower()


def build(zones_dir: Path, out: Path, force: bool = False, sort_mem: str = "1G") -> dict:
    parking = common.load_parking_nameservers()
    files = sorted(p for p in zones_dir.iterdir() if tld_from_filename(p))
    if not files:
        raise SystemExit(f"No zone files found in {zones_dir}")

    out.parent.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="rw-build-", dir=out.parent))
    try:
        # 1. Flatten every NS record into "domain<TAB>parked" lines.
        raw = tmpdir / "raw.tsv"
        with open(raw, "w") as w:
            for path in files:
                tld = tld_from_filename(path)
                started = time.time()
                count = 0
                with open_zone(path) as f:
                    for domain, ns in parse_ns_records(f, tld):
                        w.write(f"{domain}\t{int(common.is_parking_ns(ns, parking))}\n")
                        count += 1
                print(f"  {tld:<24} {count:>12,} NS records  ({time.time() - started:.0f}s)")

        # 2. Sort on disk so all records of one domain end up next to each other.
        sorted_path = tmpdir / "sorted.tsv"
        subprocess.run(
            ["sort", "-S", sort_mem, "-T", str(tmpdir), "-o", str(sorted_path), str(raw)],
            check=True,
            env={**os.environ, "LC_ALL": "C"},
        )
        raw.unlink()

        # 3. Group per domain and write the numbered table.
        new_db = out.with_name(out.name + ".new")
        new_db.unlink(missing_ok=True)
        con = sqlite3.connect(new_db)
        con.executescript(
            """
            PRAGMA journal_mode = OFF;
            PRAGMA synchronous = OFF;
            CREATE TABLE domains (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
            """
        )
        kept = parked = 0
        per_tld: dict[str, int] = {}
        batch: list[tuple[int, str]] = []

        def flush():
            con.executemany("INSERT INTO domains (id, name) VALUES (?, ?)", batch)
            batch.clear()

        def finish(domain: str, is_parked: bool):
            nonlocal kept, parked
            if is_parked:
                parked += 1
                return
            kept += 1
            batch.append((kept, domain))
            tld = domain.rsplit(".", 1)[1]
            per_tld[tld] = per_tld.get(tld, 0) + 1
            if len(batch) >= 100_000:
                flush()

        current, current_parked = None, False
        with open(sorted_path) as f:
            for line in f:
                domain, flag = line.rstrip("\n").split("\t")
                if domain != current:
                    if current is not None:
                        finish(current, current_parked)
                    current, current_parked = domain, False
                current_parked = current_parked or flag == "1"
        if current is not None:
            finish(current, current_parked)
        flush()

        stats = {"count": kept, "parked_removed": parked, "built_at": int(time.time())}
        con.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [*((k, str(v)) for k, v in stats.items()), ("per_tld", json.dumps(per_tld))],
        )
        con.commit()
        con.close()

        # 4. Safety check, then swap in atomically.
        if out.exists() and not force:
            with sqlite3.connect(f"file:{out}?mode=ro", uri=True) as old:
                row = old.execute("SELECT value FROM meta WHERE key = 'count'").fetchone()
            old_count = int(row[0]) if row else 0
            if kept < old_count * 0.5:
                new_db.unlink()
                raise SystemExit(
                    f"New list has {kept:,} domains, less than half of the current "
                    f"{old_count:,}. Not replacing it (a download probably failed). "
                    "Use --force to replace anyway."
                )
        os.replace(new_db, out)
        return stats
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--zones", type=Path, default=common.ZONES_DIR)
    parser.add_argument("--out", type=Path, default=common.DOMAINS_DB)
    parser.add_argument("--force", action="store_true", help="replace even if the list shrank a lot")
    parser.add_argument("--sort-mem", default="1G", help="memory for GNU sort, e.g. 2G")
    args = parser.parse_args()
    stats = build(args.zones, args.out, args.force, args.sort_mem)
    print(f"Done: {stats['count']:,} domains, {stats['parked_removed']:,} parked removed -> {args.out}")


if __name__ == "__main__":
    main()
