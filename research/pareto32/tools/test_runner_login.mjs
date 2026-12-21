#!/usr/bin/env node
// Headless-browser audit for the temporary Pareto 3.2 runner sign-in page.
//
// The page under test talks only to the pinned staging Supabase origin. This
// harness intercepts that origin in Playwright with synthetic responses, so it
// makes zero live credential requests, zero live writes and zero reservations.
// It also runs read-only live CORS/JWKS probes without any API key.
//
// The harness never writes passwords, publishable keys or tokens to disk.
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, "..");
const PAGE_DIR = path.join(PKG, "runner_login");
const OUT_DIR = path.join(PKG, "audit_runner_login");
const SUPABASE_ORIGIN = "https://lsedvcyicbsjtehtnqox.supabase.co";
const AUTH_ENDPOINT = `${SUPABASE_ORIGIN}/auth/v1/token?grant_type=password`;
const RPC_BASE = `${SUPABASE_ORIGIN}/rest/v1/rpc/`;
const TABLE_ENDPOINT = `${SUPABASE_ORIGIN}/rest/v1/reservations?select=season,week&limit=1`;

const argv = process.argv.slice(2);
let outPath = path.join(OUT_DIR, "runner_login_audit.json");
let logPath = path.join(OUT_DIR, "runner_login_audit.log");
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === "--out") outPath = argv[i + 1];
  if (argv[i] === "--log") logPath = argv[i + 1];
}

const PW_MODULE = process.env.P32_PLAYWRIGHT_MODULE || "/tmp/p32-login-test/node_modules/playwright";
const require = createRequire(import.meta.url);
const { chromium } = require(PW_MODULE);

const DUMMY_KEY = "sb_publishable_test_only_public_key_0000000000000000";
const DUMMY_NON_PUBLISHABLE_KEY = ["sb", "secret", "test", "only", "never", "use", "0000000000000000"].join("_");
const DUMMY_EMAIL = "runner@example.invalid";
const DUMMY_PASSWORD = "test-only-password-not-real-9f3c";
const DUMMY_SUB = "8ccaa7af-909f-44e7-84cb-67cdccb56be6";
const DUMMY_REFRESH = "test-only-refresh-token-not-real-7c2e";
const GOOD_TOKEN = makeJwt(
  { alg: "ES256", kid: "test-kid", typ: "JWT" },
  {
    iss: `${SUPABASE_ORIGIN}/auth/v1`,
    aud: "authenticated",
    exp: Math.floor(Date.now() / 1000) + 3600,
    iat: Math.floor(Date.now() / 1000),
    sub: DUMMY_SUB,
    role: "pareto32_custody_runner",
    aal: "aal1",
    session_id: "4b938a09-5372-4177-a314-cfa292099ea2",
    email: DUMMY_EMAIL,
    phone: "",
    is_anonymous: false,
    app_metadata: { provider: "email", providers: ["email"] },
    user_metadata: {},
    amr: [{ method: "password", timestamp: Math.floor(Date.now() / 1000) }],
  },
);
const AUTH_ONLY_TOKEN = makeJwt(
  { alg: "ES256", kid: "test-kid", typ: "JWT" },
  {
    iss: `${SUPABASE_ORIGIN}/auth/v1`,
    aud: "authenticated",
    exp: Math.floor(Date.now() / 1000) + 3600,
    iat: Math.floor(Date.now() / 1000),
    sub: DUMMY_SUB,
    role: "authenticated",
    is_anonymous: false,
  },
);
const EXPIRED_TOKEN = makeJwt(
  { alg: "ES256", kid: "test-kid", typ: "JWT" },
  {
    iss: `${SUPABASE_ORIGIN}/auth/v1`,
    aud: "authenticated",
    exp: Math.floor(Date.now() / 1000) - 30,
    iat: Math.floor(Date.now() / 1000) - 3630,
    sub: DUMMY_SUB,
    role: "pareto32_custody_runner",
    is_anonymous: false,
  },
);
const HS256_TOKEN = makeJwt(
  { alg: "HS256", kid: "legacy-test-kid", typ: "JWT" },
  {
    iss: `${SUPABASE_ORIGIN}/auth/v1`,
    aud: "authenticated",
    exp: Math.floor(Date.now() / 1000) + 3600,
    sub: DUMMY_SUB,
    role: "pareto32_custody_runner",
    is_anonymous: false,
  },
);

const checks = [];
let ORIGIN = "";
let liveProbes = null;
function check(name, pass, detail = "") {
  const item = { name, pass: !!pass, detail: String(detail).slice(0, 300) };
  checks.push(item);
  console.log(`${pass ? "PASS" : "FAIL"} ${name}${detail ? ` :: ${item.detail}` : ""}`);
}

function b64url(value) {
  return Buffer.from(value, "utf8").toString("base64url");
}

function makeJwt(header, payload) {
  return `${b64url(JSON.stringify(header))}.${b64url(JSON.stringify(payload))}.${b64url("synthetic-signature")}`;
}

