#!/usr/bin/env node
// Test and audit harness for the research-only Pareto 3.2 runner password
// reset mechanism. Uses mock accounts only through a loopback mock Supabase
// server. It makes no live Supabase request and no real password change.
// Passwords, codes and tokens are never written to the report, the log or
// standard output.

import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

import {
  AUTH_CODE_PREFIX,
  ConfigError,
  DATA_SCHEMA,
  EXPECTED_AUTH_ROLE,
  PROJECT_REF,
  RUNNER_ROLE,
  SUPABASE_URL,
  TARGET_UID,
  TEST_PUBLISHABLE_KEY,
  TEST_SERVICE_KEY,
  createResetService,
  decodeJwt,
  loadConfigFromEnv,
  validateNewPassword,
} from "../runner_password_reset/server/reset_service.mjs";
import {
  EXPECTED_CSP,
  MAX_BODY_BYTES,
  createHttpServer,
  loadPageAssets,
} from "../runner_password_reset/server/server.mjs";
import {
  ADMIN_UID,
  INTRUDER_UID,
  MOCK_ADMIN_EMAIL,
  MOCK_ADMIN_PASSWORD,
  MOCK_INTRUDER_EMAIL,
  MOCK_INTRUDER_PASSWORD,
  MOCK_LEAK_CANARY,
  MOCK_RUNNER_EMAIL,
  MOCK_RUNNER_OLD_PASSWORD,
  OTHER_UID,
  TARGET_UID as MOCK_TARGET_UID,
  createMockSupabase,
} from "./mock_supabase_auth_server.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, "..");
const RESET_DIR = path.join(PKG, "runner_password_reset");
const PAGE_DIR = path.join(RESET_DIR, "server", "page");
const SERVER_FILE = path.join(RESET_DIR, "server", "server.mjs");
const SERVICE_FILE = path.join(RESET_DIR, "server", "reset_service.mjs");
const MOCK_FILE = path.join(HERE, "mock_supabase_auth_server.mjs");
const OUT_DIR = path.join(PKG, "audit_runner_password_reset");
const PINNED_SOURCE_ID = "D958-98F2-667B";

const NEW_PASSWORD = "Mock-New-Password-2026-7x4q";
const NEW_PASSWORD_B = "Mock-Second-Password-2026-9k3v";
const WEAK_TOO_SHORT = "Short1a";
const WEAK_NO_DIGIT = "LongEnoughPassword";
const WEAK_NO_LETTER = "12345678901234";
const WEAK_TOO_LONG = `Valid-Password-1-${"x".repeat(60)}`;
const WEAK_CONTROL = "Valid\nPassword-123";
const UNKNOWN_CODE = `${AUTH_CODE_PREFIX}${"A".repeat(43)}`;

const argv = process.argv.slice(2);
let outPath = path.join(OUT_DIR, "reset_audit.json");
let logPath = path.join(OUT_DIR, "reset_audit.log");
let skipBrowser = process.env.P32_SKIP_BROWSER === "1";
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === "--out") outPath = argv[i + 1];
  if (argv[i] === "--log") logPath = argv[i + 1];
  if (argv[i] === "--skip-browser") skipBrowser = true;
}

const PW_MODULE =
  process.env.P32_PLAYWRIGHT_MODULE || "/tmp/p32-login-test/node_modules/playwright";
const BROWSER_KIND = (process.env.P32_BROWSER || "webkit").toLowerCase();
const DEVICE_NAME = "iPhone 13";

const checks = [];
let ORIGIN = "";
const browserInfo = {
  requested_engine: BROWSER_KIND === "chromium" ? "Chromium headless" : "Playwright WebKit headless",
  device_profile: DEVICE_NAME,
  version: "",
  user_agent: "",
  ran: false,
  skipped_reason: skipBrowser ? "P32_SKIP_BROWSER=1 or --skip-browser" : "",
  screenshot: "",
};

function check(name, pass, detail = "") {
  const item = { name, pass: !!pass, detail: String(detail).slice(0, 300).trim() };
  checks.push(item);
  console.log(`${pass ? "PASS" : "FAIL"} ${name}${detail ? ` :: ${item.detail}` : ""}`);
}

function sha256Hex(data) {
  return crypto.createHash("sha256").update(data).digest("hex");
}

function sriSha256(data) {
  return `sha256-${crypto.createHash("sha256").update(data).digest("base64")}`;
}

function formatSourceId(hex) {
  return hex
    .slice(0, 12)
    .toUpperCase()
    .match(/.{1,4}/g)
    .join("-");
}

function noSecret(text, secrets) {
  return secrets.every((secret) => !text.includes(secret));
}

function allLogsClean(logs, secrets) {
  const text = JSON.stringify(logs);
  return noSecret(text, secrets) && !text.includes(MOCK_LEAK_CANARY);
}

function logEntriesWellFormed(logs) {
  return logs.every(
    (entry) =>
      Object.keys(entry).sort().join(",") === "event,http,method,route,status,ts",
  );
}

function baseEnv(mock, extra = {}) {
  return {
    P32_RESET_TEST_MODE: "1",
    P32_MOCK_SUPABASE_URL: mock.url,
    SUPABASE_SERVICE_ROLE_KEY: TEST_SERVICE_KEY,
    SUPABASE_PUBLISHABLE_KEY: TEST_PUBLISHABLE_KEY,
    P32_ADMIN_USER_IDS: ADMIN_UID,
    P32_RESET_PORT: "0",
    ...extra,
  };
}

