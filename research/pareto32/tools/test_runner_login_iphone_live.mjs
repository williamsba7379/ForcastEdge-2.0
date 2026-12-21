#!/usr/bin/env node
// Open the deployed iPhone runner sign-in page in WebKit and check the gate.
// It does not enter credentials or make any Supabase request.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, "..");
const OUT_DIR = path.join(PKG, "audit_runner_login_iphone");
const DEFAULT_URL = "https://pareto32-runner-login-iphone-th8197-preview.freebuff.site";
const EXPECTED_SOURCE_ID = "580B-8837-E1BF";
const PW_MODULE = process.env.P32_PLAYWRIGHT_MODULE || "/tmp/p32-login-test/node_modules/playwright";
const require = createRequire(import.meta.url);
const playwright = require(PW_MODULE);
const BROWSER_NAME = process.env.P32_BROWSER === "chromium" ? "chromium" : "webkit";
const engine = playwright[BROWSER_NAME];
const { devices } = playwright;

const argv = process.argv.slice(2);
let url = DEFAULT_URL;
let outPath = path.join(OUT_DIR, "live_webkit_report.json");
let logPath = path.join(OUT_DIR, "live_webkit.log");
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

async function main() {
  const browser = await engine.launch({ headless: true });
  let context;
  try {
    context = await browser.newContext({ ...devices["iPhone 13"], serviceWorkers: "block" });
    const page = await context.newPage();
    const requests = [];
    const consoleMessages = [];
    const pageErrors = [];
    page.on("request", (request) => requests.push(request.url()));
    page.on("console", (msg) => consoleMessages.push({ type: msg.type(), text: msg.text() }));
    page.on("pageerror", (err) => pageErrors.push(String(err && err.message ? err.message : err)));

    const response = await page.goto(`${url}/`, { waitUntil: "load", timeout: 30000 });
    await page.waitForFunction(
      () => document.getElementById("integrity-status")?.textContent === "SOURCE_VERIFIED",
      null,
      { timeout: 15000 },
    );
    const state = await page.evaluate(() => {
      const controls = {};
      for (const id of ["publishable-key", "email", "password", "sign-in"]) {
        const el = document.getElementById(id);
        const rect = el.getBoundingClientRect();
        controls[id] = {
          disabled: el.disabled,
          height: rect.height,
          fontSize: Number.parseFloat(getComputedStyle(el).fontSize),
        };
      }
      const panel = document.querySelector(".panel").getBoundingClientRect();
      return {
        status: document.getElementById("integrity-status")?.textContent,
        gateState: document.getElementById("integrity")?.dataset.state,
        sourceId: document.getElementById("source-id")?.textContent,
        loginStatus: document.getElementById("status")?.textContent,
        controls,
        viewport: [window.innerWidth, window.innerHeight],
        scrollWidth: document.documentElement.scrollWidth,
        panelLeft: panel.left,
        panelRight: panel.right,
        localStorageKeys: Object.keys(window.localStorage),
        sessionStorageKeys: Object.keys(window.sessionStorage),
        cookie: document.cookie,
        userAgent: navigator.userAgent,
        touchstart: "ontouchstart" in window,
        coarse: window.matchMedia("(pointer: coarse)").matches,
        secure: window.isSecureContext,
      };
    });
    await page.screenshot({
      path: path.join(OUT_DIR, "iphone_preview_live.png"),
      fullPage: true,
    });

    const liveOrigin = new URL(url).origin;
    const externalRequests = requests.filter((requestUrl) => !requestUrl.startsWith(`${liveOrigin}/`));
    const supabaseRequests = requests.filter((requestUrl) =>
      requestUrl.startsWith("https://lsedvcyicbsjtehtnqox.supabase.co/"),
    );
    const secretFreeConsole = consoleMessages.every(
      (msg) => !/sb_publishable_|Bearer |eyJ[A-Za-z0-9_-]{10,}\./.test(msg.text),
    );

    check("live_page_http_200", response && response.status() === 200, `status=${response ? response.status() : "missing"}`);
    check(
      "live_integrity_gate_verified_expected_source_id",
      state.status === "SOURCE_VERIFIED" &&
        state.gateState === "pass" &&
        state.sourceId === EXPECTED_SOURCE_ID,
      `${state.status} ${state.sourceId}`,
    );
    check(
      "live_controls_enabled_only_after_gate",
      Object.values(state.controls).every((control) => control.disabled === false),
      JSON.stringify(state.controls),
    );
    check(
      "live_iphone_layout_fits_without_horizontal_scroll",
      state.scrollWidth <= state.viewport[0] + 1 &&
        state.panelLeft >= 0 &&
        state.panelRight <= state.viewport[0] + 1,
      `viewport=${state.viewport.join("x")} scroll=${state.scrollWidth} panel=${Math.round(state.panelLeft)}..${Math.round(state.panelRight)}`,
    );
    check(
      "live_touch_targets_and_text_are_large_enough",
      state.controls["publishable-key"].height >= 44 &&
        state.controls.email.height >= 44 &&
        state.controls.password.height >= 44 &&
        state.controls["sign-in"].height >= 48 &&
        Object.values(state.controls).every((control) => control.fontSize >= 16),
      JSON.stringify(state.controls),
    );
    check(
      "live_user_agent_is_iphone_safari",
      state.userAgent.includes("iPhone") && state.userAgent.includes("Safari"),
      state.userAgent,
    );
    check(
      "live_touch_and_secure_context_active",
      state.touchstart === true && state.coarse === true && state.secure === true,
      `touchstart=${state.touchstart} coarse=${state.coarse} secure=${state.secure}`,
    );
    check(
      "live_no_storage_or_cookie_before_sign_in",
      state.localStorageKeys.length === 0 &&
        state.sessionStorageKeys.length === 0 &&
        state.cookie === "" &&
        state.loginStatus === "IDLE",
      `local=${state.localStorageKeys.length} session=${state.sessionStorageKeys.length} cookie=${state.cookie} status=${state.loginStatus}`,
    );
    check(
      "live_no_external_or_supabase_requests_before_sign_in",
      externalRequests.length === 0 && supabaseRequests.length === 0,
      `external=${externalRequests.length} supabase=${supabaseRequests.length} total=${requests.length}`,
    );
    check(
      "live_no_page_errors_or_secret_console",
      pageErrors.length === 0 && secretFreeConsole,
      `errors=${pageErrors.length} console=${consoleMessages.length}`,
    );

    const failed = checks.filter((item) => !item.pass);
    const report = {
      checked_utc: new Date().toISOString(),
      purpose: "Open the deployed iPhone sign-in page in WebKit and verify the source gate without credentials",
      url,
      browser: `Playwright ${BROWSER_NAME} headless`,
      browser_version: browser.version(),
      device_profile: "iPhone 13",
      observed_user_agent: state.userAgent,
      source_id: state.sourceId,
      requests_before_sign_in: requests,
      console_messages: consoleMessages,
      page_errors: pageErrors,
      live_auth_login_tested: false,
      live_supabase_requests_made: false,
      live_project_mutated: false,
      warning: "Research only. NO BET. No real reservation, account change, password reset, production change, paid service, ATS work or token output.",
      summary: {
        status: failed.length === 0 ? "PASS" : "FAIL",
        total: checks.length,
        passed: checks.length - failed.length,
        failed: failed.length,
      },
      checks,
    };
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.mkdirSync(path.dirname(logPath), { recursive: true });
    fs.writeFileSync(outPath, `${JSON.stringify(report, null, 2)}\n`);
    const logLines = [
      `runner login iphone live webkit ${report.checked_utc}`,
      `url=${url}`,
      `source_id=${state.sourceId}`,
      ...checks.map((item) => `${item.pass ? "PASS" : "FAIL"} ${item.name}${item.detail ? ` :: ${item.detail}` : ""}`),
      JSON.stringify(report.summary),
    ];
    fs.writeFileSync(logPath, `${logLines.join("\n")}\n`);
    console.log(JSON.stringify(report.summary));
    process.exitCode = failed.length === 0 ? 0 : 1;
  } finally {
    if (context) await context.close().catch(() => {});
    await browser.close().catch(() => {});
  }
}

main().catch((error) => {
  console.error(`LIVE_WEBKIT_ERROR ${error && error.stack ? error.stack : error}`);
  process.exitCode = 2;
});
