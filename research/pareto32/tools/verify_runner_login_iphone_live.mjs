#!/usr/bin/env node
// Verify the live iPhone runner sign-in preview against the committed source.
// This script uses no API key, no credentials and makes no Supabase request.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, "..");
const PAGE_DIR = path.join(PKG, "runner_login_iphone", "site", "public");
const OUT_DIR = path.join(PKG, "audit_runner_login_iphone");
const DEFAULT_URL = "https://pareto32-runner-login-iphone-th8197-preview.freebuff.site";
const SITE_ID = "853e2774-4469-4637-bc06-00f0989382a4";
const APPROVED_APP_SHA256 = "b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a";
const BROWSER_HTML_HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (iPhone; CPU iPhone OS 15_0 like Mac OS X) " +
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Mobile/15E148 Safari/604.1",
  "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
  "Sec-Fetch-Dest": "document",
  "Sec-Fetch-Mode": "navigate",
  "Sec-Fetch-Site": "none",
  "Sec-Fetch-User": "?1",
};
const EXPECTED_CSP =
  "default-src 'none'; script-src 'self'; style-src 'self'; " +
  "connect-src 'self' " +
  "https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token " +
  "https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1/rpc/ " +
  "https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1/reservations; " +
  "img-src 'none'; font-src 'none'; base-uri 'none'; form-action 'none'; " +
  "frame-src 'none'; object-src 'none'; manifest-src 'none'; media-src 'none'; " +
  "worker-src 'none'";

const argv = process.argv.slice(2);
let url = DEFAULT_URL;
let outPath = path.join(OUT_DIR, "live_integrity_report.json");
let logPath = path.join(OUT_DIR, "live_integrity.log");
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === "--url") url = argv[i + 1];
  if (argv[i] === "--out") outPath = argv[i + 1];
  if (argv[i] === "--log") logPath = argv[i + 1];
}
url = url.replace(/\/+$/, "");

const checks = [];
function check(name, pass, detail = "") {
  const item = { name, pass: !!pass, detail: String(detail).slice(0, 400) };
  checks.push(item);
  console.log(`${pass ? "PASS" : "FAIL"} ${name}${detail ? ` :: ${item.detail}` : ""}`);
}

function sha256(bytes) {
  return crypto.createHash("sha256").update(bytes).digest("hex");
}
function sri(bytes) {
  return `sha256-${crypto.createHash("sha256").update(bytes).digest("base64")}`;
}
function formatSourceId(hex) {
  return hex
    .slice(0, 12)
    .toUpperCase()
    .match(/.{1,4}/g)
    .join("-");
}

async function fetchBytes(target, options = {}) {
  const response = await fetch(target, {
    redirect: "error",
    ...options,
    headers: {
      "Cache-Control": "no-cache",
      ...(options.headers || {}),
    },
  });
  const body = Buffer.from(await response.arrayBuffer());
  return { response, body, text: body.toString("utf8"), sha256: sha256(body) };
}