function makeLegacyKey(role) {
  const header = Buffer.from(JSON.stringify({ alg: "HS256", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(
    JSON.stringify({ role, iss: "supabase", ref: PROJECT_REF }),
  ).toString("base64url");
  const signature = Buffer.from("signature-not-real-000000000000000000").toString("base64url");
  return `${header}.${payload}.${signature}`;
}

async function listen(server) {
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  const address = server.address();
  return address && typeof address === "object" ? address.port : 0;
}

async function closeServer(server) {
  await new Promise((resolve) => {
    server.close(() => resolve());
    if (typeof server.closeAllConnections === "function") {
      server.closeAllConnections();
    }
  });
}

async function postJson(base, apiPath, payload, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  const response = await fetch(`${base}${apiPath}`, {
    method: options.method || "POST",
    headers,
    body: options.rawBody !== undefined ? options.rawBody : JSON.stringify(payload),
  });
  const text = await response.text();
  let body = null;
  try {
    body = JSON.parse(text);
  } catch {
    body = null;
  }
  return { status: response.status, body, text, headers: response.headers };
}

async function withHarness(options, fn) {
  const mock = await createMockSupabase(options.mockOptions || {});
  const logs = [];
  const config = loadConfigFromEnv(baseEnv(mock, options.env || {}));
  const service = createResetService(config, options.now ? { now: options.now } : {});
  const server = createHttpServer(service, { logger: (entry) => logs.push(entry) });
  const port = await listen(server);
  const base = `http://127.0.0.1:${port}`;
  ORIGIN = base;
  try {
    return await fn({ mock, base, logs, service, config });
  } finally {
    await closeServer(server);
    await mock.close();
  }
}

async function createCode(base) {
  const res = await postJson(base, "/api/admin/authorize", {
    admin_email: MOCK_ADMIN_EMAIL,
    admin_password: MOCK_ADMIN_PASSWORD,
  });
  if (res.status !== 201 || !res.body || typeof res.body.authorization_code !== "string") {
    throw new Error(`authorize_failed_${res.status}`);
  }
  return res;
}

async function runStaticChecks() {
  const page = {};
  for (const name of ["index.html", "app.js", "style.css", "integrity.js", "robots.txt"]) {
    page[name] = fs.readFileSync(path.join(PAGE_DIR, name));
  }
  const html = page["index.html"].toString("utf8");
  const appJs = page["app.js"].toString("utf8");
  const styleCss = page["style.css"].toString("utf8");
  const integrityJs = page["integrity.js"].toString("utf8");
  const serviceSource = fs.readFileSync(SERVICE_FILE, "utf8");
  const serverSource = fs.readFileSync(SERVER_FILE, "utf8");
  const mockSource = fs.readFileSync(MOCK_FILE, "utf8");
  const testSource = fs.readFileSync(fileURLToPath(import.meta.url), "utf8");
  const packageJson = JSON.parse(fs.readFileSync(path.join(RESET_DIR, "package.json"), "utf8"));
  const lock = JSON.parse(fs.readFileSync(path.join(RESET_DIR, "package-lock.json"), "utf8"));

  const hashes = {};
  for (const [name, bytes] of Object.entries(page)) {
    hashes[name] = sha256Hex(bytes);
  }
  const sourceId = formatSourceId(
    sha256Hex(Buffer.from(`${hashes["app.js"]}\n${hashes["style.css"]}\n`, "utf8")),
  );

  check("source_uses_official_supabase_admin_updateUserById", serviceSource.includes('from "@supabase/supabase-js"') && serviceSource.includes("admin.auth.admin.updateUserById(TARGET_UID, {") && serviceSource.includes("password: newPassword"), "official SDK call with pinned UID and password-only attribute");
  check("source_has_single_update_call", (serviceSource.match(/admin\.auth\.admin\.updateUserById\(/g) || []).length === 1, "one admin.auth.admin.updateUserById call");
  check("source_pins_project_and_target_constants", serviceSource.includes('export const PROJECT_REF = "lsedvcyicbsjtehtnqox";') && serviceSource.includes('export const TARGET_UID = "fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5";') && serviceSource.includes("export const SUPABASE_URL = `https://${PROJECT_REF}.supabase.co`;") && MOCK_TARGET_UID === TARGET_UID && PROJECT_REF === "lsedvcyicbsjtehtnqox", `${PROJECT_REF} ${TARGET_UID}`);
  check("source_does_not_read_url_or_target_from_env", !/env\.SUPABASE_URL\b/.test(serviceSource) && !/env\.SUPABASE_URL\b/.test(serverSource) && !/P32_TARGET/.test(serviceSource) && !/MOCK_TARGET_UID/.test(serviceSource), "URL and UID are constants");
  check("source_rejects_secret_as_publishable_and_publishable_as_secret", serviceSource.includes('if (key.startsWith("sb_publishable_")) return false;') && serviceSource.includes('return key.startsWith("sb_publishable_");') && serviceSource.includes("CONFIG_ADMIN_ALLOWLIST_CONTAINS_TARGET"), "key class checks and admin/target separation");
  check("source_uses_single_use_hashed_codes_before_update", serviceSource.includes("authorizations.set(sha256Hex(code)") && serviceSource.includes('record.state = "used";') && serviceSource.indexOf('record.state = "used";') < serviceSource.indexOf("admin.auth.admin.updateUserById(TARGET_UID"), "claim before await/update");

  const sdkVersion = packageJson.dependencies["@supabase/supabase-js"];
  const lockSdk = lock.packages["node_modules/@supabase/supabase-js"];
  check("package_pins_official_supabase_js", sdkVersion === "2.121.0" && lockSdk && lockSdk.version === "2.121.0" && packageJson.engines.node === ">=22", `${sdkVersion}`);

  const sri = {
    "style.css": `sha256-${crypto.createHash("sha256").update(page["style.css"]).digest("base64")}`,
    "app.js": `sha256-${crypto.createHash("sha256").update(page["app.js"]).digest("base64")}`,
    "integrity.js": `sha256-${crypto.createHash("sha256").update(page["integrity.js"]).digest("base64")}`,
  };
  check("page_sri_matches_file_bytes", html.includes(`href="./style.css" integrity="${sri["style.css"]}"`) && html.includes(`src="./app.js" defer integrity="${sri["app.js"]}"`) && html.includes(`src="./integrity.js" defer integrity="${sri["integrity.js"]}"`), "three SRI pins match bytes");
  check("page_integrity_js_pins_app_and_style_hashes", integrityJs.includes(`"app.js": "${hashes["app.js"]}"`) && integrityJs.includes(`"style.css": "${hashes["style.css"]}"`), "two asset hash pins match");
  check("page_source_id_pinned_and_matches_assets", sourceId === PINNED_SOURCE_ID && html.includes(`data-source-id="${PINNED_SOURCE_ID}"`) && /^[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}$/.test(sourceId), sourceId);

  const metaMatch = html.match(/<meta http-equiv="Content-Security-Policy" content="([^"]+)"/);
  const metaCsp = metaMatch ? metaMatch[1] : "";
  check("page_csp_meta_matches_server_csp", metaCsp === EXPECTED_CSP, metaCsp === EXPECTED_CSP ? "identical" : "different");
  check("page_csp_is_self_only_with_no_supabase_origin", EXPECTED_CSP.includes("default-src 'none'") && EXPECTED_CSP.includes("connect-src 'self';") && EXPECTED_CSP.includes("form-action 'none'") && !/supabase\.co/i.test(EXPECTED_CSP) && !/supabase\.co|lsedvcyicbsjtehtnqox/i.test(html) && !/supabase\.co|lsedvcyicbsjtehtnqox/i.test(appJs) && !/supabase\.co|lsedvcyicbsjtehtnqox/i.test(styleCss) && !/supabase\.co|lsedvcyicbsjtehtnqox/i.test(integrityJs), "connect-src self only; keys and project host stay server-side");
  const appApiPaths = [...appJs.matchAll(/fetchJson\("([^"]+)"/g)].map((match) => match[1]);
  check("page_js_calls_only_fixed_same_origin_api_paths", appApiPaths.length === 2 && appApiPaths.includes("/api/admin/authorize") && appApiPaths.includes("/api/reset") && appJs.includes('mode: "same-origin"') && appJs.includes('credentials: "omit"'), appApiPaths.join(","));

  const controlIds = ["admin-email", "admin-password", "authorize", "reset-code", "new-password", "confirm-password", "reset"];
  check("page_initial_controls_all_disabled", controlIds.every((id) => new RegExp(`id="${id}"[^>]*\\bdisabled\\b`).test(html)), `controls=${controlIds.length}`);
  check("page_has_no_form_inline_script_style_or_handlers", !/<form\b/i.test(html) && !/<script(?![^>]*\bsrc=)[^>]*>/i.test(html) && !/<style\b/i.test(html) && !/\son[a-z]+\s*=/i.test(html), "no form, inline script, inline style or inline handler");
  check("page_inputs_are_masked_and_autocomplete_off", ["admin-email", "admin-password", "reset-code", "new-password", "confirm-password"].every((id) => new RegExp(`id="${id}"[^>]*`).test(html)) && /id="admin-password" type="password"[^>]*autocomplete="off"/.test(html) && /id="new-password" type="password"[^>]*autocomplete="off"/.test(html) && /id="confirm-password" type="password"[^>]*autocomplete="off"/.test(html) && /id="reset-code" type="password"[^>]*autocomplete="off"/.test(html) && /id="authorize"[^>]*type="button"/.test(html) && /id="reset"[^>]*type="button"/.test(html), "masked secrets and type=button");
  check("page_iphone_meta_and_css_features_present", html.includes('name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"') && html.includes('name="format-detection" content="telephone=no"') && styleCss.includes("100dvh") && styleCss.includes("env(safe-area-inset-top)") && styleCss.includes("-webkit-text-size-adjust: 100%") && styleCss.includes("touch-action: manipulation") && styleCss.includes("font-size: 16px") && styleCss.includes("@media (max-width: 420px)"), "viewport-fit, dvh, safe area, zoom guard, touch");
  check("page_shows_fixed_target_uid", html.includes(`<code>${TARGET_UID}</code>`), TARGET_UID);

  const sinkRe = /\bconsole\s*\.|localStorage|sessionStorage|document\.cookie|innerHTML|outerHTML|insertAdjacentHTML|eval\s*\(|new\s+Function|XMLHttpRequest|WebSocket|sendBeacon|document\.write|window\.location|history\.|navigator\.sendBeacon/;
  check("page_js_has_no_logging_storage_or_dom_sinks", !sinkRe.test(appJs) && !sinkRe.test(integrityJs), "no console, storage, cookies or injection sinks");
  check("page_sets_text_only_via_textcontent", (appJs.match(/textContent/g) || []).length >= 3 && !appJs.includes("innerText"), "textContent only");
  check("robots_disallows_all", page["robots.txt"].toString("utf8").includes("Disallow: /"), "noindex");

  const scanFiles = [];
  for (const name of ["server/reset_service.mjs", "server/server.mjs", "server/page/index.html", "server/page/app.js", "server/page/style.css", "server/page/integrity.js", "server/page/robots.txt", "package.json", ".gitignore"]) {
    scanFiles.push({ name, text: fs.readFileSync(path.join(RESET_DIR, name), "utf8") });
  }
  scanFiles.push({ name: "tools/mock_supabase_auth_server.mjs", text: mockSource });
  scanFiles.push({ name: "tools/test_runner_password_reset.mjs", text: testSource });
  const secretPatterns = [
    /sb_secret_[A-Za-z0-9_-]{8,}/,
    /eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/,
    /SUPABASE_SERVICE_ROLE_KEY\s*=\s*[A-Za-z0-9_-]{16,}/,
  ];
  const secretHits = [];
  for (const file of scanFiles) {
    for (const pattern of secretPatterns) {
      if (pattern.test(file.text)) secretHits.push(file.name);
    }
  }
  check("committed_sources_have_no_real_secret_or_jwt_pattern", secretHits.length === 0, secretHits.join(","));
  check("gitignore_excludes_node_modules_and_env", fs.readFileSync(path.join(RESET_DIR, ".gitignore"), "utf8").includes("node_modules/") && fs.readFileSync(path.join(RESET_DIR, ".gitignore"), "utf8").includes(".env") && !fs.existsSync(path.join(RESET_DIR, ".env")), ".gitignore set; no .env file");
  check("server_source_has_no_cors_or_cookie_or_console_logging", !/access-control/i.test(serverSource) && !/set-cookie/i.test(serverSource) && !/console\./i.test(serverSource) && !/console\./i.test(serviceSource) && serverSource.includes('const BIND_HOST = "127.0.0.1";'), "loopback bind; no CORS, cookies or console logging");
  check("server_logs_only_fixed_fields", serverSource.includes('event: "REQUEST"') && serverSource.includes("route: state.route") && serverSource.includes("status: state.status") && serverSource.includes("method,") && !serverSource.includes("entry.path"), "route labels, method, HTTP status and stable code only");
  check("service_has_no_console_or_disk_or_process_writes", !/console\./.test(serviceSource) && !/writeFile|appendFile|createWriteStream|process\.stdout|process\.stderr/.test(serviceSource), "no logs or file writes in service");
  check("admin_and_service_keys_never_in_page_or_api_responses_source", !html.includes("SERVICE_ROLE") && !html.includes("SUPABASE_") && !appJs.includes("apikey") && !appJs.includes("Authorization"), "browser code has no key or bearer logic");

  const envReal = {
    SUPABASE_SERVICE_ROLE_KEY: makeLegacyKey("service_role"),
    SUPABASE_PUBLISHABLE_KEY: TEST_PUBLISHABLE_KEY,
    P32_ADMIN_USER_IDS: ADMIN_UID,
  };
  try {
    const cfg = loadConfigFromEnv({
      ...envReal,
      SUPABASE_URL: "https://evil.invalid",
      P32_TARGET_UID: OTHER_UID,
    });
    check("real_config_pins_url_and_ignores_override_env", !cfg.testMode && cfg.supabaseUrl === SUPABASE_URL && cfg.adminUserIds.join(",") === ADMIN_UID && cfg.authorizationTtlSeconds === 600 && cfg.port === 8787, cfg.supabaseUrl);
  } catch (error) {
    check("real_config_pins_url_and_ignores_override_env", false, error && error.code ? error.code : error.name);
  }

  function cfgError(name, env, code) {
    try {
      loadConfigFromEnv(env);
      check(name, false, "no error");
    } catch (error) {
      check(name, error instanceof ConfigError && error.code === code, error instanceof ConfigError ? error.code : error.name);
    }
  }
  cfgError("config_rejects_missing_service_key", { ...envReal, SUPABASE_SERVICE_ROLE_KEY: undefined }, "CONFIG_SERVICE_KEY_INVALID_OR_MISSING");
  cfgError("config_rejects_publishable_as_service_key", { ...envReal, SUPABASE_SERVICE_ROLE_KEY: TEST_PUBLISHABLE_KEY }, "CONFIG_SERVICE_KEY_INVALID_OR_MISSING");
  cfgError("config_rejects_non_service_legacy_jwt", { ...envReal, SUPABASE_SERVICE_ROLE_KEY: makeLegacyKey("anon") }, "CONFIG_SERVICE_KEY_INVALID_OR_MISSING");
  cfgError("config_rejects_missing_publishable_key", { ...envReal, SUPABASE_PUBLISHABLE_KEY: undefined }, "CONFIG_PUBLISHABLE_KEY_INVALID_OR_MISSING");
  cfgError("config_rejects_secret_as_publishable_key", { ...envReal, SUPABASE_PUBLISHABLE_KEY: `sb_secret_${"a".repeat(30)}` }, "CONFIG_PUBLISHABLE_KEY_INVALID_OR_MISSING");
  cfgError("config_rejects_mock_url_without_test_mode", { ...envReal, P32_MOCK_SUPABASE_URL: "http://127.0.0.1:9999" }, "CONFIG_MOCK_URL_WITHOUT_TEST_MODE");
  cfgError("config_rejects_bad_test_mode_flag", { ...envReal, P32_RESET_TEST_MODE: "yes" }, "CONFIG_INVALID_P32_RESET_TEST_MODE");
  try {
    const cfg = loadConfigFromEnv({
      ...envReal,
      SUPABASE_SERVICE_ROLE_KEY: `sb_secret_${"b".repeat(30)}`,
      P32_ADMIN_USER_IDS: ` ${ADMIN_UID.toUpperCase()} , ${INTRUDER_UID} `,
    });
    check("config_accepts_new_secret_key_and_normalizes_allowlist", cfg.adminUserIds.length === 2 && cfg.adminUserIds[0] === ADMIN_UID && cfg.serviceKey.startsWith("sb_secret_"), `admins=${cfg.adminUserIds.length}`);
  } catch (error) {
    check("config_accepts_new_secret_key_and_normalizes_allowlist", false, error && error.code ? error.code : error.name);
  }
  cfgError("config_requires_admin_allowlist", { ...envReal, P32_ADMIN_USER_IDS: "" }, "CONFIG_ADMIN_ALLOWLIST_MISSING");
  cfgError("config_rejects_bad_admin_uuid", { ...envReal, P32_ADMIN_USER_IDS: "not-a-uuid" }, "CONFIG_ADMIN_ALLOWLIST_INVALID");
  cfgError("config_rejects_target_uid_as_admin", { ...envReal, P32_ADMIN_USER_IDS: TARGET_UID }, "CONFIG_ADMIN_ALLOWLIST_CONTAINS_TARGET");
  cfgError("config_rejects_real_ttl_below_60_seconds", { ...envReal, P32_AUTHORIZATION_TTL_SECONDS: "59" }, "CONFIG_INVALID_P32_AUTHORIZATION_TTL_SECONDS");
  cfgError("config_rejects_ttl_above_1800_seconds", { ...envReal, P32_AUTHORIZATION_TTL_SECONDS: "1801" }, "CONFIG_INVALID_P32_AUTHORIZATION_TTL_SECONDS");
  cfgError("config_rejects_bad_port", { ...envReal, P32_RESET_PORT: "70000" }, "CONFIG_INVALID_P32_RESET_PORT");
  cfgError("config_rejects_bad_timeout", { ...envReal, P32_UPSTREAM_TIMEOUT_MS: "10" }, "CONFIG_INVALID_P32_UPSTREAM_TIMEOUT_MS");

  const mockStub = { url: "http://127.0.0.1:43123" };
  const testBase = baseEnv(mockStub);
  cfgError("test_config_rejects_https_mock_url", { ...testBase, P32_MOCK_SUPABASE_URL: "https://127.0.0.1:43123" }, "CONFIG_INVALID_P32_MOCK_SUPABASE_URL");
  cfgError("test_config_rejects_external_mock_host", { ...testBase, P32_MOCK_SUPABASE_URL: "http://example.invalid:43123" }, "CONFIG_INVALID_P32_MOCK_SUPABASE_URL");
  cfgError("test_config_rejects_mock_url_path", { ...testBase, P32_MOCK_SUPABASE_URL: "http://127.0.0.1:43123/path" }, "CONFIG_INVALID_P32_MOCK_SUPABASE_URL");
  cfgError("test_config_rejects_real_service_key", { ...testBase, SUPABASE_SERVICE_ROLE_KEY: `sb_secret_${"c".repeat(30)}` }, "CONFIG_TEST_SERVICE_KEY_INVALID");
  cfgError("test_config_rejects_real_publishable_key", { ...testBase, SUPABASE_PUBLISHABLE_KEY: "sb_publishable_abcdefghijklmnopqrstuvwx" }, "CONFIG_TEST_PUBLISHABLE_KEY_INVALID");
  try {
    const cfg = loadConfigFromEnv({ ...testBase, P32_AUTHORIZATION_TTL_SECONDS: "1", P32_FAILURE_WINDOW_SECONDS: "1", P32_UPSTREAM_TIMEOUT_MS: "25" });
    check("test_config_allows_short_ttl_and_window", cfg.testMode && cfg.supabaseUrl === mockStub.url && cfg.authorizationTtlSeconds === 1 && cfg.upstreamTimeoutMs === 25, cfg.supabaseUrl);
  } catch (error) {
    check("test_config_allows_short_ttl_and_window", false, error && error.code ? error.code : error.name);
  }

  check("password_policy_accepts_valid_and_rejects_weak", validateNewPassword(NEW_PASSWORD) === true && validateNewPassword(WEAK_TOO_SHORT) === false && validateNewPassword(WEAK_NO_DIGIT) === false && validateNewPassword(WEAK_NO_LETTER) === false && validateNewPassword(WEAK_TOO_LONG) === false && validateNewPassword(WEAK_CONTROL) === false && validateNewPassword(`${"é".repeat(40)}1a`) === false, "12-72 bytes, letter + digit, no control characters");

  return { hashes, sourceId, sri, html, appJs, styleCss, integrityJs };
}

async function runApiScenarioChecks() {
  // A. Authorize success: exact upstream path, key classes, cleanup, logs.
  await withHarness({}, async ({ mock, base, logs, service }) => {
    const res = await postJson(base, "/api/admin/authorize", {
      admin_email: MOCK_ADMIN_EMAIL,
      admin_password: MOCK_ADMIN_PASSWORD,
    });
    const body = res.body;
    const code = body && typeof body.authorization_code === "string" ? body.authorization_code : "";
    check("authorize_success_creates_code", res.status === 201 && body && body.status === "AUTHORIZATION_CREATED" && /^p32r_[A-Za-z0-9_-]{43}$/.test(code), `http=${res.status} status=${body?.status}`);
    check("authorize_response_has_only_expected_fields", body && Object.keys(body).sort().join(",") === "authorization_code,expires_at,expires_in_seconds,status,target_uid" && body.target_uid === TARGET_UID && body.expires_in_seconds === 600 && Number.isFinite(Date.parse(body.expires_at)), `fields=${body ? Object.keys(body).sort().join(",") : ""}`);
    const paths = mock.calls.map((call) => `${call.method} ${call.path}`);
    check("authorize_upstream_sequence_exact", paths.join(" | ") === `POST /auth/v1/token | GET /auth/v1/user | GET /auth/v1/admin/users/${TARGET_UID} | POST /auth/v1/logout`, paths.join(" | "));
    const tokenCall = mock.calls[0];
    const userCall = mock.calls[1];
    const adminGet = mock.calls[2];
    const logoutCall = mock.calls[3];
    check("authorize_upstream_key_classes_are_correct", tokenCall && tokenCall.apikeyKind === "publishable" && userCall && userCall.apikeyKind === "publishable" && userCall.authKind === "session" && adminGet && adminGet.apikeyKind === "service" && adminGet.authKind === "service" && logoutCall && logoutCall.apikeyKind === "service" && logoutCall.authKind === "session", "publishable for auth, service for admin, session for logout");
    check("authorize_request_password_not_in_mock_calls", !JSON.stringify(mock.calls).includes(MOCK_ADMIN_PASSWORD), "no request values recorded");
    check("authorize_admin_session_revoked", mock.activeSessionCount(ADMIN_UID) === 0, `active=${mock.activeSessionCount(ADMIN_UID)}`);
    check("authorize_no_mock_violations", mock.violations.length === 0, mock.violations.join(","));
    const responseSecrets = [MOCK_ADMIN_PASSWORD, ...mock.issuedTokens(), TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_RUNNER_OLD_PASSWORD, MOCK_LEAK_CANARY];
    check("authorize_response_has_no_password_token_key_or_canary", noSecret(res.text, responseSecrets), "clean response");
    const logSecrets = [MOCK_ADMIN_PASSWORD, code, ...mock.issuedTokens(), TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_ADMIN_EMAIL, MOCK_LEAK_CANARY];
    check("authorize_logs_clean_and_fixed_shape", allLogsClean(logs, logSecrets) && logEntriesWellFormed(logs), `entries=${logs.length}`);
    check("authorize_logs_do_not_include_code", !JSON.stringify(logs).includes(code), "code not logged");
    const stats = service.stats();
    check("authorize_stats_counts_one_active", stats.active_authorizations === 1 && Object.keys(stats).sort().join(",") === "active_authorizations,tracked_authorizations", JSON.stringify(stats));
    check("authorize_response_has_no_cookie_or_cors", !res.headers.get("set-cookie") && !res.headers.get("access-control-allow-origin") && (res.headers.get("cache-control") || "").includes("no-store"), "no cookie/CORS");

    // Extra fields or wrong shape never reach upstream.
    const before = mock.calls.length;
    const extra = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD, target_uid: OTHER_UID });
    const missing = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL });
    const wrongType = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: 12345 });
    check("authorize_rejects_target_override_extra_and_bad_shape", extra.status === 400 && extra.body.status === "INVALID_INPUT" && missing.status === 400 && missing.body.status === "INVALID_INPUT" && wrongType.status === 400 && wrongType.body.status === "INVALID_INPUT" && mock.calls.length === before, "400 INVALID_INPUT; no upstream call");
  });

  // B. Bad admin credentials, rate limit, non-admin, independent verification.
  {
    let fakeNow = 1_760_000_000_000;
    await withHarness(
      { env: { P32_AUTHORIZE_MAX_FAILURES: "3", P32_FAILURE_WINDOW_SECONDS: "60" }, now: () => fakeNow },
      async ({ mock, base, logs }) => {
        for (let i = 0; i < 3; i++) {
          const res = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: "Wrong-Admin-Pass-2026-0000" });
          check(`authorize_bad_password_${i + 1}_rejected`, res.status === 401 && res.body.status === "ADMIN_AUTH_FAILED", `http=${res.status} status=${res.body?.status}`);
        }
        const blocked = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD });
        check("authorize_rate_limit_blocks_before_upstream", blocked.status === 429 && blocked.body.status === "AUTHORIZE_RATE_LIMITED" && mock.calls.length === 3, `http=${blocked.status} calls=${mock.calls.length}`);
        check("authorize_failed_attempts_only_reach_token_endpoint", mock.calls.every((call) => call.path === "/auth/v1/token" && call.status === 400), `calls=${mock.calls.length}`);
        const leakSecrets = [MOCK_ADMIN_PASSWORD, "Wrong-Admin-Pass-2026-0000", ...mock.issuedTokens(), MOCK_LEAK_CANARY, TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY];
        check("authorize_bad_password_logs_and_body_clean", allLogsClean(logs, leakSecrets) && logEntriesWellFormed(logs) && !JSON.stringify(logs).includes(MOCK_ADMIN_EMAIL), `entries=${logs.length}`);
        fakeNow += 61_000;
        const ok = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD });
        check("authorize_rate_limit_window_expires", ok.status === 201 && ok.body.status === "AUTHORIZATION_CREATED", `http=${ok.status} status=${ok.body?.status}`);
        const intruder = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_INTRUDER_EMAIL, admin_password: MOCK_INTRUDER_PASSWORD });
        check("authorize_non_allowlisted_user_rejected", intruder.status === 403 && intruder.body.status === "ADMIN_NOT_AUTHORIZED" && !JSON.stringify(intruder.body).includes("authorization_code"), `http=${intruder.status} status=${intruder.body?.status}`);
        const adminGets = mock.calls.filter((call) => call.method === "GET" && call.path.includes("/admin/users/"));
        check("authorize_non_allowlisted_user_never_reads_or_writes_target", adminGets.length === 1, `admin_gets=${adminGets.length}`);
        check("authorize_intruder_session_revoked", mock.activeSessionCount(INTRUDER_UID) === 0, `active=${mock.activeSessionCount(INTRUDER_UID)}`);
        check("authorize_no_violations_after_rejects", mock.violations.length === 0, mock.violations.join(","));
      },
    );
  }

  await withHarness({}, async ({ mock, base }) => {
    mock.behavior.userEndpointUserId = OTHER_UID;
    const mismatch = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD });
    check("authorize_independent_user_mismatch_rejected", mismatch.status === 401 && mismatch.body.status === "ADMIN_AUTH_FAILED" && mock.calls.filter((call) => call.path.includes("/admin/users/")).length === 0, `http=${mismatch.status} status=${mismatch.body?.status}`);
  });

  await withHarness({}, async ({ mock, base }) => {
    mock.behavior.userEndpointStatus = 401;
    const rejected = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD });
    check("authorize_independent_getuser_failure_rejected", rejected.status === 401 && rejected.body.status === "ADMIN_AUTH_FAILED" && mock.calls.filter((call) => call.path.includes("/admin/users/")).length === 0, `http=${rejected.status} status=${rejected.body?.status}`);
  });

  await withHarness({}, async ({ mock, base }) => {
    mock.behavior.adminSignInStatus = 429;
    const limited = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD });
    check("authorize_upstream_429_maps_to_admin_rate_limited", limited.status === 429 && limited.body.status === "ADMIN_RATE_LIMITED", `http=${limited.status} status=${limited.body?.status}`);
  });

  await withHarness({ env: { P32_UPSTREAM_TIMEOUT_MS: "120" } }, async ({ mock, base, logs }) => {
    mock.behavior.adminSignInDelayMs = 400;
    const started = Date.now();
    const timedOut = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD });
    const elapsed = Date.now() - started;
    check("authorize_upstream_timeout_maps_to_unavailable", timedOut.status === 503 && timedOut.body.status === "ADMIN_AUTH_UNAVAILABLE" && elapsed < 3000, `http=${timedOut.status} elapsed_ms=${elapsed}`);
    check("authorize_timeout_logs_clean", allLogsClean(logs, [MOCK_ADMIN_PASSWORD, MOCK_LEAK_CANARY, TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY]), `entries=${logs.length}`);
  });

  // C. Target preflight checks at authorize time.
  const preflightCases = [
    ["target_get_404_blocks", { targetGetStatus: 404 }, 409, "TARGET_NOT_FOUND"],
    ["target_get_500_blocks", { targetGetStatus: 500 }, 503, "TARGET_CHECK_FAILED"],
    ["target_role_override_blocks", { targetRoleOverride: "service_role" }, 409, "TARGET_ROLE_UNEXPECTED"],
    ["target_aud_override_blocks", { targetAudOverride: "anon" }, 409, "TARGET_ROLE_UNEXPECTED"],
    ["target_email_missing_blocks", { targetEmailOverride: "" }, 409, "TARGET_MISMATCH"],
    ["target_anonymous_blocks", { targetAnonymousOverride: true }, 409, "TARGET_MISMATCH"],
    ["target_id_override_blocks", { targetIdOverride: OTHER_UID }, 409, "TARGET_MISMATCH"],
  ];
  for (const [name, behavior, expectedHttp, expectedStatus] of preflightCases) {
    await withHarness({ mockOptions: { behavior } }, async ({ mock, base, service }) => {
      const res = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD });
      check(`authorize_preflight_${name}`, res.status === expectedHttp && res.body.status === expectedStatus && !JSON.stringify(res.body).includes("authorization_code") && service.stats().active_authorizations === 0, `http=${res.status} status=${res.body?.status}`);
    });
  }

  // D. Reset success end-to-end against mock accounts.
  await withHarness({}, async ({ mock, base, logs }) => {
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    const callsAfterAuthorize = mock.calls.length;
    const reset = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    check("reset_success_returns_confirmed", reset.status === 200 && reset.body.status === "RESET_CONFIRMED" && Object.keys(reset.body).join(",") === "status", `http=${reset.status} status=${reset.body?.status}`);
    const slice = mock.calls.slice(callsAfterAuthorize);
    const expectedPaths = [
      `GET /auth/v1/admin/users/${TARGET_UID}`,
      `PUT /auth/v1/admin/users/${TARGET_UID}`,
      `GET /auth/v1/admin/users/${TARGET_UID}`,
      "POST /auth/v1/token",
      "POST /rest/v1/rpc/pareto32_server_time",
      "POST /rest/v1/rpc/pareto32_get_reservation",
      "GET /rest/v1/reservations",
      "POST /auth/v1/logout",
    ];
    check("reset_success_upstream_sequence_exact", slice.map((call) => `${call.method} ${call.path}`).join(" | ") === expectedPaths.join(" | "), slice.map((call) => `${call.method} ${call.path}`).join(" | "));
    check("reset_update_uses_official_path_and_password_only_body", mock.updateCalls.length === 1 && mock.updateCalls[0].fields.join(",") === "password" && mock.updateCalls[0].unexpectedFields.length === 0 && mock.calls.some((call) => call.method === "PUT" && call.path === `/auth/v1/admin/users/${TARGET_UID}` && call.bodyKeys && call.bodyKeys.join(",") === "password" && call.apikeyKind === "service" && call.authKind === "service"), "PUT /auth/v1/admin/users/<target> {password}");
    check("reset_only_target_uid_used_as_admin_path", mock.calls.filter((call) => call.path.startsWith("/auth/v1/admin/users/")).every((call) => call.path === `/auth/v1/admin/users/${TARGET_UID}`), "pinned UID only");
    check("reset_runner_password_changed_in_mock", mock.runnerPassword() === NEW_PASSWORD && mock.runnerPassword() !== MOCK_RUNNER_OLD_PASSWORD, "mock password updated; old password not stored");
    const tokenCalls = slice.filter((call) => call.path === "/auth/v1/token");
    check("reset_verification_signs_in_once_with_new_password", tokenCalls.length === 1 && tokenCalls[0].apikeyKind === "publishable" && tokenCalls[0].status === 200, `token_calls=${tokenCalls.length}`);
    const rpcCalls = slice.filter((call) => call.path.startsWith("/rest/v1/"));
    check("reset_verification_is_read_only_with_expected_shapes", rpcCalls.length === 3 && rpcCalls[0].path === "/rest/v1/rpc/pareto32_server_time" && rpcCalls[0].bodyKeys && rpcCalls[0].bodyKeys.length === 0 && rpcCalls[1].path === "/rest/v1/rpc/pareto32_get_reservation" && rpcCalls[1].bodyKeys && rpcCalls[1].bodyKeys.sort().join(",") === "p_season,p_week" && rpcCalls[2].method === "GET" && rpcCalls[2].path === "/rest/v1/reservations" && rpcCalls.every((call) => call.apikeyKind === "publishable" && call.authKind === "session" && call.status >= 200), rpcCalls.map((call) => `${call.method} ${call.path} ${call.status}`).join(" | "));
    check("reset_sessions_revoked_after_verification", mock.activeSessionCount(ADMIN_UID) === 0 && mock.activeSessionCount(TARGET_UID) === 0, `admin=${mock.activeSessionCount(ADMIN_UID)} runner=${mock.activeSessionCount(TARGET_UID)}`);
    check("reset_no_mock_violations", mock.violations.length === 0, mock.violations.join(","));
    check("reset_response_body_only_status_no_secret", reset.text === JSON.stringify({ status: "RESET_CONFIRMED" }), "body is status code only");
    const secrets = [MOCK_ADMIN_PASSWORD, NEW_PASSWORD, MOCK_RUNNER_OLD_PASSWORD, code, ...mock.issuedTokens(), TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_ADMIN_EMAIL, MOCK_RUNNER_EMAIL, MOCK_LEAK_CANARY];
    check("reset_logs_have_no_password_code_token_key_or_email", allLogsClean(logs, secrets) && logEntriesWellFormed(logs), `entries=${logs.length}`);
    check("reset_response_has_no_cookie_or_cors", !reset.headers.get("set-cookie") && !reset.headers.get("access-control-allow-origin"), "none");
    const used = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD_B });
    const callsBeforeReplay = mock.calls.length;
    check("reset_code_single_use_replay_rejected", used.status === 409 && used.body.status === "AUTHORIZATION_USED" && mock.updateCalls.length === 1 && mock.calls.length === callsBeforeReplay && mock.runnerPassword() === NEW_PASSWORD, `http=${used.status} status=${used.body?.status} updates=${mock.updateCalls.length}`);
    const jwtTokens = mock.issuedTokens().filter((item) => item.split(".").length === 3);
    const decodedTokens = jwtTokens.map((item) => decodeJwt(item)).filter(Boolean);
    check("mock_runner_token_has_runner_role_and_pinned_uid", decodedTokens.some((decoded) => decoded.header.alg === "ES256" && decoded.payload.sub === TARGET_UID && decoded.payload.role === RUNNER_ROLE && decoded.payload.is_anonymous === false) && decodedTokens.some((decoded) => decoded.payload.sub === ADMIN_UID && decoded.payload.role === "authenticated"), "ES256 runner-role and admin mock tokens");
  });

  // E. Expiry, concurrency and code validation.
  {
    let fakeNow = 1_760_000_100_000;
    await withHarness({ env: { P32_AUTHORIZATION_TTL_SECONDS: "60" }, now: () => fakeNow }, async ({ mock, base }) => {
      const authorized = await createCode(base);
      const code = authorized.body.authorization_code;
      check("authorize_expiry_matches_ttl", authorized.body.expires_at === new Date(fakeNow + 60_000).toISOString() && authorized.body.expires_in_seconds === 60, `expires_at=${authorized.body.expires_at}`);
      fakeNow += 60_000;
      const expired = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
      check("reset_expired_code_rejected_without_update", expired.status === 410 && expired.body.status === "AUTHORIZATION_EXPIRED" && mock.updateCalls.length === 0 && mock.calls.every((call) => !call.path.startsWith("/rest/v1/")), `http=${expired.status} status=${expired.body?.status}`);
      const replayExpired = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
      check("reset_expired_code_stays_rejected", replayExpired.status === 410 && replayExpired.body.status === "AUTHORIZATION_EXPIRED" && mock.updateCalls.length === 0, `http=${replayExpired.status} status=${replayExpired.body?.status}`);
    });
  }

  await withHarness({ mockOptions: { behavior: { updateDelayMs: 150 } } }, async ({ mock, base }) => {
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    const [first, second] = await Promise.all([
      postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD }),
      postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD_B }),
    ]);
    const outcomes = [
      { http: first.status, status: first.body && first.body.status },
      { http: second.status, status: second.body && second.body.status },
    ].sort((a, b) => (a.status < b.status ? -1 : a.status > b.status ? 1 : 0));
    check("reset_concurrent_replay_exactly_one_wins", outcomes.length === 2 && outcomes.some((o) => o.http === 200 && o.status === "RESET_CONFIRMED") && outcomes.some((o) => o.http === 409 && o.status === "AUTHORIZATION_USED") && mock.updateCalls.length === 1, outcomes.map((o) => `${o.http}:${o.status}`).join(" | "));
    check("reset_concurrent_replay_only_one_password_applied", mock.runnerPassword() === NEW_PASSWORD || mock.runnerPassword() === NEW_PASSWORD_B, "one new mock password stored");
    check("reset_concurrent_no_violations", mock.violations.length === 0 && mock.activeSessionCount(TARGET_UID) === 0, `violations=${mock.violations.length}`);
  });

  await withHarness({ env: { P32_RESET_MAX_FAILURES: "2", P32_FAILURE_WINDOW_SECONDS: "60" }, now: (() => { let t = 1_760_000_200_000; return () => t; })() }, async ({ mock, base, logs }) => {
    const unknown = await postJson(base, "/api/reset", { authorization_code: UNKNOWN_CODE, new_password: NEW_PASSWORD });
    const malformed = await postJson(base, "/api/reset", { authorization_code: "bad-code", new_password: NEW_PASSWORD });
    check("reset_invalid_and_malformed_codes_rejected_without_upstream", unknown.status === 400 && unknown.body.status === "AUTHORIZATION_INVALID" && malformed.status === 400 && malformed.body.status === "AUTHORIZATION_INVALID" && mock.calls.length === 0, `http=${unknown.status} status=${unknown.body?.status}`);
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    const limited = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    check("reset_rate_limit_blocks_before_code_check", limited.status === 429 && limited.body.status === "RESET_RATE_LIMITED" && mock.updateCalls.length === 0, `http=${limited.status} status=${limited.body?.status}`);
    const secrets = [code, NEW_PASSWORD, ...mock.issuedTokens(), MOCK_ADMIN_PASSWORD, TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_LEAK_CANARY];
    check("reset_rate_limit_logs_clean", allLogsClean(logs, secrets) && logEntriesWellFormed(logs), `entries=${logs.length}`);
  });

  await withHarness({}, async ({ mock, base }) => {
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    const weakCases = [
      ["too_short", WEAK_TOO_SHORT],
      ["no_digit", WEAK_NO_DIGIT],
      ["no_letter", WEAK_NO_LETTER],
      ["too_long", WEAK_TOO_LONG],
      ["control_char", WEAK_CONTROL],
    ];
    let allWeak = true;
    for (const [, value] of weakCases) {
      const res = await postJson(base, "/api/reset", { authorization_code: code, new_password: value });
      if (!(res.status === 400 && res.body.status === "NEW_PASSWORD_WEAK")) allWeak = false;
    }
    const nonString = await postJson(base, "/api/reset", { authorization_code: code, new_password: 123456789012 });
    check("reset_weak_passwords_rejected", allWeak && nonString.status === 400 && nonString.body.status === "INVALID_INPUT" && mock.calls.every((call) => !call.path.startsWith("/rest/v1/")), "five weak string cases + non-string");
    const badShape = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD, target_uid: OTHER_UID });
    const missing = await postJson(base, "/api/reset", { authorization_code: code });
    const arrayBody = await postJson(base, "/api/reset", []);
    check("reset_bad_shape_and_target_override_rejected_without_consuming", badShape.status === 400 && badShape.body.status === "INVALID_INPUT" && missing.status === 400 && missing.body.status === "INVALID_INPUT" && arrayBody.status === 400 && arrayBody.body.status === "INVALID_INPUT" && mock.updateCalls.length === 0, "400 INVALID_INPUT; code still active");
    const ok = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    check("reset_weak_attempts_do_not_consume_code", ok.status === 200 && ok.body.status === "RESET_CONFIRMED" && mock.updateCalls.length === 1, `http=${ok.status} status=${ok.body?.status}`);
  });

  // F. Update failures and precheck failures after code claim.
  await withHarness({}, async ({ mock, base, logs }) => {
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    mock.behavior.updateStatus = 500;
    const failed = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    check("reset_update_500_maps_to_reset_failed", failed.status === 502 && failed.body.status === "RESET_FAILED" && mock.updateCalls.length === 0 && mock.runnerPassword() === MOCK_RUNNER_OLD_PASSWORD, `http=${failed.status} status=${failed.body?.status}`);
    mock.behavior.updateStatus = 200;
    const retry = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    check("reset_failed_update_burns_code", retry.status === 409 && retry.body.status === "AUTHORIZATION_USED" && mock.updateCalls.length === 0, `http=${retry.status} status=${retry.body?.status}`);
    check("reset_update_failure_logs_clean", allLogsClean(logs, [code, NEW_PASSWORD, MOCK_ADMIN_PASSWORD, ...mock.issuedTokens(), TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_LEAK_CANARY]), `entries=${logs.length}`);
  });

  await withHarness({ env: { P32_UPSTREAM_TIMEOUT_MS: "120" } }, async ({ mock, base, logs }) => {
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    mock.behavior.updateDelayMs = 400;
    const started = Date.now();
    const timedOut = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    const elapsed = Date.now() - started;
    check("reset_update_timeout_maps_to_reset_failed", timedOut.status === 502 && timedOut.body.status === "RESET_FAILED" && elapsed < 3000, `http=${timedOut.status} elapsed_ms=${elapsed}`);
    check("reset_update_timeout_logs_clean", allLogsClean(logs, [code, NEW_PASSWORD, MOCK_ADMIN_PASSWORD, TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_LEAK_CANARY]) && logEntriesWellFormed(logs), `entries=${logs.length}`);
  });

  await withHarness({}, async ({ mock, base }) => {
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    mock.behavior.targetGetStatus = 404;
    const blocked = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    check("reset_precheck_failure_blocks_update_and_burns_code", blocked.status === 409 && blocked.body.status === "TARGET_NOT_FOUND" && mock.updateCalls.length === 0, `http=${blocked.status} status=${blocked.body?.status}`);
    mock.behavior.targetGetStatus = 200;
    const retry = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    check("reset_precheck_failure_code_burned", retry.status === 409 && retry.body.status === "AUTHORIZATION_USED" && mock.updateCalls.length === 0, `http=${retry.status} status=${retry.body?.status}`);
  });

  // G. Post-update identity checks.
  const tamperCases = [
    ["role", "RESET_DONE_ROLE_CHANGED"],
    ["aud", "RESET_DONE_ROLE_CHANGED"],
    ["app_metadata", "RESET_DONE_METADATA_CHANGED"],
    ["user_metadata", "RESET_DONE_METADATA_CHANGED"],
    ["email", "RESET_DONE_EMAIL_CHANGED"],
    ["phone", "RESET_DONE_EMAIL_CHANGED"],
    ["id", "RESET_DONE_UID_CHANGED"],
    ["is_anonymous", "RESET_DONE_IDENTITY_CHANGED"],
  ];
  for (const [tamper, expectedStatus] of tamperCases) {
    await withHarness({}, async ({ mock, base, logs }) => {
      const authorized = await createCode(base);
      const code = authorized.body.authorization_code;
      const callsBefore = mock.calls.length;
      mock.behavior.updateTamper = tamper;
      const res = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
      const slice = mock.calls.slice(callsBefore);
      check(`reset_post_update_${tamper}_detected`, res.status === 502 && res.body.status === expectedStatus && mock.updateCalls.length === 1 && slice.filter((call) => call.path.startsWith("/rest/v1/")).length === 0 && !slice.some((call) => call.path === "/auth/v1/token"), `http=${res.status} status=${res.body?.status}`);
      const replay = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD_B });
      check(`reset_post_update_${tamper}_code_used`, replay.status === 409 && replay.body.status === "AUTHORIZATION_USED" && mock.updateCalls.length === 1, `http=${replay.status} status=${replay.body?.status}`);
      check(`reset_post_update_${tamper}_logs_clean_and_sessions_revoked`, allLogsClean(logs, [code, NEW_PASSWORD, MOCK_ADMIN_PASSWORD, ...mock.issuedTokens(), MOCK_LEAK_CANARY]) && mock.activeSessionCount(ADMIN_UID) === 0 && mock.activeSessionCount(TARGET_UID) === 0, `entries=${logs.length}`);
    });
  }

  // H. Post-reset role, token and permission verification failures.
  const verifyCases = [
    ["hook_inactive_role_authenticated", { hookActive: false }, "RESET_DONE_ROLE_NOT_VERIFIED"],
    ["runner_role_override", { runnerTokenRole: "authenticated" }, "RESET_DONE_ROLE_NOT_VERIFIED"],
    ["runner_token_hs256", { runnerTokenAlg: "HS256" }, "RESET_DONE_ROLE_NOT_VERIFIED"],
    ["runner_token_sub_other", { runnerTokenSub: OTHER_UID }, "RESET_DONE_UID_NOT_VERIFIED"],
    ["runner_token_anonymous", { runnerTokenAnonymous: true }, "RESET_DONE_UID_NOT_VERIFIED"],
    ["runner_token_expired", { runnerTokenExpired: true }, "RESET_DONE_TOKEN_NOT_VERIFIED"],
    ["runner_signin_400", { runnerSignInStatus: 400 }, "RESET_DONE_SIGNIN_FAILED"],
    ["server_time_401", { serverTimeStatus: 401 }, "RESET_DONE_RPC_DENIED"],
    ["server_time_500", { serverTimeStatus: 500 }, "RESET_DONE_STORE_UNAVAILABLE"],
    ["server_time_406", { serverTimeStatus: 406 }, "RESET_DONE_SCHEMA_NOT_EXPOSED"],
    ["server_time_invalid_body", { serverTimeBody: { protocol: "wrong", server_now: "not-a-date" } }, "RESET_DONE_RPC_RESPONSE_INVALID"],
    ["reservation_403", { reservationStatus: 403 }, "RESET_DONE_RPC_DENIED"],
    ["reservation_invalid_body", { reservationBody: [] }, "RESET_DONE_RPC_RESPONSE_INVALID"],
    ["table_read_allowed", { tableStatus: 200, tableBody: [] }, "RESET_DONE_PERMISSION_NOT_RESTRICTED"],
    ["table_schema_not_exposed", { tableStatus: 406, tableBody: { code: "PGRST106", message: "not exposed" } }, "RESET_DONE_SCHEMA_NOT_EXPOSED"],
    ["table_other_status", { tableStatus: 418, tableBody: { code: "XX000" } }, "RESET_DONE_PERMISSION_CHECK_FAILED"],
  ];
  for (const [name, behavior, expectedStatus] of verifyCases) {
    await withHarness({}, async ({ mock, base, logs }) => {
      const authorized = await createCode(base);
      const code = authorized.body.authorization_code;
      Object.assign(mock.behavior, behavior);
      const res = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
      check(`reset_verify_${name}`, res.status === 502 && res.body.status === expectedStatus && mock.updateCalls.length === 1 && res.text === JSON.stringify({ status: expectedStatus }), `http=${res.status} status=${res.body?.status}`);
      check(`reset_verify_${name}_clean`, allLogsClean(logs, [code, NEW_PASSWORD, MOCK_ADMIN_PASSWORD, ...mock.issuedTokens(), TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_LEAK_CANARY]) && mock.activeSessionCount(TARGET_UID) === 0 && mock.activeSessionCount(ADMIN_UID) === 0, `entries=${logs.length}`);
    });
  }

  await withHarness({ env: { P32_UPSTREAM_TIMEOUT_MS: "120" } }, async ({ mock, base, logs }) => {
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    mock.behavior.serverTimeDelayMs = 400;
    const started = Date.now();
    const timedOut = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    const elapsed = Date.now() - started;
    check("reset_verify_timeout_maps_to_verify_unavailable", timedOut.status === 502 && timedOut.body.status === "RESET_DONE_VERIFY_UNAVAILABLE" && elapsed < 3000, `http=${timedOut.status} elapsed_ms=${elapsed}`);
    check("reset_verify_timeout_logs_clean_and_session_revoked", allLogsClean(logs, [code, NEW_PASSWORD, MOCK_ADMIN_PASSWORD, TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_LEAK_CANARY]) && mock.activeSessionCount(TARGET_UID) === 0 && mock.activeSessionCount(ADMIN_UID) === 0, `entries=${logs.length}`);
  });

  await withHarness({ mockOptions: { behavior: { logoutStatus: 500 } } }, async ({ mock, base }) => {
    const authorized = await createCode(base);
    const code = authorized.body.authorization_code;
    const res = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
    check("reset_logout_failure_is_best_effort", res.status === 200 && res.body.status === "RESET_CONFIRMED" && mock.updateCalls.length === 1 && mock.activeSessionCount(TARGET_UID) === 1, `http=${res.status} status=${res.body?.status}`);
  });

  // I. HTTP hygiene, headers, routing and body limits.
  await withHarness({}, async ({ mock, base, logs }) => {
    const responses = [];
    const htmlRes = await fetch(`${base}/`);
    responses.push(htmlRes);
    const html = await htmlRes.text();
    const headers = htmlRes.headers;
    check("http_index_headers_strict", htmlRes.status === 200 && headers.get("content-security-policy") === EXPECTED_CSP && headers.get("cache-control") === "no-store, no-transform, max-age=0" && headers.get("pragma") === "no-cache" && headers.get("referrer-policy") === "no-referrer" && headers.get("x-content-type-options") === "nosniff" && headers.get("permissions-policy") === "camera=(), microphone=(), geolocation=(), payment=(), usb=()" && headers.get("cross-origin-resource-policy") === "same-origin" && headers.get("x-permitted-cross-domain-policies") === "none" && headers.get("x-frame-options") === "DENY" && headers.get("strict-transport-security") === "max-age=31536000", "all security headers exact");
    check("http_no_cookie_no_cors_headers", !headers.get("set-cookie") && !headers.get("access-control-allow-origin") && !headers.get("access-control-allow-credentials"), "no Set-Cookie or CORS");
    const assetChecks = [];
    for (const [route, type] of [["/app.js", "text/javascript"], ["/style.css", "text/css"], ["/integrity.js", "text/javascript"], ["/robots.txt", "text/plain"], ["/index.html", "text/html"]]) {
      const res = await fetch(`${base}${route}`);
      responses.push(res);
      const text = await res.text();
      assetChecks.push(res.status === 200 && (res.headers.get("content-type") || "").startsWith(type) && noSecret(text, [TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY]) && !text.includes("MOCK_LEAK_CANARY"));
    }
    check("http_static_assets_served_without_keys", assetChecks.every(Boolean), `checked=${assetChecks.length}`);
    const head = await fetch(`${base}/`, { method: "HEAD" });
    check("http_head_returns_empty_200", head.status === 200 && (await head.text()) === "", `status=${head.status}`);
    const postStatic = await fetch(`${base}/`, { method: "POST", body: "x" });
    const deleteStatic = await fetch(`${base}/app.js`, { method: "DELETE" });
    check("http_static_write_methods_405", postStatic.status === 405 && postStatic.headers.get("allow") === "GET, HEAD" && deleteStatic.status === 405 && deleteStatic.headers.get("allow") === "GET, HEAD", "Allow GET, HEAD");
    const getApi = await fetch(`${base}/api/reset`);
    const putApi = await fetch(`${base}/api/reset`, { method: "PUT", body: "{}" });
    check("http_api_non_post_405_json", getApi.status === 405 && getApi.headers.get("allow") === "POST" && (await getApi.json()).status === "METHOD_NOT_ALLOWED" && putApi.status === 405, "Allow POST");
    const wrongType = await postJson(base, "/api/reset", null, { rawBody: "{}", headers: { "Content-Type": "text/plain" } });
    check("http_api_requires_json_content_type", wrongType.status === 415 && wrongType.body.status === "UNSUPPORTED_MEDIA_TYPE", `http=${wrongType.status} status=${wrongType.body?.status}`);
    const evilOrigin = await postJson(base, "/api/reset", { authorization_code: UNKNOWN_CODE, new_password: NEW_PASSWORD }, { headers: { Origin: "https://evil.invalid" } });
    const crossSite = await postJson(base, "/api/reset", { authorization_code: UNKNOWN_CODE, new_password: NEW_PASSWORD }, { headers: { "Sec-Fetch-Site": "cross-site" } });
    check("http_api_rejects_cross_origin_and_cross_site", evilOrigin.status === 403 && evilOrigin.body.status === "ORIGIN_REJECTED" && crossSite.status === 403 && crossSite.body.status === "ORIGIN_REJECTED" && mock.calls.length === 0, `origin=${evilOrigin.status} sec-fetch=${crossSite.status}`);
    const sameOrigin = await postJson(base, "/api/reset", { authorization_code: UNKNOWN_CODE, new_password: NEW_PASSWORD }, { headers: { Origin: base, "Sec-Fetch-Site": "same-origin" } });
    check("http_api_accepts_same_origin_request", sameOrigin.status === 400 && sameOrigin.body.status === "AUTHORIZATION_INVALID", `http=${sameOrigin.status} status=${sameOrigin.body?.status}`);
    const nullOriginNoSite = await postJson(base, "/api/reset", { authorization_code: UNKNOWN_CODE, new_password: NEW_PASSWORD }, { headers: { Origin: "null" } });
    const nullOriginCrossSite = await postJson(base, "/api/reset", { authorization_code: UNKNOWN_CODE, new_password: NEW_PASSWORD }, { headers: { Origin: "null", "Sec-Fetch-Site": "cross-site" } });
    const nullOriginSameOrigin = await postJson(base, "/api/reset", { authorization_code: UNKNOWN_CODE, new_password: NEW_PASSWORD }, { headers: { Origin: "null", "Sec-Fetch-Site": "same-origin" } });
    check("http_api_null_origin_only_with_same_origin_fetch_metadata", nullOriginNoSite.status === 403 && nullOriginNoSite.body.status === "ORIGIN_REJECTED" && nullOriginCrossSite.status === 403 && nullOriginCrossSite.body.status === "ORIGIN_REJECTED" && nullOriginSameOrigin.status === 400 && nullOriginSameOrigin.body.status === "AUTHORIZATION_INVALID", `${nullOriginNoSite.status}/${nullOriginCrossSite.status}/${nullOriginSameOrigin.status}`);
    const badQueries = await Promise.all([
      fetch(`${base}/api/reset?x=1`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }),
      fetch(`${base}/index.html?x=1`),
      fetch(`${base}/?x=1`),
    ]);
    check("http_query_strings_rejected_404", badQueries.every((res) => res.status === 404), badQueries.map((res) => res.status).join(","));
    const hiddenPaths = ["/server.mjs", "/reset_service.mjs", "/package.json", "/package-lock.json", "/.env", "/README.md", "/worker.js", "/../server.mjs", "/missing", "/api/unknown"];
    const hiddenStatuses = [];
    for (const hidden of hiddenPaths) {
      const res = await fetch(`${base}${hidden}`);
      hiddenStatuses.push(res.status);
    }
    check("http_unknown_and_private_paths_404", hiddenStatuses.every((status) => status === 404), hiddenStatuses.join(","));
    const malformed = await postJson(base, "/api/reset", null, { rawBody: "{not-json" });
    const empty = await postJson(base, "/api/reset", null, { rawBody: "" });
    check("http_malformed_and_empty_json_400", malformed.status === 400 && malformed.body.status === "INVALID_INPUT" && empty.status === 400 && empty.body.status === "INVALID_INPUT", `${malformed.status}/${empty.status}`);
    const oversizedPayload = JSON.stringify({ authorization_code: UNKNOWN_CODE, new_password: "a".repeat(MAX_BODY_BYTES + 100) });
    const oversized = await postJson(base, "/api/reset", null, { rawBody: oversizedPayload });
    check("http_oversized_body_413", oversized.status === 413 && oversized.body.status === "REQUEST_TOO_LARGE", `http=${oversized.status} status=${oversized.body?.status}`);
    const secretPathRes = await fetch(`${base}/very-secret-path-should-not-be-logged`);
    check("http_unknown_path_not_logged", secretPathRes.status === 404 && !JSON.stringify(logs).includes("very-secret-path"), "log uses fixed label only");
    check("http_logs_fixed_shape_no_input_data", logEntriesWellFormed(logs) && logs.every((entry) => ["UNKNOWN", "STATIC_INDEX", "STATIC_APP", "STATIC_STYLE", "STATIC_INTEGRITY", "STATIC_ROBOTS", "API_RESET", "API_AUTHORIZE"].includes(entry.route)), `entries=${logs.length}`);
    check("http_no_responses_set_cookie_or_cors", responses.every((res) => !res.headers.get("set-cookie") && !res.headers.get("access-control-allow-origin")), `responses=${responses.length}`);
  });
}

