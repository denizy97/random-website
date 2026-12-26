import { test } from "node:test";
import assert from "node:assert/strict";
import { checkDomain, findSite, firstInOrder } from "../frontend/lib.js";

const sleep = (ms, value) => new Promise((r) => setTimeout(() => r(value), ms));

test("firstInOrder picks the first good result in order, not the fastest", async () => {
  const result = await firstInOrder(
    [sleep(10, { host: null }), sleep(30, { host: "slow.com" }), sleep(1, { host: "fast.com" })],
    (r) => r.host !== null
  );
  assert.equal(result.host, "slow.com");
});

test("firstInOrder returns null when nothing is good", async () => {
  assert.equal(await firstInOrder([sleep(1, { host: null })], (r) => r.host !== null), null);
});

// Fake DoH server: map of "name/type" -> list of addresses.
function fakeDns(records, { fail = false } = {}) {
  return async (url) => {
    if (fail) throw new Error("network down");
    const u = new URL(url);
    const key = `${u.searchParams.get("name")}/${u.searchParams.get("type")}`;
    const code = u.searchParams.get("type") === "A" ? 1 : 28;
    const answers = (records[key] || []).map((data) => ({ type: code, data }));
    return { ok: true, json: async () => ({ Status: 0, Answer: answers }) };
  };
}

test("checkDomain: bare domain with an address is used directly", async () => {
  const r = await checkDomain("a.com", { fetchFn: fakeDns({ "a.com/A": ["192.0.2.1"] }) });
  assert.deepEqual([r.host, r.reason], ["a.com", "ok"]);
});

test("checkDomain: falls back to www when the bare domain has no address", async () => {
  const r = await checkDomain("b.com", { fetchFn: fakeDns({ "www.b.com/AAAA": ["2001:db8::1"] }) });
  assert.equal(r.host, "www.b.com");
});

test("checkDomain: rejects filtered (0.0.0.0), parked and empty domains", async () => {
  const dns = fakeDns({ "bad.com/A": ["0.0.0.0"], "park.com/A": ["203.0.113.9"] });
  const opts = { fetchFn: dns, parkingIps: new Set(["203.0.113.9"]) };
  assert.equal((await checkDomain("bad.com", opts)).reason, "blocked");
  assert.equal((await checkDomain("park.com", opts)).reason, "parked");
  assert.equal((await checkDomain("empty.com", opts)).host, null);
});

test("checkDomain: network errors count as a rejection, not a crash", async () => {
  const r = await checkDomain("x.com", { fetchFn: fakeDns({}, { fail: true }) });
  assert.equal(r.reason, "error");
});

test("findSite fetches more batches until something works", async () => {
  const batches = [["dead1.com", "dead2.com"], ["dead3.com", "live.com", "live2.com"]];
  const dns = fakeDns({ "live.com/A": ["192.0.2.1"], "live2.com/A": ["192.0.2.2"] });
  const site = await findSite({
    getBatch: async () => batches.shift(),
    check: (d) => checkDomain(d, { fetchFn: dns }),
  });
  assert.equal(site.host, "live.com");
});

test("findSite reports when every DNS lookup fails", async () => {
  await assert.rejects(
    findSite({
      getBatch: async () => ["a.com", "b.com"],
      check: (d) => checkDomain(d, { fetchFn: fakeDns({}, { fail: true }) }),
    }),
    /All DNS lookups failed/
  );
});
