# Project context for Claude

A website that sends visitors to a uniformly random website. README.md explains how
it works and how to run it; this file records the decisions behind it.

## Core requirement

Every website must have **exactly the same chance** of being picked. Any change that
would bias the choice (picking a TLD first, picking by length, taking the fastest
DNS answer, sampling then filtering differently per TLD) is a bug.

Why it works: sample uniformly from a fixed list, reject anything that fails the
checks, redraw. Rejection sampling stays uniform over everything that passes.

## Decisions made

- **"Website" = registered domain** (example.com), not hostnames or subdomains.
- **Source: ICANN CZDS zone files** (free, ~1,100 gTLDs incl. .com/.net/.org).
  The owner has requested access for all TLDs (Nov 2026); approvals arrive over
  days/weeks and auto-renew. Country-code TLDs (.nl, .de, ...) are not in CZDS: a
  known gap. Possible later additions: .se/.nu (public), .uk (Nominet licence),
  Certificate Transparency logs or Common Crawl for ccTLDs (dedupe when merging).
- **Zone data must not be redistributed.** The full list stays server-side; the API
  hands out a few random domains at a time and is rate limited.
- **Parked/for-sale domains are skipped**: by nameserver while building the DB, by
  IP in the browser (`config/parking.json`, a starting list that needs extending).
- **No content check** of pages (decided against it; DNS-level checks only).
- **HTTP sites are included.** We navigate to `http://domain/`; browsers upgrade to
  HTTPS when possible, and Chrome (since v154, Oct 2026) shows its own warning for
  HTTP-only sites. The visitor decides. Don't start from `https://`.
- **Safety:** DNS checks go through Cloudflare's malware-filtering resolver
  (`security.cloudflare-dns.com`); `0.0.0.0` / `::` means blocked. There is a
  server-side blocklist plus visitor reports (`scripts/moderate.py`). Owner is in
  the Netherlands (EU); keep it non-commercial for now (EU case law presumes
  knowledge for for-profit linking) and act on reports quickly.
- **Check both `domain` and `www.domain`**: many sites only answer on www, and
  rejecting them would bias the choice.
- **Pick the first good domain in server order**, never the fastest to resolve.
- **Stack:** Python (FastAPI + SQLite), plain HTML/JS frontend, no framework.
  **No Docker**; deployed on a small Hetzner VPS with systemd and Caddy (`deploy/`).

## Working on it

- Tests: `pytest` (includes a chi-square uniformity test) and `node --test`.
- Try locally without CZDS data: `python scripts/demo_db.py`, then
  `uvicorn backend.app:app`.
- Keep the selection logic in `frontend/lib.js` free of DOM code so it stays testable.
- The owner prefers answers that are smart but simple and concise.

## Next steps

1. CZDS approvals arrived (Dec 2026): run the downloader and build on real data on
   the server; check timing and disk use for .com.
2. Extend the parking list from real parked pages that slip through.
3. Order the Hetzner server, run `deploy/setup.sh`, add a domain name.
