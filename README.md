# random-website
A website that sends you to a uniformly random website

## How it works

The goal is that **every website has exactly the same chance** of being picked.

1. **One list of all registered domains.** Zone files from ICANN's Centralized Zone
   Data Service (CZDS) list every registered domain under .com, .net, .org and ~1,100
   other endings. They're merged into one table numbered `1..N`.
2. **Parked domains are removed** while building, based on their nameservers
   (`config/parking.json`).
3. **The server picks uniformly.** `GET /api/random?n=10` draws 10 random numbers in
   `1..N` with a cryptographic RNG and returns those domains. It picks from the
   combined list, not "a random ending first", which would favour small endings.
4. **The browser checks each domain** over DNS-over-HTTPS using Cloudflare's
   malware-filtering resolver: no address → skip; known malware/phishing (`0.0.0.0`)
   → skip; parking IP → skip. If the bare domain has no address, `www.` is tried.
5. **The first good domain *in the order received* wins**, not the fastest to answer,
   so slow DNS doesn't change anyone's odds.
6. It opens `http://<domain>/`. Browsers upgrade to HTTPS when the site supports it;
   HTTP-only sites show the browser's own warning, and the visitor decides.

Rejecting and redrawing keeps the result uniform over every domain that passes the
checks.

## Layout

```
backend/app.py            API (+ serves the frontend)
frontend/                 static page; lib.js holds the testable logic
scripts/czds_download.py  download zone files from CZDS
scripts/build_db.py       zone files -> data/domains.sqlite
scripts/moderate.py       blocklist and user reports
scripts/demo_db.py        tiny demo list, to try it without CZDS access
config/parking.json       parking nameservers / IPs
deploy/                   server setup, see deploy/README.md
```

## Running locally

Requires Python 3.10+ and GNU `sort` (standard on Linux; on macOS: `brew install coreutils`).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python scripts/demo_db.py                 # or the real data, see below
uvicorn backend.app:app --port 8000       # open http://localhost:8000
```

## Real data

```bash
export CZDS_USERNAME="you@example.com"
export CZDS_PASSWORD="..."
python scripts/czds_download.py           # all zones you have access to
python scripts/build_db.py --sort-mem 2G  # builds and swaps in data/domains.sqlite
```

Run both weekly (`deploy/` sets this up on a server). The download keeps the previous copy of any zone
that fails, and the build refuses to replace the list if it shrank by more than half
(override with `--force`). The API picks up a rebuilt list without restarting.

Disk: the compressed zone files take several GB (.com is the bulk of it), and the
build needs temporary space for a sorted copy of every NS record. Plan for ~50 GB free.

**Zone file terms:** the data may not be redistributed. The list stays on the server;
the API only hands out a few random domains at a time and is rate limited.

## Moderation

```bash
python scripts/moderate.py reports                     # what visitors reported
python scripts/moderate.py block example.com --reason phishing
python scripts/moderate.py unblock example.com
```

Blocked domains are redrawn on the server, so everything else stays equally likely.

## Configuration

| Env var | Default | |
|---|---|---|
| `RW_DATA_DIR` | `./data` | where zone files and databases live |
| `RW_TRUST_PROXY` | unset | set to `1` behind a reverse proxy so rate limiting uses `X-Forwarded-For` |

To also block adult content, change `DOH_URL` in `frontend/lib.js` to
`https://family.cloudflare-dns.com/dns-query`.

## Tests

```bash
pip install -r requirements-dev.txt
pytest          # build, uniformity (chi-square), blocklist, rate limit
node --test     # in-order selection and DNS checks
```
