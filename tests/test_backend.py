import gzip
import sqlite3
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import common
from backend.app import RateLimiter, create_app
from scripts.build_db import build, parse_ns_records
from scripts.czds_download import lapsed_zones

ZONE = """\
$ORIGIN com.
com.\t900\tin\tsoa\ta.gtld-servers.net. nstld.verisign-grs.com. 1 1800 900 604800 86400
com.\t172800\tin\tns\ta.gtld-servers.net.
alpha.com.\t172800\tin\tns\tns1.alpha-dns.net.
alpha.com.\t172800\tin\tns\tns2.alpha-dns.net.
parked.com.\t172800\tin\tns\tns1.sedoparking.com.
parked.com.\t172800\tin\tns\tns2.sedoparking.com.
beta.com.\t172800\tin\tns\tns1.example.net.
ns1.beta.com.\t172800\tin\ta\t192.0.2.1
deep.sub.com.\t172800\tin\tns\tns1.example.net.
beta.com.\t86400\tin\tds\t12345 8 2 ABCDEF
Gamma.COM.\t172800\tIN\tNS\tNS1.EXAMPLE.NET.
"""


def write_zone(directory: Path, tld: str, text: str, gz: bool = True) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if gz:
        with gzip.open(directory / f"{tld}.zone.gz", "wt") as f:
            f.write(text)
    else:
        (directory / f"{tld}.zone").write_text(text)


def names(db: Path) -> list[tuple[int, str]]:
    with sqlite3.connect(db) as con:
        return con.execute("SELECT id, name FROM domains ORDER BY id").fetchall()


def test_parse_only_direct_children():
    found = {d for d, _ in parse_ns_records(ZONE.splitlines(), "com")}
    assert found == {"alpha.com", "parked.com", "beta.com", "gamma.com"}


def test_build_removes_parked_and_numbers_without_gaps(tmp_path):
    write_zone(tmp_path / "zones", "com", ZONE)
    write_zone(tmp_path / "zones", "org", "site.org.\t3600\tin\tns\tns1.x.org.\n", gz=False)
    stats = build(tmp_path / "zones", tmp_path / "domains.sqlite")
    rows = names(tmp_path / "domains.sqlite")
    assert [r[1] for r in rows] == ["alpha.com", "beta.com", "gamma.com", "site.org"]
    assert [r[0] for r in rows] == [1, 2, 3, 4]
    assert stats["count"] == 4 and stats["parked_removed"] == 1


def test_build_refuses_to_shrink_a_lot(tmp_path):
    big = "".join(f"d{i}.com.\t1\tin\tns\tns.x.net.\n" for i in range(10))
    write_zone(tmp_path / "zones", "com", big)
    out = tmp_path / "domains.sqlite"
    build(tmp_path / "zones", out)
    write_zone(tmp_path / "zones", "com", "d0.com.\t1\tin\tns\tns.x.net.\n")
    with pytest.raises(SystemExit):
        build(tmp_path / "zones", out)
    assert len(names(out)) == 10  # old list kept
    build(tmp_path / "zones", out, force=True)
    assert len(names(out)) == 1


def test_lapsed_zones(tmp_path):
    for tld in ("com", "org"):
        write_zone(tmp_path, tld, "")
    links = ["https://czds-api.icann.org/czds/downloads/com.zone"]
    assert lapsed_zones(tmp_path, links) == ["org"]


@pytest.fixture
def client(tmp_path):
    zone = "".join(f"site{i:02d}.com.\t1\tin\tns\tns.x.net.\n" for i in range(20))
    write_zone(tmp_path / "zones", "com", zone)
    build(tmp_path / "zones", tmp_path / "domains.sqlite")
    app = create_app(
        domains_db=tmp_path / "domains.sqlite",
        state_db=tmp_path / "state.sqlite",
        limiter=RateLimiter(capacity=1e9, per_second=1e9),
    )
    c = TestClient(app)
    c.state_db = tmp_path / "state.sqlite"
    return c


def test_random_is_uniform(client):
    counts = Counter()
    for _ in range(2000):
        counts.update(client.get("/api/random?n=20").json()["domains"])
    assert len(counts) == 20
    total = sum(counts.values())
    expected = total / 20
    chi2 = sum((c - expected) ** 2 / expected for c in counts.values())
    # 19 degrees of freedom; 43.8 is the 99.9% critical value.
    assert chi2 < 43.8, chi2


def test_blocked_domains_never_returned(client):
    with common.open_state_db(client.state_db) as con:
        con.execute("INSERT INTO blocked (name) VALUES ('site03.com'), ('site07.com')")
    seen = set()
    for _ in range(300):
        seen.update(client.get("/api/random?n=20").json()["domains"])
    assert "site03.com" not in seen and "site07.com" not in seen
    assert len(seen) == 18


def test_batch_size_limits(client):
    assert client.get("/api/random?n=0").status_code == 422
    assert client.get("/api/random?n=21").status_code == 422
    assert len(client.get("/api/random").json()["domains"]) == 10


def test_report(client):
    assert client.post("/api/report", json={"domain": "www.Site01.com", "reason": "spam"}).status_code == 204
    assert client.post("/api/report", json={"domain": "not a domain"}).status_code == 400
    with sqlite3.connect(client.state_db) as con:
        assert con.execute("SELECT name, reason FROM reports").fetchall() == [("site01.com", "spam")]


def test_rate_limit(tmp_path):
    write_zone(tmp_path / "zones", "com", "a.com.\t1\tin\tns\tns.x.net.\n")
    build(tmp_path / "zones", tmp_path / "domains.sqlite")
    app = create_app(tmp_path / "domains.sqlite", tmp_path / "state.sqlite", RateLimiter(3, 0.0001))
    c = TestClient(app)
    codes = [c.get("/api/random").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_rate_limit_uses_proxy_added_ip(tmp_path):
    write_zone(tmp_path / "zones", "com", "a.com.\t1\tin\tns\tns.x.net.\n")
    build(tmp_path / "zones", tmp_path / "domains.sqlite")
    app = create_app(
        tmp_path / "domains.sqlite", tmp_path / "state.sqlite", RateLimiter(1, 0.0001), trust_proxy=True
    )
    c = TestClient(app)
    # A client faking the first X-Forwarded-For entry must still be limited.
    codes = [
        c.get("/api/random", headers={"x-forwarded-for": f"10.0.0.{i}, 198.51.100.7"}).status_code
        for i in range(2)
    ]
    assert codes == [200, 429]


def test_no_database_yet(tmp_path):
    c = TestClient(create_app(tmp_path / "missing.sqlite", tmp_path / "state.sqlite"))
    assert c.get("/api/random").status_code == 503


def test_frontend_served(client):
    assert "Random" in client.get("/").text
    assert client.get("/parking.json").json()["nameservers"]
