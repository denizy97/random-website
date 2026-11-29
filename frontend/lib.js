// Pure logic, no DOM, so it can be tested in Node (tests/frontend.test.js).

// Cloudflare's malware-filtering resolver. Known malware/phishing domains
// resolve to 0.0.0.0 / ::, which we treat as "blocked".
// Use https://family.cloudflare-dns.com/dns-query to also block adult content.
export const DOH_URL = "https://security.cloudflare-dns.com/dns-query";

const BLOCKED_ADDRESSES = new Set(["0.0.0.0", "::"]);
const RECORD_TYPES = { A: 1, AAAA: 28 };

/** Resolve `name` over DNS-over-HTTPS. Returns a list of addresses (may be empty). */
export async function resolve(name, type, { fetchFn = fetch, dohUrl = DOH_URL, timeoutMs = 5000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const url = `${dohUrl}?name=${encodeURIComponent(name)}&type=${type}`;
    const res = await fetchFn(url, {
      headers: { accept: "application/dns-json" },
      signal: controller.signal,
    });
    if (!res.ok) throw new Error(`DNS lookup failed (${res.status})`);
    const json = await res.json();
    return (json.Answer || []).filter((a) => a.type === RECORD_TYPES[type]).map((a) => a.data);
  } finally {
    clearTimeout(timer);
  }
}

/** Classify one hostname: "ok" | "none" (no address) | "blocked" | "parked". */
export async function checkHost(host, { parkingIps = new Set(), ...opts } = {}) {
  const [a, aaaa] = await Promise.all([resolve(host, "A", opts), resolve(host, "AAAA", opts)]);
  const addresses = [...a, ...aaaa];
  if (addresses.some((ip) => BLOCKED_ADDRESSES.has(ip))) return "blocked";
  if (addresses.length === 0) return "none";
  if (addresses.some((ip) => parkingIps.has(ip))) return "parked";
  return "ok";
}

/**
 * Decide whether a domain is a usable website and which hostname to open.
 * Tries the bare domain first, then www. (many sites only answer on www).
 * Resolves to { domain, host } where host is null if the domain is rejected.
 */
export async function checkDomain(domain, opts = {}) {
  try {
    const bare = await checkHost(domain, opts);
    if (bare === "ok") return { domain, host: domain, reason: "ok" };
    if (bare !== "none") return { domain, host: null, reason: bare };
    const www = await checkHost(`www.${domain}`, opts);
    return { domain, host: www === "ok" ? `www.${domain}` : null, reason: www };
  } catch (err) {
    return { domain, host: null, reason: "error", error: String(err) };
  }
}

/**
 * Return the first result, IN THE GIVEN ORDER, that passes `isGood`.
 *
 * The checks run in parallel, but we must not simply take whichever finishes
 * first: that would favour domains with fast DNS and break the equal chances.
 * Waiting in order keeps the choice uniform.
 */
export async function firstInOrder(promises, isGood) {
  for (const p of promises) {
    const value = await p;
    if (isGood(value)) return value;
  }
  return null;
}

/**
 * Keep fetching batches of random domains until one passes the checks.
 * getBatch(): Promise<string[]>, check(domain): Promise<{host}>.
 */
export async function findSite({ getBatch, check, maxBatches = 10, onProgress = () => {} }) {
  let checked = 0;
  let errors = 0;
  for (let i = 0; i < maxBatches; i++) {
    const domains = await getBatch();
    const checks = domains.map((d) =>
      check(d).then((r) => {
        checked++;
        if (r.reason === "error") errors++;
        onProgress({ checked, errors });
        return r;
      })
    );
    const hit = await firstInOrder(checks, (r) => r.host !== null);
    if (hit) return { ...hit, checked };
    if (errors === checked) throw new Error("All DNS lookups failed. Is something blocking cloudflare-dns.com?");
  }
  throw new Error(`No working site found after checking ${checked} domains. Try again.`);
}