function corsHeaders(requestedHeaders = "") {
  return {
    "access-control-allow-origin": "*",
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "access-control-allow-headers":
      requestedHeaders ||
      "apikey, authorization, content-type, accept-profile, content-profile",
    "access-control-max-age": "600",
  };
}

function defaultMock(overrides = {}) {
  return {
    authStatus: 200,
    authBody: {
      access_token: GOOD_TOKEN,
      refresh_token: DUMMY_REFRESH,
      token_type: "bearer",
      expires_in: 3600,
      user: { id: DUMMY_SUB, email: DUMMY_EMAIL },
    },
    timeStatus: 200,
    timeBody: {
      protocol: "pareto32-custody-v1",
      server_now: "2026-12-21T16:10:00.123456+00:00",
    },
    reservationStatus: 200,
    reservationBody: null,
    tableStatus: 401,
    tableBody: { code: "42501", message: "permission denied for table reservations" },
    failAuthNetwork: false,
    throwAuthOnRoute: false,
    ...overrides,
  };
}

async function installMock(page, config) {
  const all = [];
  await page.route(`${SUPABASE_ORIGIN}/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const method = req.method();
    const headers = { ...req.headers() };
    const body = method === "GET" || method === "HEAD" ? null : req.postData();
    const record = {
      method,
      url: req.url(),
      path: url.pathname,
      search: url.search,
      headers,
      body,
    };
    if (method === "OPTIONS") {
      all.push({ ...record, preflight: true });
      await route.fulfill({
        status: 204,
        headers: corsHeaders(headers["access-control-request-headers"] || ""),
      });
      return;
    }
    all.push({ ...record, preflight: false });

    if (config.failAuthNetwork && url.pathname === "/auth/v1/token") {
      await route.abort("failed");
      return;
    }
    if (config.throwAuthOnRoute && url.pathname === "/auth/v1/token") {
      await route.abort("timedout");
      return;
    }

    let status = 599;
    let respBody = { unexpected_path: true };
    if (url.pathname === "/auth/v1/token") {
      status = config.authStatus;
      respBody = config.authBody;
    } else if (url.pathname === "/rest/v1/rpc/pareto32_server_time") {
      status = config.timeStatus;
      respBody = config.timeBody;
    } else if (url.pathname === "/rest/v1/rpc/pareto32_get_reservation") {
      status = config.reservationStatus;
      respBody = config.reservationBody;
    } else if (url.pathname === "/rest/v1/reservations") {
      status = config.tableStatus;
      respBody = config.tableBody;
    }
    await route.fulfill({
      status,
      headers: { ...corsHeaders(), "content-type": "application/json" },
      body: respBody === null ? "" : JSON.stringify(respBody),
    });
  });
  return {
    all,
    nonPreflight: () => all.filter((r) => !r.preflight),
  };
}

async function openPage(context, config = defaultMock()) {
  const page = await context.newPage();
  const consoleMessages = [];
  const pageErrors = [];
  page.on("console", (msg) => consoleMessages.push({ type: msg.type(), text: msg.text() }));
  page.on("pageerror", (err) => pageErrors.push(String(err && err.message ? err.message : err)));
  const network = await installMock(page, config);
  await page.goto(`${ORIGIN}/`, { waitUntil: "load" });
  return { page, consoleMessages, pageErrors, network };
}

async function fillCredentials(page, { key = DUMMY_KEY, email = DUMMY_EMAIL, password = DUMMY_PASSWORD } = {}) {
  await page.fill("#publishable-key", key);
  await page.fill("#email", email);
  await page.fill("#password", password);
  await page.click("#sign-in");
}

async function waitStatus(page, expected) {
  await page.waitForFunction(
    (wanted) => document.getElementById("status")?.textContent === wanted,
    expected,
    { timeout: 10000 },
  );
}

async function storageSnapshot(page) {
  return page.evaluate(() => ({
    localStorageKeys: Object.keys(window.localStorage),
    sessionStorageKeys: Object.keys(window.sessionStorage),
    cookie: document.cookie,
    inlineFlag: window.__inline_ran === true,
  }));
}

function noSecretInText(text, secrets) {
  return secrets.every((secret) => !text.includes(secret));
}

function allConsoleSafe(consoleMessages, secrets) {
  return consoleMessages.every((m) => noSecretInText(m.text, secrets));
}

function parsedBody(req) {
  try {
    return JSON.parse(req.body);
  } catch {
    return null;
  }
}

async function runLiveReadOnlyProbes() {
  const probes = {};
  async function options(pathname, method, headers) {
    const res = await fetch(`${SUPABASE_ORIGIN}${pathname}`, {
      method: "OPTIONS",
      headers: {
        Origin: "https://runner-login.invalid",
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": headers,
      },
    });
    return {
      status: res.status,
      allowOrigin: res.headers.get("access-control-allow-origin") || "",
      allowMethods: res.headers.get("access-control-allow-methods") || "",
      allowHeaders: res.headers.get("access-control-allow-headers") || "",
    };
  }
  try {
    probes.auth_token_preflight = await options(
      "/auth/v1/token",
      "POST",
      "apikey,content-type",
    );
    probes.rpc_preflight = await options(
      "/rest/v1/rpc/pareto32_server_time",
      "POST",
      "apikey,authorization,content-type,content-profile,accept-profile",
    );
    probes.table_preflight = await options(
      "/rest/v1/reservations",
      "GET",
      "apikey,authorization,accept-profile",
    );
    const jwksRes = await fetch(`${SUPABASE_ORIGIN}/auth/v1/.well-known/jwks.json`);
    const jwks = await jwksRes.json();
    const keys = Array.isArray(jwks.keys) ? jwks.keys : [];
    probes.jwks = {
      status: jwksRes.status,
      keyCount: keys.length,
      algs: keys.map((k) => k.alg),
      kids: keys.map((k) => k.kid),
    };
  } catch (error) {
    probes.error = `${error.name}: ${error.message}`;
  }
  return probes;
}

async function run() {
  const server = spawn(
    "python3",
    [path.join(PAGE_DIR, "serve.py"), "--host", "127.0.0.1", "--port", "0"],
    { stdio: ["ignore", "pipe", "pipe"] },
  );
  let serverErr = "";
  server.stderr.on("data", (chunk) => {
    serverErr += chunk.toString("utf8");
  });
  const port = await new Promise((resolve, reject) => {
    let out = "";
    const timer = setTimeout(() => reject(new Error("server start timeout")), 10000);
    server.stdout.on("data", (chunk) => {
      out += chunk.toString("utf8");
      const match = out.match(/RUNNER_LOGIN_PORT=(\d+)/);
      if (match) {
        clearTimeout(timer);
        resolve(Number(match[1]));
      }
    });
    server.on("exit", (code) => {
      clearTimeout(timer);
      reject(new Error(`server exited ${code}`));
    });
  });
  ORIGIN = `http://127.0.0.1:${port}`;
  let browser = null;
  let context = null;

  try {
    browser = await chromium.launch({ headless: true });
    context = await browser.newContext({
      serviceWorkers: "block",
      viewport: { width: 1024, height: 900 },
    });
    // 1. Static hygiene, headers and static server behavior.
    const htmlRes = await fetch(`${ORIGIN}/`);
    const html = await htmlRes.text();
    const appJs = fs.readFileSync(path.join(PAGE_DIR, "app.js"), "utf8");
    const styleCss = fs.readFileSync(path.join(PAGE_DIR, "style.css"), "utf8");
    const robots = await (await fetch(`${ORIGIN}/robots.txt`)).text();
    const headerCsp = htmlRes.headers.get("content-security-policy") || "";
    const metaMatch = html.match(/<meta http-equiv="Content-Security-Policy" content="([^"]+)"/);
    const metaCsp = metaMatch ? metaMatch[1] : "";
    check("page_served_http_200", htmlRes.status === 200, `status=${htmlRes.status}`);
    check("csp_header_present_and_strict", headerCsp.includes("default-src 'none'") && headerCsp.includes("script-src 'self'") && headerCsp.includes("form-action 'none'"), `length=${headerCsp.length}`);
    check("csp_meta_matches_header", metaCsp === headerCsp, metaCsp === headerCsp ? "identical" : "different");
    check("csp_connect_src_pins_only_three_supabase_paths", headerCsp.includes(`connect-src ${AUTH_ENDPOINT.replace("?grant_type=password", "")} ${RPC_BASE} ${TABLE_ENDPOINT.replace("?select=season,week&limit=1", "")}`), "auth + rpc + reservations only");
    const cacheControl = htmlRes.headers.get("cache-control") || "";
    const referrerPolicy = htmlRes.headers.get("referrer-policy") || "";
    const contentTypeOptions = htmlRes.headers.get("x-content-type-options") || "";
    const permissionsPolicy = htmlRes.headers.get("permissions-policy") || "";
    check("security_headers_present", cacheControl.includes("no-store") && referrerPolicy === "no-referrer" && contentTypeOptions === "nosniff" && permissionsPolicy.includes("camera=()"), "cache/referrer/nosniff/permissions");
    check("page_has_no_form_and_no_inline_script", !/<form\b/i.test(html) && !/<script(?![^>]*\bsrc=)[^>]*>/i.test(html) && !/<style\b/i.test(html) && !/\son[a-z]+\s*=/i.test(html), "no form, inline script, inline style or inline handlers");
    check("password_and_key_inputs_are_masked", /id="publishable-key"[^>]*type="password"/.test(html) && /id="password"[^>]*type="password"/.test(html), "both masked");
    check("button_is_type_button", /<button[^>]*id="sign-in"[^>]*type="button"/.test(html), "no implicit submit");
    check("app_js_has_no_logging_storage_or_dom_sinks", !/\bconsole\s*\./.test(appJs) && !/localStorage|sessionStorage|document\.cookie|innerHTML|eval\s*\(|new\s+Function|XMLHttpRequest|WebSocket|sendBeacon/.test(appJs), "no logs/storage/sinks");
    check("app_js_pins_exact_endpoints", appJs.includes('const AUTH_ENDPOINT = `${SUPABASE_ORIGIN}/auth/v1/token?grant_type=password`;') && appJs.includes('const RPC_ENDPOINT_BASE = `${SUPABASE_ORIGIN}/rest/v1/rpc/`;') && appJs.includes('const TABLE_ENDPOINT = `${SUPABASE_ORIGIN}/rest/v1/reservations?select=season,week&limit=1`;'), "constant strings");
    check("style_css_loaded_and_nonempty", styleCss.length > 500 && (await fetch(`${ORIGIN}/style.css`)).status === 200, `bytes=${styleCss.length}`);
    check("robots_disallows_all", robots.includes("Disallow: /"), "noindex");
    const postRes = await fetch(`${ORIGIN}/`, { method: "POST", body: "should=not-be-accepted" });
    check("server_rejects_post_with_405", postRes.status === 405 && !postRes.headers.get("set-cookie"), `status=${postRes.status}`);
    const missingRes = await fetch(`${ORIGIN}/missing`);
    check("server_returns_404_for_unknown_path", missingRes.status === 404, `status=${missingRes.status}`);

    // 2. Non-publishable keys are rejected before any network request.
    {
      const { page, network, pageErrors, consoleMessages } = await openPage(context);
      await fillCredentials(page, { key: DUMMY_NON_PUBLISHABLE_KEY });
      await waitStatus(page, "KEY_NOT_PUBLISHABLE");
      const afterSecret = await page.inputValue("#publishable-key");
      const secretInDom = (await page.content()).includes(DUMMY_NON_PUBLISHABLE_KEY);
      const anonJwt = `${b64url(JSON.stringify({ alg: "HS256", typ: "JWT" }))}.${b64url(JSON.stringify({ role: "anon" }))}.sig`;
      await fillCredentials(page, { key: anonJwt });
      await waitStatus(page, "KEY_NOT_PUBLISHABLE");
      const legacyInDom = (await page.content()).includes(anonJwt);
      check("secret_key_rejected_before_network", network.nonPreflight().length === 0, `requests=${network.nonPreflight().length}`);
      check("legacy_anon_jwt_rejected_before_network", network.nonPreflight().length === 0, `requests=${network.nonPreflight().length}`);
      check("secret_key_cleared_and_not_in_dom", afterSecret === "" && !secretInDom, "cleared");
      check("legacy_key_cleared_and_not_in_dom", (await page.inputValue("#publishable-key")) === "" && !legacyInDom, "cleared");
      check("password_cleared_after_key_reject", (await page.inputValue("#password")) === "", "cleared");
      check("key_reject_has_no_page_errors", pageErrors.length === 0 && allConsoleSafe(consoleMessages, [DUMMY_PASSWORD, GOOD_TOKEN]), `errors=${pageErrors.length}`);
      await page.close();
    }

    // 3. Missing or invalid input is rejected before any network request.
    {
      const { page, network, pageErrors } = await openPage(context);
      await fillCredentials(page, { password: "" });
      await waitStatus(page, "AUTH_INVALID_INPUT");
      const emptyPassCleared = (await page.inputValue("#password")) === "";
      await fillCredentials(page, { email: "not-an-email", password: DUMMY_PASSWORD });
      await waitStatus(page, "AUTH_INVALID_INPUT");
      check("empty_password_rejected_before_network", network.nonPreflight().length === 0 && emptyPassCleared, `requests=${network.nonPreflight().length}`);
      check("invalid_email_rejected_before_network", network.nonPreflight().length === 0 && (await page.inputValue("#password")) === "", `requests=${network.nonPreflight().length}`);
      check("input_reject_has_no_page_errors", pageErrors.length === 0, `errors=${pageErrors.length}`);
      await page.close();
    }

    // 4. Invalid credentials: only the auth endpoint receives the email/password; no raw error is shown.
    {
      const config = defaultMock({
        authStatus: 400,
        authBody: {
          code: 400,
          error_code: "invalid_credentials",
          msg: "Invalid login credentials: should-never-appear",
          email: DUMMY_EMAIL,
        },
      });
      const { page, network, pageErrors, consoleMessages } = await openPage(context, config);
      await fillCredentials(page);
      await waitStatus(page, "AUTH_INVALID_CREDENTIALS");
      const reqs = network.nonPreflight();
      const req = reqs[0];
      const body = req ? parsedBody(req) : null;
      const bodyText = await page.locator("body").innerText();
      const content = await page.content();
      const storage = await storageSnapshot(page);
      check("invalid_credentials_single_auth_request", reqs.length === 1, `requests=${reqs.length}`);
      check("auth_request_exact_method_url_query", req && req.method === "POST" && req.url === AUTH_ENDPOINT, req ? `${req.method} ${req.path}${req.search}` : "missing");
      check("auth_request_publishable_key_only_in_apikey", req && req.headers.apikey === DUMMY_KEY && !Object.prototype.hasOwnProperty.call(req.headers, "authorization"), "apikey only");
      check("auth_request_no_referer_or_cookie", req && !req.headers.referer && !req.headers.cookie, "no referer/cookie");
      check("auth_request_body_only_email_password", body && Object.keys(body).sort().join(",") === "email,password" && body.email === DUMMY_EMAIL && body.password === DUMMY_PASSWORD, "exact fields");
      check("auth_error_shows_code_only", (await page.locator("#status").innerText()) === "AUTH_INVALID_CREDENTIALS" && !bodyText.includes("should-never-appear") && !bodyText.includes(DUMMY_EMAIL), "no raw message/email");
      check("auth_error_no_secret_in_dom_or_url", noSecretInText(content + bodyText + page.url(), [DUMMY_PASSWORD, GOOD_TOKEN, DUMMY_REFRESH, "should-never-appear"]), "clean");
      check("auth_error_password_cleared", (await page.inputValue("#password")) === "", "cleared");
      check("auth_error_no_storage_or_cookie", storage.localStorageKeys.length === 0 && storage.sessionStorageKeys.length === 0 && storage.cookie === "", "empty");
      check("auth_error_no_page_errors_or_secret_logs", pageErrors.length === 0 && allConsoleSafe(consoleMessages, [DUMMY_PASSWORD, GOOD_TOKEN, DUMMY_REFRESH]), `errors=${pageErrors.length} console=${consoleMessages.length}`);
      await page.close();
    }

    // 5. Rate limit error mapping.
    {
      const { page, network } = await openPage(context, defaultMock({
        authStatus: 429,
        authBody: { code: 429, error_code: "over_request_rate_limit", msg: "Rate limit exceeded" },
      }));
      await fillCredentials(page);
      await waitStatus(page, "AUTH_RATE_LIMITED");
      check("rate_limit_maps_to_auth_rate_limited", (await page.locator("#status").innerText()) === "AUTH_RATE_LIMITED" && network.nonPreflight().length === 1, `requests=${network.nonPreflight().length}`);
      await page.close();
    }

    // 6. Auth success without the hook role is rejected and no RPC is called.
    {
      const { page, network, pageErrors, consoleMessages } = await openPage(context, defaultMock({
        authBody: { access_token: AUTH_ONLY_TOKEN, refresh_token: DUMMY_REFRESH, token_type: "bearer" },
      }));
      await fillCredentials(page);
      await waitStatus(page, "AUTH_ROLE_REJECTED");
      const content = await page.content();
      const bodyText = await page.locator("body").innerText();
      check("normal_authenticated_role_rejected", (await page.locator("#status").innerText()) === "AUTH_ROLE_REJECTED" && network.nonPreflight().length === 1, `requests=${network.nonPreflight().length}`);
      check("wrong_role_token_not_displayed", noSecretInText(content + bodyText, [AUTH_ONLY_TOKEN, DUMMY_PASSWORD, DUMMY_REFRESH]), "clean");
      check("wrong_role_no_page_errors", pageErrors.length === 0 && allConsoleSafe(consoleMessages, [AUTH_ONLY_TOKEN, DUMMY_PASSWORD]), `errors=${pageErrors.length}`);
      await page.close();
    }

    // 7. Expired runner token is rejected and no RPC is called.
    {
      const { page, network } = await openPage(context, defaultMock({
        authBody: { access_token: EXPIRED_TOKEN, refresh_token: DUMMY_REFRESH, token_type: "bearer" },
      }));
      await fillCredentials(page);
      await waitStatus(page, "AUTH_TOKEN_EXPIRED");
      check("expired_runner_token_rejected", (await page.locator("#status").innerText()) === "AUTH_TOKEN_EXPIRED" && network.nonPreflight().length === 1, `requests=${network.nonPreflight().length}`);
      await page.close();
    }

    // 8. HS256 legacy token is rejected by the page algorithm requirement.
    {
      const { page, network } = await openPage(context, defaultMock({
        authBody: { access_token: HS256_TOKEN, refresh_token: DUMMY_REFRESH, token_type: "bearer" },
      }));
      await fillCredentials(page);
      await waitStatus(page, "AUTH_ROLE_REJECTED");
      check("hs256_token_rejected", (await page.locator("#status").innerText()) === "AUTH_ROLE_REJECTED" && network.nonPreflight().length === 1, `requests=${network.nonPreflight().length}`);
      await page.close();
    }

    // 9. Malformed success body is rejected.
    {
      const { page, network } = await openPage(context, defaultMock({ authBody: {}, authStatus: 200 }));
      await fillCredentials(page);
      await waitStatus(page, "AUTH_RESPONSE_INVALID");
      check("malformed_auth_body_rejected", (await page.locator("#status").innerText()) === "AUTH_RESPONSE_INVALID" && network.nonPreflight().length === 1, `requests=${network.nonPreflight().length}`);
      await page.close();
    }

    // 10. Full success: auth, two read-only RPCs, and denied table read.
    {
      const config = defaultMock({
        reservationBody: {
          season: 2026,
          week: 16,
          collector: "SHOULD_NEVER_BE_DISPLAYED",
        },
      });
      const { page, network, pageErrors, consoleMessages } = await openPage(context, config);
      await fillCredentials(page);
      await waitStatus(page, "RUNNER_VERIFIED");
      const reqs = network.nonPreflight();
      const [authReq, timeReq, getReq, tableReq] = reqs;
      const bodyText = await page.locator("body").innerText();
      const content = await page.content();
      const storage = await storageSnapshot(page);
      const secrets = [DUMMY_PASSWORD, GOOD_TOKEN, DUMMY_REFRESH, DUMMY_KEY];
      check("runner_verified_status", (await page.locator("#status").innerText()) === "RUNNER_VERIFIED", "RUNNER_VERIFIED");
      check("success_exact_request_count_and_sequence", reqs.length === 4 &&
        reqs[0]?.method === "POST" && reqs[0]?.path === "/auth/v1/token" && reqs[0]?.search === "?grant_type=password" &&
        reqs[1]?.method === "POST" && reqs[1]?.path === "/rest/v1/rpc/pareto32_server_time" &&
        reqs[2]?.method === "POST" && reqs[2]?.path === "/rest/v1/rpc/pareto32_get_reservation" &&
        reqs[3]?.method === "GET" && reqs[3]?.path === "/rest/v1/reservations" && reqs[3]?.search === "?select=season,week&limit=1",
        reqs.map((r) => `${r.method} ${r.path}`).join(" | "));
      check("all_requests_same_pinned_origin", reqs.every((r) => r.url.startsWith(`${SUPABASE_ORIGIN}/`)), `count=${reqs.length}`);
      check("no_write_rpc_or_table_mutation", reqs.every((r) => !r.path.includes("reserve_first_lock") && !r.path.includes("require_binding")) && reqs.filter((r) => r.path === "/rest/v1/reservations").every((r) => r.method === "GET"), "read-only verification");
      check("auth_request_exact_payload_and_headers", authReq && authReq.headers.apikey === DUMMY_KEY && !authReq.headers.authorization && parsedBody(authReq)?.email === DUMMY_EMAIL && parsedBody(authReq)?.password === DUMMY_PASSWORD && Object.keys(parsedBody(authReq) || {}).sort().join(",") === "email,password", "email+password only");
      check("rpc_server_time_headers_and_body", timeReq && timeReq.headers.apikey === DUMMY_KEY && timeReq.headers.authorization === `Bearer ${GOOD_TOKEN}` && timeReq.headers["content-profile"] === "pareto32_custody" && timeReq.headers["accept-profile"] === "pareto32_custody" && parsedBody(timeReq) && Object.keys(parsedBody(timeReq)).length === 0, "profiles+auth+empty body");
      check("rpc_get_reservation_read_only_body", getReq && getReq.headers.authorization === `Bearer ${GOOD_TOKEN}` && parsedBody(getReq)?.p_season === 2026 && parsedBody(getReq)?.p_week === 16 && Object.keys(parsedBody(getReq) || {}).sort().join(",") === "p_season,p_week", "season=2026 week=16");
      check("table_denial_request_uses_profile_and_bearer", tableReq && tableReq.headers.authorization === `Bearer ${GOOD_TOKEN}` && tableReq.headers["accept-profile"] === "pareto32_custody" && tableReq.headers.apikey === DUMMY_KEY && tableReq.body === null, "GET only");
      check("secrets_not_in_any_request_url", reqs.every((r) => noSecretInText(r.url, [DUMMY_PASSWORD, GOOD_TOKEN, DUMMY_REFRESH, DUMMY_KEY])), "no URL leakage");
      check("password_email_key_cleared_after_success", (await page.inputValue("#password")) === "" && (await page.inputValue("#email")) === "" && (await page.inputValue("#publishable-key")) === "", "all cleared");
      check("success_only_code_status_displayed", bodyText.trim().endsWith("IDLE") === false && (await page.locator("#status").innerText()) === "RUNNER_VERIFIED" && !bodyText.includes("SHOULD_NEVER_BE_DISPLAYED") && !bodyText.includes("16:10:00") && !bodyText.includes("protocol"), "no response data");
      check("success_no_secret_in_dom_html_or_url", noSecretInText(content + bodyText + page.url(), [...secrets, "SHOULD_NEVER_BE_DISPLAYED", "16:10:00"]), "clean");
      check("success_no_storage_cookie_or_global_inline", storage.localStorageKeys.length === 0 && storage.sessionStorageKeys.length === 0 && storage.cookie === "" && storage.inlineFlag === false, "empty");
      check("success_url_unchanged", page.url() === `${ORIGIN}/`, page.url());
      check("success_no_page_errors_or_secret_logs", pageErrors.length === 0 && allConsoleSafe(consoleMessages, [...secrets, "SHOULD_NEVER_BE_DISPLAYED"]), `errors=${pageErrors.length} console=${consoleMessages.length}`);
      await page.close();
    }

    // 11. Too-wide table permission must be reported, not accepted.
    {
      const { page, network } = await openPage(context, defaultMock({ tableStatus: 200, tableBody: [] }));
      await fillCredentials(page);
      await waitStatus(page, "PERMISSION_NOT_RESTRICTED");
      check("table_select_allowed_is_reported", (await page.locator("#status").innerText()) === "PERMISSION_NOT_RESTRICTED" && network.nonPreflight().length === 4, `requests=${network.nonPreflight().length}`);
      await page.close();
    }

    // 12. Missing exposed schema is reported.
    {
      const { page, network } = await openPage(context, defaultMock({
        tableStatus: 406,
        tableBody: { code: "PGRST106", message: "The schema must be one of the following: public" },
      }));
      await fillCredentials(page);
      await waitStatus(page, "SCHEMA_NOT_EXPOSED");
      check("unexposed_schema_is_reported", (await page.locator("#status").innerText()) === "SCHEMA_NOT_EXPOSED" && network.nonPreflight().length === 4, `requests=${network.nonPreflight().length}`);
      await page.close();
    }

    // 13. Denied server_time RPC stops the flow.
    {
      const { page, network } = await openPage(context, defaultMock({
        timeStatus: 401,
        timeBody: { message: "permission denied" },
      }));
      await fillCredentials(page);
      await waitStatus(page, "RPC_DENIED");
      const reqs = network.nonPreflight();
      check("server_time_denied_stops_flow", (await page.locator("#status").innerText()) === "RPC_DENIED" && reqs.length === 2 && reqs[1]?.path === "/rest/v1/rpc/pareto32_server_time", `requests=${reqs.length}`);
      await page.close();
    }

    // 14. Denied get_reservation RPC stops before table check.
    {
      const { page, network } = await openPage(context, defaultMock({
        reservationStatus: 403,
        reservationBody: { message: "permission denied" },
      }));
      await fillCredentials(page);
      await waitStatus(page, "RPC_DENIED");
      const reqs = network.nonPreflight();
      check("get_reservation_denied_stops_before_table", (await page.locator("#status").innerText()) === "RPC_DENIED" && reqs.length === 3 && reqs[2]?.path === "/rest/v1/rpc/pareto32_get_reservation", `requests=${reqs.length}`);
      await page.close();
    }

    // 15. Auth network failure maps to a stable code and clears the password.
    {
      const { page, pageErrors, consoleMessages } = await openPage(context, defaultMock({ failAuthNetwork: true }));
      await fillCredentials(page);
      await waitStatus(page, "AUTH_NETWORK_ERROR");
      check("auth_network_failure_maps_to_code", (await page.locator("#status").innerText()) === "AUTH_NETWORK_ERROR", "AUTH_NETWORK_ERROR");
      check("auth_network_failure_clears_password", (await page.inputValue("#password")) === "" && pageErrors.length === 0 && allConsoleSafe(consoleMessages, [DUMMY_PASSWORD, GOOD_TOKEN]), `errors=${pageErrors.length}`);
      await page.close();
    }

    // 16. CSP blocks wrong hosts, wrong Supabase paths and inline script injection.
    {
      const { page, network, pageErrors } = await openPage(context);
      const cspProbe = await page.evaluate(async () => {
        const out = {};
        try {
          await fetch("https://example.invalid/");
          out.external = "allowed";
        } catch {
          out.external = "blocked";
        }
        try {
          await fetch("https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/settings", {
            headers: { apikey: "sb_publishable_test_only_public_key_0000000000000000" },
          });
          out.wrongPath = "allowed";
        } catch {
          out.wrongPath = "blocked";
        }
        const script = document.createElement("script");
        script.textContent = "window.__inline_ran = true;";
        document.head.appendChild(script);
        await new Promise((resolve) => setTimeout(resolve, 100));
        out.inlineBlocked = window.__inline_ran !== true;
        return out;
      });
      check("csp_blocks_external_host", cspProbe.external === "blocked", cspProbe.external);
      check("csp_blocks_non_whitelisted_supabase_path", cspProbe.wrongPath === "blocked", cspProbe.wrongPath);
      check("csp_blocks_inline_script_injection", cspProbe.inlineBlocked === true, String(cspProbe.inlineBlocked));
      check("csp_probe_makes_no_supabase_network_request", network.nonPreflight().length === 0, `requests=${network.nonPreflight().length}`);
      check("csp_probe_has_no_page_errors", pageErrors.length === 0, `errors=${pageErrors.length}`);
      await page.close();
    }

    // 17. Live read-only CORS and JWKS probes (no API key, no credentials, no writes).
    liveProbes = await runLiveReadOnlyProbes();
    check("live_auth_cors_preflight_allows_browser", liveProbes.auth_token_preflight?.status === 200 && liveProbes.auth_token_preflight?.allowOrigin === "*" && /apikey/i.test(liveProbes.auth_token_preflight?.allowHeaders || "") && /POST/i.test(liveProbes.auth_token_preflight?.allowMethods || ""), JSON.stringify({ status: liveProbes.auth_token_preflight?.status, allowOrigin: liveProbes.auth_token_preflight?.allowOrigin }));
    check("live_rpc_cors_preflight_allows_browser", liveProbes.rpc_preflight?.status === 200 && liveProbes.rpc_preflight?.allowOrigin === "*" && /authorization/i.test(liveProbes.rpc_preflight?.allowHeaders || "") && /content-profile/i.test(liveProbes.rpc_preflight?.allowHeaders || ""), JSON.stringify({ status: liveProbes.rpc_preflight?.status, allowOrigin: liveProbes.rpc_preflight?.allowOrigin }));
    check("live_table_cors_preflight_allows_browser", liveProbes.table_preflight?.status === 200 && liveProbes.table_preflight?.allowOrigin === "*" && /accept-profile/i.test(liveProbes.table_preflight?.allowHeaders || "") && /GET/i.test(liveProbes.table_preflight?.allowMethods || ""), JSON.stringify({ status: liveProbes.table_preflight?.status, allowOrigin: liveProbes.table_preflight?.allowOrigin }));
    check("live_jwks_is_es256", liveProbes.jwks?.status === 200 && liveProbes.jwks?.keyCount === 1 && liveProbes.jwks?.algs?.includes("ES256"), JSON.stringify({ status: liveProbes.jwks?.status, keyCount: liveProbes.jwks?.keyCount, algs: liveProbes.jwks?.algs }));
  } finally {
    if (context) await context.close().catch(() => {});
    if (browser) await browser.close().catch(() => {});
    if (server.exitCode === null) {
      const exited = new Promise((resolve) => server.once("exit", resolve));
      server.kill("SIGTERM");
      await Promise.race([exited, new Promise((resolve) => setTimeout(resolve, 3000))]);
    }
    // Server stderr contains only method/path/status. The only POST must be the
    // deliberate hygiene check above; the page itself must never POST to it.
    const postLines = serverErr.split("\n").filter((line) => line.startsWith("POST "));
    check("static_server_only_saw_expected_hygiene_post", postLines.length === 1 && postLines[0] === "POST / 405", `post_lines=${postLines.length}`);
    await new Promise((resolve) => setTimeout(resolve, 100));
  }

  const failed = checks.filter((c) => !c.pass);
  const report = {
    checked_utc: new Date().toISOString(),
    purpose: "Build and test a temporary independent sign-in page for ForecastEdge NFL Staging 3.1 (lsedvcyicbsjtehtnqox) without live credential use",
    page_dir: "research/pareto32/runner_login",
    pinned_origin: SUPABASE_ORIGIN,
    endpoint_auth: `${SUPABASE_ORIGIN}/auth/v1/token?grant_type=password`,
    endpoint_rpc_base: RPC_BASE,
    endpoint_table_check: TABLE_ENDPOINT,
    browser: "Playwright Chromium headless",
    live_auth_login_tested: false,
    live_project_mutated: false,
    live_reservations_created: 0,
    live_writes_made: false,
    live_accounts_changed: false,
    live_password_reset: false,
    live_readonly_probes: liveProbes,
    limitations: [
      "No publishable key or runner credentials exist in this environment, so live Auth sign-in and live permission checks were not run.",
      "Browser flows used synthetic mock responses for the pinned Supabase origin; no live Auth token was issued or tested.",
      "The page accepts the public publishable key at runtime because no key is configured in the environment; it rejects every key that does not start with sb_publishable_.",
      "Actual browser network inspection can still see request bodies and headers; the page itself never logs or displays passwords or tokens and does not store them.",
    ],
    warning: "Research only. NO BET. No real reservation, account change, password reset, production change, paid service or token output.",
    summary: {
      status: failed.length === 0 ? "PASS" : "FAIL",
      total: checks.length,
      passed: checks.length - failed.length,
      failed: failed.length,
      live_credential_test: "NOT_RUN_NO_CREDENTIALS",
    },
    checks,
  };

  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.mkdirSync(path.dirname(logPath), { recursive: true });
  fs.writeFileSync(outPath, `${JSON.stringify(report, null, 2)}\n`);
  const logLines = [
    `runner login audit ${report.checked_utc}`,
    ...checks.map((c) => `${c.pass ? "PASS" : "FAIL"} ${c.name}${c.detail ? ` :: ${c.detail}` : ""}`),
    JSON.stringify(report.summary),
  ];
  fs.writeFileSync(logPath, `${logLines.join("\n")}\n`);
  console.log(JSON.stringify(report.summary));
  process.exitCode = failed.length === 0 ? 0 : 1;
}

run().catch((error) => {
  console.error(`AUDIT_HARNESS_ERROR ${error && error.stack ? error.stack : error}`);
  process.exitCode = 2;
});