async function runSubprocessChecks() {
  const mock = await createMockSupabase();
  try {
    const env = {
      PATH: process.env.PATH || "",
      HOME: process.env.HOME || "/tmp",
      ...baseEnv(mock),
    };
    const child = spawn(process.execPath, [SERVER_FILE], {
      cwd: RESET_DIR,
      env,
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk) => {
      stdout += chunk.toString("utf8");
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk.toString("utf8");
    });
    const exited = new Promise((resolve) => child.once("exit", (code, signal) => resolve({ code, signal })));
    let port = 0;
    try {
      port = await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error("startup_timeout")), 10000);
        const poll = setInterval(() => {
          const match = stdout.match(/RESET_SERVER_PORT=(\d+)/);
          if (match) {
            clearInterval(poll);
            clearTimeout(timer);
            resolve(Number(match[1]));
          }
        }, 20);
        child.once("exit", () => {
          clearInterval(poll);
          clearTimeout(timer);
          reject(new Error("startup_exit"));
        });
      });
      const base = `http://127.0.0.1:${port}`;
      const pageRes = await fetch(`${base}/`);
      const authRes = await postJson(base, "/api/admin/authorize", { admin_email: MOCK_ADMIN_EMAIL, admin_password: MOCK_ADMIN_PASSWORD });
      const code = authRes.body && typeof authRes.body.authorization_code === "string" ? authRes.body.authorization_code : "";
      const resetRes = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
      const replayRes = await postJson(base, "/api/reset", { authorization_code: code, new_password: NEW_PASSWORD });
      let e2eOk = false;
      try {
        e2eOk = pageRes.status === 200 && authRes.status === 201 && authRes.body.status === "AUTHORIZATION_CREATED" && resetRes.status === 200 && resetRes.body.status === "RESET_CONFIRMED" && replayRes.status === 409 && replayRes.body.status === "AUTHORIZATION_USED" && mock.updateCalls.length === 1 && mock.violations.length === 0;
      } catch {
        e2eOk = false;
      }
      check("subprocess_real_entrypoint_end_to_end", e2eOk, `page=${pageRes.status} authorize=${authRes.status} reset=${resetRes.status} replay=${replayRes.status} updates=${mock.updateCalls.length}`);
    } finally {
      child.kill("SIGTERM");
    }
    const exit = await Promise.race([exited, new Promise((resolve) => setTimeout(() => resolve({ code: "timeout", signal: null }), 5000))]);
    if (child.exitCode === null) child.kill("SIGKILL");
    const outputSecrets = [MOCK_ADMIN_PASSWORD, NEW_PASSWORD, MOCK_RUNNER_OLD_PASSWORD, ...mock.issuedTokens(), TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_ADMIN_EMAIL, MOCK_RUNNER_EMAIL, MOCK_LEAK_CANARY];
    const codeMaybe = stdout.match(/p32r_[A-Za-z0-9_-]{43}/);
    check("subprocess_output_has_no_password_token_key_or_code", !codeMaybe && noSecret(stdout + stderr, outputSecrets), `stdout_bytes=${stdout.length} stderr_bytes=${stderr.length}`);
    const lines = stdout.split("\n").filter(Boolean);
    const jsonLines = lines.filter((line) => line !== `RESET_SERVER_PORT=${stdout.match(/RESET_SERVER_PORT=(\d+)/)?.[1] || ""}`);
    let parsedOk = true;
    for (const line of jsonLines) {
      try {
        const entry = JSON.parse(line);
        if (!entry || typeof entry.event !== "string") parsedOk = false;
        if (entry.event === "REQUEST") {
          const keys = Object.keys(entry).sort().join(",");
          if (keys !== "event,http,method,route,status,ts") parsedOk = false;
          if (typeof entry.route !== "string" || !/^[A-Z_]+$/.test(entry.route)) parsedOk = false;
        }
        if (entry.event === "STARTUP") {
          const keys = Object.keys(entry).sort().join(",");
          if (keys !== "bind,event,port,test_mode,ts,target_uid" && keys !== "bind,event,port,target_uid,test_mode,ts") parsedOk = false;
        }
      } catch {
        parsedOk = false;
      }
    }
    check("subprocess_stdout_is_fixed_json_logs_only", parsedOk && stderr === "" && exit.code === 0, `lines=${lines.length} exit=${exit.code} stderr_bytes=${stderr.length}`);
  } finally {
    await mock.close();
  }

  const badEnv = {
    PATH: process.env.PATH || "",
    HOME: process.env.HOME || "/tmp",
    P32_ADMIN_USER_IDS: ADMIN_UID,
  };
  const child = spawn(process.execPath, [SERVER_FILE], {
    cwd: RESET_DIR,
    env: badEnv,
    stdio: ["ignore", "pipe", "pipe"],
  });
  let out = "";
  let err = "";
  child.stdout.on("data", (chunk) => {
    out += chunk.toString("utf8");
  });
  child.stderr.on("data", (chunk) => {
    err += chunk.toString("utf8");
  });
  const code = await new Promise((resolve) => child.once("exit", (exitCode) => resolve(exitCode)));
  check("subprocess_refuses_start_without_real_config", code === 1 && err === "STARTUP_FAILED=CONFIG_SERVICE_KEY_INVALID_OR_MISSING\n" && out === "", `exit=${code}`);
}