async function main() {
  const local = {};
  for (const name of ["index.html", "app.js", "style.css", "integrity.js", "robots.txt"]) {
    local[name] = fs.readFileSync(path.join(PAGE_DIR, name));
  }
  const localHashes = Object.fromEntries(
    Object.entries(local).map(([name, bytes]) => [name, sha256(bytes)]),
  );

  const root = await fetchBytes(`${url}/`, { headers: BROWSER_HTML_HEADERS });
  const headers = root.response.headers;
  const liveHashes = {
    "index.html": root.sha256,
    "app.js": null,
    "style.css": null,
    "integrity.js": null,
    "robots.txt": null,
  };

  const routes = [
    ["/", "index.html"],
    ["/index.html", "index.html"],
    ["/app.js", "app.js"],
    ["/style.css", "style.css"],
    ["/integrity.js", "integrity.js"],
    ["/robots.txt", "robots.txt"],
  ];
  const routeResults = [];
  for (const [route, name] of routes) {
    const result = route === "/"
      ? root
      : await fetchBytes(`${url}${route}`);
    const digest = result.sha256;
    liveHashes[name] = digest;
    routeResults.push({
      route,
      status: result.response.status,
      bytes: result.body.length,
      sha256: digest,
      matches_committed_source: digest === localHashes[name],
    });
    check(
      `live_route_${route === "/" ? "root" : route.slice(1).replace("/", "_")}_matches_committed_source`,
      result.response.status === 200 && digest === localHashes[name] && result.body.equals(local[name]),
      `status=${result.response.status} sha256=${digest} bytes=${result.body.length}`,
    );
  }

  const html = root.text;
  const appBytes = local["app.js"];
  const styleBytes = local["style.css"];
  const integrityBytes = local["integrity.js"];
  const appHash = sha256(appBytes);
  const styleHash = sha256(styleBytes);
  const integrityHash = sha256(integrityBytes);
  const sourceId = formatSourceId(sha256(Buffer.from(`${appHash}\n${styleHash}\n`, "utf8")));

  check(
    "live_app_js_matches_approved_commit_hash",
    liveHashes["app.js"] === APPROVED_APP_SHA256,
    liveHashes["app.js"],
  );
  check(
    "live_csp_header_exact",
    headers.get("content-security-policy") === EXPECTED_CSP,
    headers.get("content-security-policy") || "missing",
  );
  const metaCsp = html.match(/<meta http-equiv="Content-Security-Policy" content="([^"]+)"/)?.[1] || "";
  check("live_meta_csp_matches_header", metaCsp === headers.get("content-security-policy"), "exact match");
  check(
    "live_security_headers_present",
    (headers.get("cache-control") || "").includes("no-store") &&
      (headers.get("cache-control") || "").includes("no-transform") &&
      headers.get("pragma") === "no-cache" &&
      headers.get("referrer-policy") === "no-referrer" &&
      headers.get("x-content-type-options") === "nosniff" &&
      headers.get("permissions-policy") === "camera=(), microphone=(), geolocation=(), payment=(), usb=()" &&
      headers.get("x-frame-options") === "DENY" &&
      headers.get("strict-transport-security") === "max-age=31536000" &&
      headers.get("cross-origin-resource-policy") === "same-origin" &&
      headers.get("x-permitted-cross-domain-policies") === "none",
    "CSP/no-store+no-transform/referrer/nosniff/permissions/frame/HSTS/CORP",
  );
  check(
    "live_browser_html_not_modified_by_edge",
    root.sha256 === localHashes["index.html"] &&
      !html.includes("cloudflareinsights") &&
      !html.includes("data-cf-beacon") &&
      (headers.get("cache-control") || "").includes("no-transform"),
    `iphone_navigation_sha256=${root.sha256} edge_beacon=absent`,
  );

  const allAssetHeadersOk = routeResults.every((route) => route.status === 200);
  check("live_all_public_routes_return_200", allAssetHeadersOk, routeResults.map((r) => `${r.route}=${r.status}`).join(" "));

  const styleSri = html.match(/<link rel="stylesheet" href="\.\/style\.css" integrity="([^"]+)">/)?.[1] || "";
  const appSri = html.match(/<script src="\.\/app\.js" defer integrity="([^"]+)"><\/script>/)?.[1] || "";
  const integritySri = html.match(/<script src="\.\/integrity\.js" defer integrity="([^"]+)"><\/script>/)?.[1] || "";
  check(
    "live_html_sri_matches_live_assets",
    styleSri === sri(styleBytes) && appSri === sri(appBytes) && integritySri === sri(integrityBytes),
    `app=${appSri} style=${styleSri} integrity=${integritySri}`,
  );
  check(
    "live_integrity_js_pins_live_app_and_style_hashes",
    local["integrity.js"].toString("utf8").includes(`"app.js": "${liveHashes["app.js"]}"`) &&
      local["integrity.js"].toString("utf8").includes(`"style.css": "${liveHashes["style.css"]}"`),
    `app=${liveHashes["app.js"]} style=${liveHashes["style.css"]}`,
  );
  check(
    "live_source_id_matches_live_assets",
    html.includes(`data-source-id="${sourceId}"`),
    `${sourceId} from app.js + style.css hashes`,
  );
  check(
    "live_controls_start_disabled",
    ["publishable-key", "email", "password", "sign-in"].every((id) =>
      new RegExp(`id="${id}"[^>]*\\bdisabled\\b`).test(html),
    ),
    "all four controls disabled in live HTML",
  );
  check(
    "live_robots_disallows_all",
    local["robots.txt"].toString("utf8").includes("Disallow: /"),
    "Disallow: /",
  );

  let writesOk = true;
  const writeResults = [];
  for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
    const res = await fetch(`${url}/`, {
      method,
      body: method === "DELETE" ? undefined : "live-hygiene-check",
      redirect: "error",
      headers: { "Content-Type": "text/plain" },
    });
    const ok =
      res.status === 405 &&
      res.headers.get("allow") === "GET, HEAD" &&
      !res.headers.get("set-cookie");
    writeResults.push(`${method}=${res.status}`);
    if (!ok) writesOk = false;
  }
  check("live_write_methods_rejected_405_without_cookie", writesOk, writeResults.join(" "));

  const head = await fetch(`${url}/`, { method: "HEAD", redirect: "error" });
  const headBody = Buffer.from(await head.arrayBuffer());
  check(
    "live_head_returns_200_empty_body",
    head.status === 200 && headBody.length === 0,
    `status=${head.status} body=${headBody.length}`,
  );

  const blockedPaths = ["/README.md", "/deploy.json", "/worker.js", "/integrity.json", "/missing", "/?x=1"];
  let blockedOk = true;
  const blockedResults = [];
  for (const blocked of blockedPaths) {
    const res = await fetch(`${url}${blocked}`, { redirect: "error", headers: { "Cache-Control": "no-cache" } });
    blockedResults.push(`${blocked}=${res.status}`);
    if (res.status !== 404) blockedOk = false;
  }
  check("live_private_and_unknown_paths_return_404", blockedOk, blockedResults.join(" "));

  const failed = checks.filter((item) => !item.pass);
  const report = {
    checked_utc: new Date().toISOString(),
    purpose:
      "Independently verify the live iPhone runner sign-in preview against committed source hashes",
    environment: "Freebuff Sites preview only; production is not published",
    site_id: SITE_ID,
    url,
    source_id: sourceId,
    approved_commit: "7dae54fdbc0c022a223c30ab461c6f5e85ba7ae3",
    approved_app_js_sha256: APPROVED_APP_SHA256,
    local_hashes: localHashes,
    live_hashes: liveHashes,
    browser_html_delivery: {
      request_user_agent: BROWSER_HTML_HEADERS["User-Agent"],
      matches_committed_index_html: root.sha256 === localHashes["index.html"],
      edge_beacon_absent: !html.includes("cloudflareinsights") && !html.includes("data-cf-beacon"),
    },
    live_headers: {
      "content-type": headers.get("content-type"),
      "content-security-policy": headers.get("content-security-policy"),
      "cache-control": headers.get("cache-control"),
      "pragma": headers.get("pragma"),
      "referrer-policy": headers.get("referrer-policy"),
      "x-content-type-options": headers.get("x-content-type-options"),
      "permissions-policy": headers.get("permissions-policy"),
      "x-frame-options": headers.get("x-frame-options"),
      "strict-transport-security": headers.get("strict-transport-security"),
      "cross-origin-resource-policy": headers.get("cross-origin-resource-policy"),
      "x-permitted-cross-domain-policies": headers.get("x-permitted-cross-domain-policies"),
    },
    route_results: routeResults,
    live_auth_login_tested: false,
    live_project_mutated: false,
    live_supabase_requests_made: false,
    live_reservations_created: 0,
    warning:
      "Research only. NO BET. No real reservation, account change, password reset, production change, paid service, ATS work or token output.",
    summary: {
      status: failed.length === 0 ? "PASS" : "FAIL",
      total: checks.length,
      passed: checks.length - failed.length,
      failed: failed.length,
      source_id: sourceId,
    },
    checks,
  };

  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.mkdirSync(path.dirname(logPath), { recursive: true });
  fs.writeFileSync(outPath, `${JSON.stringify(report, null, 2)}\n`);
  const logLines = [
    `runner login iphone live integrity ${report.checked_utc}`,
    `url=${url}`,
    `source_id=${sourceId}`,
    ...checks.map((item) => `${item.pass ? "PASS" : "FAIL"} ${item.name}${item.detail ? ` :: ${item.detail}` : ""}`),
    JSON.stringify(report.summary),
  ];
  fs.writeFileSync(logPath, `${logLines.join("\n")}\n`);
  console.log(JSON.stringify(report.summary));
  process.exitCode = failed.length === 0 ? 0 : 1;
}

main().catch((error) => {
  console.error(`LIVE_VERIFY_ERROR ${error && error.stack ? error.stack : error}`);
  process.exitCode = 2;
});
