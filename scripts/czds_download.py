"""Download every zone file your CZDS account has access to into data/zones/.

Credentials come from the environment:
    export CZDS_USERNAME="you@example.com"
    export CZDS_PASSWORD="..."

Files are downloaded to a temporary name and only moved into place when the
download completes, so a failed download keeps the previous good copy. CZDS
asks for at most one download per zone per 24 hours; files newer than that
are skipped.

Usage:  python scripts/czds_download.py [--only com,net] [--out DIR]
"""

import argparse
import os
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import common  # noqa: E402

AUTH_URL = "https://account-api.icann.org/api/authenticate"
LINKS_URL = "https://czds-api.icann.org/czds/downloads/links"
MIN_AGE_SECONDS = 23 * 3600
USER_AGENT = "random-website-czds-downloader/1.0"


def authenticate(session: requests.Session, username: str, password: str) -> None:
    r = session.post(
        AUTH_URL,
        json={"username": username, "password": password},
        headers={"Accept": "application/json"},
        timeout=60,
    )
    if r.status_code != 200:
        raise SystemExit(f"CZDS login failed ({r.status_code}): {r.text[:200]}")
    session.headers["Authorization"] = f"Bearer {r.json()['accessToken']}"


def download(session: requests.Session, url: str, dest: Path) -> int:
    tmp = dest.with_name(dest.name + ".part")
    with session.get(url, stream=True, timeout=(30, 300)) as r:
        r.raise_for_status()
        size = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
                size += len(chunk)
    os.replace(tmp, dest)
    return size


def tld_from_link(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".zone").lower()


def lapsed_zones(out: Path, links: list[str]) -> list[str]:
    """TLDs we have an old copy of but can no longer download (access expired)."""
    have = {p.name.removesuffix(".zone.gz") for p in out.glob("*.zone.gz")}
    return sorted(have - {tld_from_link(url) for url in links})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=common.ZONES_DIR)
    parser.add_argument("--only", help="comma-separated TLDs to download (default: all)")
    parser.add_argument("--force", action="store_true", help="ignore the 24-hour limit check")
    args = parser.parse_args()

    username = os.environ.get("CZDS_USERNAME")
    password = os.environ.get("CZDS_PASSWORD")
    if not username or not password:
        raise SystemExit("Set CZDS_USERNAME and CZDS_PASSWORD first.")

    args.out.mkdir(parents=True, exist_ok=True)
    only = {t.strip().lower() for t in args.only.split(",")} if args.only else None

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    authenticate(session, username, password)

    r = session.get(LINKS_URL, timeout=60)
    r.raise_for_status()
    links = r.json()
    print(f"Access to {len(links)} zone files.")
    if lapsed := lapsed_zones(args.out, links):
        print(f"No access anymore, using the old copy (check CZDS): {', '.join(lapsed)}")

    failed = []
    for url in links:
        tld = tld_from_link(url)
        if only and tld not in only:
            continue
        dest = args.out / f"{tld}.zone.gz"
        if not args.force and dest.exists() and time.time() - dest.stat().st_mtime < MIN_AGE_SECONDS:
            print(f"  {tld:<24} skipped (downloaded less than 24h ago)")
            continue
        try:
            for attempt in range(2):
                try:
                    size = download(session, url, dest)
                    break
                except requests.HTTPError as e:
                    # The token lasts 24h; log in again once if it expired mid-run.
                    if attempt == 0 and e.response is not None and e.response.status_code == 401:
                        authenticate(session, username, password)
                        continue
                    raise
            print(f"  {tld:<24} {size / 1e6:>10.1f} MB")
        except Exception as e:  # keep going; the old copy (if any) stays in place
            failed.append(tld)
            print(f"  {tld:<24} FAILED: {e}")

    if failed:
        print(f"\n{len(failed)} downloads failed (previous copies kept): {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