async function runBrowserChecks() {
  if (skipBrowser) {
    return;
  }
  let playwright;
  try {
    const require = createRequire(import.meta.url);
    playwright = require(PW_MODULE);
  } catch (error) {
    check("browser_iphone_flow", false, `playwright_unavailable_${error && error.name ? error.name : "error"}`);
    return;
  }
  const { chromium, webkit, devices } = playwright;
  let browser = null;
  try {
    await withHarness({}, async ({ mock, base, logs }) => {
      try {
        browser = BROWSER_KIND === "chromium" ? await chromium.launch({ headless: true }) : await webkit.launch({ headless: true });
      } catch (error) {
        check("browser_launch", false, error && error.name ? error.name : "launch_error");
        return;
      }
      browserInfo.version = browser.version();
      const context = await browser.newContext({ ...devices[DEVICE_NAME], serviceWorkers: "block" });
      const page = await context.newPage();
      const consoleMessages = [];
      const pageErrors = [];
      const requests = [];
      page.on("console", (message) => consoleMessages.push({ type: message.type(), text: message.text() }));
      page.on("pageerror", (error) => pageErrors.push(String(error && error.message ? error.message : error)));
      page.on("request", (request) => requests.push({ url: request.url(), method: request.method() }));
      try {
        await page.goto(`${base}/`, { waitUntil: "load" });
        await page.waitForFunction(() => document.getElementById("integrity-status")?.textContent === "SOURCE_VERIFIED", null, { timeout: 10000 });
        browserInfo.user_agent = await page.evaluate(() => navigator.userAgent);
        browserInfo.ran = true;
        const pageHash = sha256Hex(Buffer.from(await page.content(), "utf8"));
        void pageHash;

        const gate = await page.evaluate(() => {
          const ids = ["admin-email", "admin-password", "authorize", "reset-code", "new-password", "confirm-password", "reset"];
          const disabled = ids.filter((id) => document.getElementById(id)?.disabled);
          const layout = {};
          for (const id of ids) {
            const el = document.getElementById(id);
            const rect = el.getBoundingClientRect();
            layout[id] = { height: rect.height, width: rect.width, fontSize: Number.parseFloat(getComputedStyle(el).fontSize) };
          }
          const panel = document.querySelector(".panel").getBoundingClientRect();
          return {
            status: document.getElementById("integrity-status")?.textContent,
            sourceId: document.getElementById("source-id")?.textContent,
            state: document.getElementById("integrity")?.dataset.state,
            disabled,
            layout,
            innerWidth: window.innerWidth,
            innerHeight: window.innerHeight,
            scrollWidth: document.documentElement.scrollWidth,
            panelLeft: panel.left,
            panelRight: panel.right,
            ontouchstart: "ontouchstart" in window,
            coarse: window.matchMedia("(pointer: coarse)").matches,
            hoverNone: window.matchMedia("(hover: none)").matches,
            secure: window.isSecureContext,
            storageKeys: Object.keys(window.localStorage).length + Object.keys(window.sessionStorage).length,
            cookie: document.cookie,
            approvalHidden: document.getElementById("approval")?.hidden,
          };
        });
        check("browser_integrity_gate_verified", gate.status === "SOURCE_VERIFIED" && gate.state === "pass" && gate.sourceId === PINNED_SOURCE_ID, `${gate.status} ${gate.sourceId}`);
        check("browser_controls_enabled_after_gate", gate.disabled.length === 0, `disabled=${gate.disabled.length}`);
        check("browser_iphone_layout_no_overflow", gate.scrollWidth <= gate.innerWidth + 1 && gate.panelLeft >= 0 && gate.panelRight <= gate.innerWidth + 1, `viewport=${gate.innerWidth}x${gate.innerHeight} scroll=${gate.scrollWidth} panel=${Math.round(gate.panelLeft)}..${Math.round(gate.panelRight)}`);
        const inputIds = ["admin-email", "admin-password", "reset-code", "new-password", "confirm-password"];
        check("browser_iphone_touch_targets_and_16px_text", inputIds.every((id) => gate.layout[id].height >= 44 && gate.layout[id].fontSize >= 16) && gate.layout.authorize.height >= 48 && gate.layout.reset.height >= 48, JSON.stringify(Object.fromEntries(Object.entries(gate.layout).map(([k, v]) => [k, Math.round(v.height)]))));
        check("browser_iphone_profile_and_secure_context", browserInfo.user_agent.includes("iPhone") && browserInfo.user_agent.includes("Safari") && gate.ontouchstart === true && gate.coarse === true && gate.hoverNone === true && gate.secure === true, browserInfo.user_agent);
        check("browser_initial_state_empty_and_approval_hidden", gate.storageKeys === 0 && gate.cookie === "" && gate.approvalHidden === true, "no storage, cookie or approval code");
        check("browser_gate_makes_no_api_or_supabase_request", requests.every((request) => request.url.startsWith(base)) && requests.every((request) => !request.url.includes("/api/")) && mock.calls.length === 0, `requests=${requests.length}`);

        // Admin approval step.
        mock.behavior.adminSignInStatus = 200;
        await page.fill("#admin-email", MOCK_ADMIN_EMAIL);
        await page.fill("#admin-password", MOCK_ADMIN_PASSWORD);
        await page.tap("#authorize");
        await page.waitForFunction(() => document.getElementById("authorize-status")?.textContent === "AUTHORIZATION_CREATED", null, { timeout: 10000 });
        const approval = await page.evaluate(() => ({
          status: document.getElementById("authorize-status")?.textContent,
          code: document.getElementById("approval-code")?.textContent || "",
          hidden: document.getElementById("approval")?.hidden,
          expiry: document.getElementById("approval-expiry")?.textContent || "",
          adminPassword: document.getElementById("admin-password")?.value,
          adminEmail: document.getElementById("admin-email")?.value,
          storage: Object.keys(window.localStorage).length + Object.keys(window.sessionStorage).length,
          cookie: document.cookie,
          url: window.location.href,
        }));
        const code = approval.code;
        check("browser_admin_authorization_creates_one_time_code", approval.status === "AUTHORIZATION_CREATED" && /^p32r_[A-Za-z0-9_-]{43}$/.test(code) && approval.hidden === false && approval.expiry.includes("works once"), `status=${approval.status} code_shown=${/^p32r_/.test(code)}`);
        check("browser_admin_password_cleared_after_request", approval.adminPassword === "" && approval.adminEmail === "" && approval.storage === 0 && approval.cookie === "" && approval.url === `${base}/`, "cleared; no storage/cookie/url data");
        const contentAfterApprove = await page.content();
        const bodyTextAfterApprove = await page.locator("body").innerText();
        check("browser_admin_password_not_in_dom_or_url", !contentAfterApprove.includes(MOCK_ADMIN_PASSWORD) && !bodyTextAfterApprove.includes(MOCK_ADMIN_PASSWORD) && noSecret(approval.url, [MOCK_ADMIN_PASSWORD, code]), "admin password absent");
        check("browser_admin_step_no_console_or_page_errors", consoleMessages.length === 0 && pageErrors.length === 0, `console=${consoleMessages.length} errors=${pageErrors.length} ${JSON.stringify(consoleMessages).slice(0, 180)}`);

        // Reset step.
        await page.fill("#reset-code", code);
        await page.fill("#new-password", NEW_PASSWORD);
        await page.fill("#confirm-password", NEW_PASSWORD);
        await page.tap("#reset");
        await page.waitForFunction(() => document.getElementById("reset-status")?.textContent === "RESET_CONFIRMED", null, { timeout: 10000 });
        const afterReset = await page.evaluate(() => ({
          status: document.getElementById("reset-status")?.textContent,
          codeValue: document.getElementById("reset-code")?.value,
          newValue: document.getElementById("new-password")?.value,
          confirmValue: document.getElementById("confirm-password")?.value,
          approvalHidden: document.getElementById("approval")?.hidden,
          approvalCode: document.getElementById("approval-code")?.textContent,
          storage: Object.keys(window.localStorage).length + Object.keys(window.sessionStorage).length,
          cookie: document.cookie,
          url: window.location.href,
        }));
        const contentAfterReset = await page.content();
        const bodyTextAfterReset = await page.locator("body").innerText();
        check("browser_reset_confirmed_and_inputs_cleared", afterReset.status === "RESET_CONFIRMED" && afterReset.codeValue === "" && afterReset.newValue === "" && afterReset.confirmValue === "" && afterReset.approvalHidden === true && afterReset.approvalCode === "PENDING" && afterReset.storage === 0 && afterReset.cookie === "" && afterReset.url === `${base}/`, `status=${afterReset.status}`);
        check("browser_reset_no_secret_in_dom_or_url", noSecret(contentAfterReset + bodyTextAfterReset + afterReset.url, [MOCK_ADMIN_PASSWORD, MOCK_RUNNER_OLD_PASSWORD, NEW_PASSWORD, code]) && bodyTextAfterReset.includes("RESET_CONFIRMED"), "secrets absent");
        check("browser_success_no_console_or_page_errors", consoleMessages.length === 0 && pageErrors.length === 0, `console=${consoleMessages.length} errors=${pageErrors.length} ${JSON.stringify(consoleMessages).slice(0, 180)}`);
        const allRequestsSameOrigin = requests.every((request) => request.url.startsWith(`${base}/`) || request.url === base);
        const apiRequests = requests.filter((request) => request.url.includes("/api/"));
        check("browser_requests_same_origin_only", allRequestsSameOrigin && apiRequests.length === 2 && apiRequests[0].url === `${base}/api/admin/authorize` && apiRequests[1].url === `${base}/api/reset`, `requests=${requests.length} api=${apiRequests.length}`);
        check("browser_success_mock_updated_once_and_sessions_revoked", mock.updateCalls.length === 1 && mock.updateCalls[0].fields.join(",") === "password" && mock.updateCalls[0].unexpectedFields.length === 0 && mock.runnerPassword() === NEW_PASSWORD && mock.activeSessionCount(ADMIN_UID) === 0 && mock.activeSessionCount(TARGET_UID) === 0 && mock.violations.length === 0, `updates=${mock.updateCalls.length} violations=${mock.violations.length}`);
        const apiLogs = logs.filter((entry) => entry.route.startsWith("API_"));
        check("browser_api_logs_no_secret_or_code", allLogsClean(logs, [MOCK_ADMIN_PASSWORD, NEW_PASSWORD, MOCK_RUNNER_OLD_PASSWORD, code, ...mock.issuedTokens(), TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_ADMIN_EMAIL, MOCK_RUNNER_EMAIL, MOCK_LEAK_CANARY]) && logEntriesWellFormed(logs) && apiLogs.length === 2 && apiLogs.some((entry) => entry.status === "AUTHORIZATION_CREATED") && apiLogs.some((entry) => entry.status === "RESET_CONFIRMED"), `api_logs=${apiLogs.length}`);

        // Replay of the burned code in the browser.
        await page.fill("#reset-code", code);
        await page.fill("#new-password", NEW_PASSWORD);
        await page.fill("#confirm-password", NEW_PASSWORD);
        await page.tap("#reset");
        await page.waitForFunction(() => document.getElementById("reset-status")?.textContent === "AUTHORIZATION_USED", null, { timeout: 10000 });
        check("browser_replay_shows_code_used", (await page.locator("#reset-status").innerText()) === "AUTHORIZATION_USED" && mock.updateCalls.length === 1, "AUTHORIZATION_USED");

        // Client-side validation before any request.
        const apiCountBeforeValidation = requests.filter((request) => request.url.includes("/api/")).length;
        await page.fill("#reset-code", UNKNOWN_CODE);
        await page.fill("#new-password", NEW_PASSWORD);
        await page.fill("#confirm-password", `${NEW_PASSWORD}-different`);
        await page.tap("#reset");
        await page.waitForFunction(() => document.getElementById("reset-status")?.textContent === "PASSWORD_MISMATCH", null, { timeout: 5000 });
        await page.fill("#reset-code", UNKNOWN_CODE);
        await page.fill("#new-password", WEAK_TOO_SHORT);
        await page.fill("#confirm-password", WEAK_TOO_SHORT);
        await page.tap("#reset");
        await page.waitForFunction(() => document.getElementById("reset-status")?.textContent === "NEW_PASSWORD_WEAK", null, { timeout: 5000 });
        await page.fill("#reset-code", "not-a-valid-code");
        await page.fill("#new-password", NEW_PASSWORD);
        await page.fill("#confirm-password", NEW_PASSWORD);
        await page.tap("#reset");
        await page.waitForFunction(() => document.getElementById("reset-status")?.textContent === "AUTHORIZATION_INVALID", null, { timeout: 5000 });
        const apiCountAfterValidation = requests.filter((request) => request.url.includes("/api/")).length;
        check("browser_client_validation_shows_codes_without_request", apiCountAfterValidation === apiCountBeforeValidation, "PASSWORD_MISMATCH / NEW_PASSWORD_WEAK / AUTHORIZATION_INVALID offline");

        // Page hide and show clears secrets.
        await page.fill("#admin-email", MOCK_ADMIN_EMAIL);
        await page.fill("#admin-password", MOCK_ADMIN_PASSWORD);
        await page.fill("#reset-code", UNKNOWN_CODE);
        await page.fill("#new-password", NEW_PASSWORD);
        await page.fill("#confirm-password", NEW_PASSWORD);
        await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
        const afterHide = await page.evaluate(() => ({
          admin: document.getElementById("admin-password").value,
          adminEmail: document.getElementById("admin-email").value,
          code: document.getElementById("reset-code").value,
          pw: document.getElementById("new-password").value,
          confirm: document.getElementById("confirm-password").value,
          approvalHidden: document.getElementById("approval").hidden,
        }));
        await page.evaluate(() => window.dispatchEvent(new Event("pageshow")));
        const statusesAfterShow = await page.evaluate(() => ({
          authorize: document.getElementById("authorize-status").textContent,
          reset: document.getElementById("reset-status").textContent,
        }));
        check("browser_pagehide_clears_secrets_and_pageshow_resets_status", afterHide.admin === "" && afterHide.adminEmail === "" && afterHide.code === "" && afterHide.pw === "" && afterHide.confirm === "" && afterHide.approvalHidden === true && statusesAfterShow.authorize === "IDLE" && statusesAfterShow.reset === "IDLE", "cleared");
        const expectedResourceConsole = consoleMessages.every((message) => message.type === "error" && /Failed to load resource/.test(message.text) && /409/.test(message.text));
        const sensitiveForConsole = [MOCK_ADMIN_PASSWORD, NEW_PASSWORD, MOCK_RUNNER_OLD_PASSWORD, code, ...mock.issuedTokens(), TEST_SERVICE_KEY, TEST_PUBLISHABLE_KEY, MOCK_LEAK_CANARY];
        check("browser_final_console_only_expected_409_resource_message", pageErrors.length === 0 && expectedResourceConsole && noSecret(JSON.stringify(consoleMessages), sensitiveForConsole) && consoleMessages.length <= 1, `console=${consoleMessages.length} errors=${pageErrors.length} ${JSON.stringify(consoleMessages).slice(0, 180)}`);
      } finally {
        await context.close().catch(() => {});
      }

      // Screenshot scene. Playwright WebKit injects a screenshot-only
      // stylesheet that the strict CSP blocks, so capture it on a separate
      // page after the interactive flow has been checked.
      {
        const shotContext = await browser.newContext({ ...devices[DEVICE_NAME], serviceWorkers: "block" });
        const shotPage = await shotContext.newPage();
        try {
          await shotPage.goto(`${base}/`, { waitUntil: "load" });
          await shotPage.waitForFunction(() => document.getElementById("integrity-status")?.textContent === "SOURCE_VERIFIED", null, { timeout: 10000 });
          const screenshotPath = path.join(OUT_DIR, "iphone_preview.png");
          await shotPage.screenshot({ path: screenshotPath, fullPage: true });
          browserInfo.screenshot = "audit_runner_password_reset/iphone_preview.png";
          check("browser_screenshot_saved", fs.existsSync(screenshotPath) && fs.statSync(screenshotPath).size > 1000, `bytes=${fs.existsSync(screenshotPath) ? fs.statSync(screenshotPath).size : 0}`);
        } catch (error) {
          browserInfo.screenshot = "not_saved";
          check("browser_screenshot_saved", false, error && error.name ? error.name : "screenshot_error");
        } finally {
          await shotContext.close().catch(() => {});
        }
      }

      // Tampered gate scene: modified app.js must stay locked.
      {
        const context2 = await browser.newContext({ ...devices[DEVICE_NAME], serviceWorkers: "block" });
        const page2 = await context2.newPage();
        const apiHits = [];
        const errors2 = [];
        page2.on("request", (request) => {
          if (request.url().includes("/api/")) apiHits.push(request.url());
        });
        page2.on("pageerror", (error) => errors2.push(String(error && error.message ? error.message : error)));
        try {
          const appBytes = fs.readFileSync(path.join(PAGE_DIR, "app.js"));
          await page2.route(`${base}/app.js`, async (route) => {
            await route.fulfill({ status: 200, headers: { "content-type": "text/javascript; charset=utf-8" }, body: Buffer.concat([appBytes, Buffer.from("\n// tampered test bytes\n", "utf8")]) });
          });
          await page2.goto(`${base}/`, { waitUntil: "load" });
          await page2.waitForFunction(() => document.getElementById("integrity-status")?.textContent === "SOURCE_MISMATCH", null, { timeout: 10000 });
          const state2 = await page2.evaluate(() => ({
            status: document.getElementById("integrity-status")?.textContent,
            code: document.getElementById("source-id")?.textContent,
            disabled: ["admin-email", "admin-password", "authorize", "reset-code", "new-password", "confirm-password", "reset"].filter((id) => document.getElementById(id)?.disabled).length,
          }));
          check("browser_tampered_app_js_fails_closed", state2.status === "SOURCE_MISMATCH" && state2.code === "BLOCKED" && state2.disabled === 7 && apiHits.length === 0 && errors2.length === 0, `${state2.status} ${state2.code} disabled=${state2.disabled}`);
        } finally {
          await context2.close().catch(() => {});
        }
      }

      // Tampered source ID scene.
      {
        const context3 = await browser.newContext({ ...devices[DEVICE_NAME], serviceWorkers: "block" });
        const page3 = await context3.newPage();
        const apiHits = [];
        page3.on("request", (request) => {
          if (request.url().includes("/api/")) apiHits.push(request.url());
        });
        try {
          const html = fs.readFileSync(path.join(PAGE_DIR, "index.html"), "utf8");
          const tamperedHtml = html.replace(`data-source-id="${PINNED_SOURCE_ID}"`, 'data-source-id="0000-0000-0000"');
          await page3.route(`${base}/`, async (route) => {
            await route.fulfill({ status: 200, headers: { "content-type": "text/html; charset=utf-8" }, body: tamperedHtml });
          });
          await page3.goto(`${base}/`, { waitUntil: "load" });
          await page3.waitForFunction(() => document.getElementById("integrity-status")?.textContent === "SOURCE_ID_MISMATCH", null, { timeout: 10000 });
          const state3 = await page3.evaluate(() => ({
            status: document.getElementById("integrity-status")?.textContent,
            code: document.getElementById("source-id")?.textContent,
            disabled: ["admin-email", "admin-password", "authorize", "reset-code", "new-password", "confirm-password", "reset"].filter((id) => document.getElementById(id)?.disabled).length,
          }));
          check("browser_tampered_source_id_fails_closed", state3.status === "SOURCE_ID_MISMATCH" && state3.code === "BLOCKED" && state3.disabled === 7 && apiHits.length === 0, `${state3.status} ${state3.code} disabled=${state3.disabled}`);
        } finally {
          await context3.close().catch(() => {});
        }
      }

      // CSP scene: self-only connections and no inline script.
      {
        const context4 = await browser.newContext({ ...devices[DEVICE_NAME], serviceWorkers: "block" });
        const page4 = await context4.newPage();
        const externalRequests = [];
        const errors4 = [];
        page4.on("request", (request) => {
          if (!request.url().startsWith(`${base}/`) && request.url() !== base) externalRequests.push(request.url());
        });
        page4.on("pageerror", (error) => errors4.push(String(error && error.message ? error.message : error)));
        try {
          await page4.goto(`${base}/`, { waitUntil: "load" });
          await page4.waitForFunction(() => document.getElementById("integrity-status")?.textContent === "SOURCE_VERIFIED", null, { timeout: 10000 });
          const csp = await page4.evaluate(async () => {
            const out = {};
            try {
              await fetch("https://example.invalid/");
              out.external = "allowed";
            } catch {
              out.external = "blocked";
            }
            try {
              await fetch("https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token", { method: "POST" });
              out.supabase = "allowed";
            } catch {
              out.supabase = "blocked";
            }
            const script = document.createElement("script");
            script.textContent = "window.__inline_ran = true;";
            document.head.appendChild(script);
            await new Promise((resolve) => setTimeout(resolve, 100));
            out.inlineBlocked = window.__inline_ran !== true;
            return out;
          });
          check("browser_csp_blocks_external_supabase_and_inline", csp.external === "blocked" && csp.supabase === "blocked" && csp.inlineBlocked === true && externalRequests.length === 0 && errors4.length === 0, `${csp.external}/${csp.supabase}/inline=${csp.inlineBlocked}`);
        } finally {
          await context4.close().catch(() => {});
        }
      }
    });
  } finally {
    if (browser) await browser.close().catch(() => {});
  }
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.mkdirSync(path.dirname(logPath), { recursive: true });

  async function safeRun(name, fn) {
    try {
      return await fn();
    } catch (error) {
      check(`${name}_completed_without_throw`, false, error && error.name ? error.name : "error");
      return null;
    }
  }
  const staticData = await runStaticChecks();
  await safeRun("api_scenarios", runApiScenarioChecks);
  await safeRun("subprocess_scenarios", runSubprocessChecks);
  await safeRun("browser_scenarios", runBrowserChecks);

  const failed = checks.filter((item) => !item.pass);
  const summary = {
    status: failed.length === 0 ? "PASS" : "FAIL",
    total: checks.length,
    passed: checks.length - failed.length,
    failed: failed.length,
  };
  const report = {
    checked_utc: new Date().toISOString(),
    purpose: "Build and test a research-only single-account password reset mechanism for the Pareto 3.2 runner using Supabase auth.admin.updateUserById() with mock accounts only",
    branch: "research/pareto32-final-pilot-integration",
    target_uid: TARGET_UID,
    project_ref: PROJECT_REF,
    official_sdk: "@supabase/supabase-js@2.121.0",
    source_id: staticData.sourceId,
    pinned_hashes: staticData.hashes,
    sri: staticData.sri,
    live_supabase_requests: 0,
    real_password_reset: false,
    deployed: false,
    test_mode: "loopback mock Supabase server with mock accounts",
    runner_role_expected: RUNNER_ROLE,
    expected_auth_role: EXPECTED_AUTH_ROLE,
    data_schema: DATA_SCHEMA,
    browser: browserInfo,
    summary,
    checks,
    limitations: [
      "All tests use mock accounts and a loopback mock Supabase Auth/PostgREST server. No live Supabase request was made.",
      "No real password was reset. No account, project setting, deployment or production resource was changed.",
      "The mock server checks paths, headers, key classes and body field names. It does not prove real Supabase server behavior or the real target record contents.",
      "Browser tests use a Playwright device profile, not a physical iPhone. The local server is loopback HTTP; a real deployment needs an HTTPS reverse proxy as described in the README.",
      "Post-reset verification assumes the custom access token hook gives the runner role pareto32_custody_runner and the four read-only RPC permissions match the approved SQL migration.",
      "The post-reset verification sign-in creates a short-lived Supabase session. The mechanism revokes it with a local sign-out. If that sign-out fails, the session expires on its own.",
      "The administrator password sign-in uses Supabase Auth password grant. MFA-enrolled admin accounts need an MFA-capable flow before live use.",
      "JavaScript strings cannot be zeroed. Passwords and tokens stay in memory only and are never logged, stored or returned.",
    ],
  };

  const logLines = [];
  logLines.push(`runner password reset audit ${report.checked_utc}`);
  logLines.push(`source_id=${staticData.sourceId} target_uid=${TARGET_UID} project_ref=${PROJECT_REF}`);
  logLines.push(`browser=${browserInfo.ran ? `${browserInfo.requested_engine} ${browserInfo.version} ${browserInfo.user_agent}` : `NOT_RUN ${browserInfo.skipped_reason}`}`);
  for (const item of checks) {
    logLines.push(`${item.pass ? "PASS" : "FAIL"} ${item.name}${item.detail ? ` :: ${item.detail}` : ""}`);
  }
  logLines.push(`SUMMARY ${JSON.stringify(summary)}`);
  fs.writeFileSync(logPath, `${logLines.join("\n")}\n`, "utf8");
  fs.writeFileSync(outPath, `${JSON.stringify(report, null, 2)}\n`, "utf8");
  console.log(`SUMMARY ${JSON.stringify(summary)}`);
  if (failed.length > 0) {
    process.exitCode = 1;
  }
}

await main();
