import { checkDomain, findSite } from "./lib.js";

const $ = (id) => document.getElementById(id);
const els = {
  go: $("go"), again: $("again"), status: $("status"), result: $("result"),
  host: $("host"), visit: $("visit"), report: $("report"), auto: $("auto"),
};

let parkingIps = new Set();
let current = null;
let busy = false;
let parkingReady;

// Remember the "go straight there" choice in this browser.
try { els.auto.checked = localStorage.getItem("auto") === "1"; } catch {}
els.auto.addEventListener("change", () => {
  try { localStorage.setItem("auto", els.auto.checked ? "1" : "0"); } catch {}
});

async function loadParking() {
  try {
    const res = await fetch("parking.json");
    if (res.ok) parkingIps = new Set((await res.json()).ips || []);
  } catch {}
}

async function getBatch() {
  const res = await fetch("api/random?n=10");
  if (res.status === 429) throw new Error("Too many requests. Wait a moment and try again.");
  if (!res.ok) throw new Error(`Server error (${res.status}).`);
  return (await res.json()).domains;
}

async function pick() {
  if (busy) return;
  busy = true;
  await parkingReady; // so the very first pick also skips parking IPs
  els.go.disabled = els.again.disabled = true;
  els.result.hidden = true;
  els.status.textContent = "Rolling the dice…";
  let done = false;
  try {
    const site = await findSite({
      getBatch,
      check: (d) => checkDomain(d, { parkingIps }),
      // Checks still running after the pick shouldn't overwrite the final status.
      onProgress: ({ checked }) => { if (!done) els.status.textContent = `Checked ${checked} domains…`; },
    });
    done = true;
    current = site;
    // Plain http:// on purpose: browsers upgrade to HTTPS when the site supports
    // it, and HTTP-only sites still open (after the browser's own warning).
    const url = `http://${site.host}/`;
    if (els.auto.checked) {
      els.status.textContent = `Going to ${site.host}…`;
      window.location.assign(url);
      return;
    }
    els.host.textContent = site.host;
    els.visit.href = url;
    els.report.disabled = false;
    els.report.textContent = "Report this site";
    els.status.textContent = `Found after checking ${site.checked} domain${site.checked === 1 ? "" : "s"}.`;
    els.result.hidden = false;
  } catch (err) {
    done = true;
    els.status.textContent = err.message;
  } finally {
    busy = false;
    els.go.disabled = els.again.disabled = false;
  }
}

async function report() {
  if (!current) return;
  const reason = prompt(`What's wrong with ${current.host}? (optional)`);
  if (reason === null) return;
  els.report.disabled = true;
  try {
    const res = await fetch("api/report", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ domain: current.domain, reason: reason || null }),
    });
    els.report.textContent = res.ok ? "Thanks, reported." : "Couldn't send the report.";
  } catch {
    els.report.textContent = "Couldn't send the report.";
  }
}

els.go.addEventListener("click", pick);
els.again.addEventListener("click", pick);
els.report.addEventListener("click", report);
parkingReady = loadParking();
