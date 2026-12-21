// Research-only single-account password reset service for the Pareto 3.2 runner.
// Research only. NO BET. No real password was reset by this code or its tests.
//
// Security properties:
// - Target UID and staging project URL are compile-time constants.
// - Administrator and service keys stay in server memory/env. They are never
//   returned to the browser and never logged.
// - Administrator authorization is verified independently by Supabase Auth
//   (password grant, then GET /auth/v1/user with the issued token) and must
//   match a server-side UUID allowlist that excludes the target UID.
// - One-time authorizations are 256-bit random codes stored as SHA-256 hashes,
//   with a TTL, an atomic single-use claim before any network call, a small
//   active-code cap, and a failed-attempt window.
// - The only mutation is auth.admin.updateUserById(TARGET_UID, { password })
//   from the official @supabase/supabase-js client.
// - Before and after the update the target user record is read back and
//   compared (UID, auth role/audience, metadata, email/phone, anonymity).
// - After the update a fresh sign-in with the new password checks the effective
//   runner role claim and the read-only runner permission probes.
// - All errors are mapped to stable status codes. Raw Supabase messages,
//   passwords, codes and tokens are never returned or logged.
//
// Password, token and code values live only in local variables and memory.
// JavaScript strings cannot be zeroed. Nothing is written to disk, cookies,
// browser storage or logs.

import crypto from "node:crypto";
import { createClient } from "@supabase/supabase-js";

export const PROJECT_REF = "lsedvcyicbsjtehtnqox";
export const SUPABASE_URL = `https://${PROJECT_REF}.supabase.co`;
export const TARGET_UID = "fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5";
export const RUNNER_ROLE = "pareto32_custody_runner";
export const EXPECTED_AUTH_ROLE = "authenticated";
export const DATA_SCHEMA = "pareto32_custody";
export const STORE_PROTOCOL = "pareto32-custody-v1";
export const AUTH_CODE_PREFIX = "p32r_";

export const TEST_SERVICE_KEY = "test-only-service-key-not-real-0000000000000000";
export const TEST_PUBLISHABLE_KEY =
  "sb_publishable_test_only_public_key_0000000000000000";

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const AUTH_CODE_RE = /^p32r_[A-Za-z0-9_-]{43}$/;
const ISO_TIMESTAMP_RE =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;
const MAX_TOKEN_LENGTH = 8192;
const MAX_RESPONSE_LENGTH = 200000;
const MAX_ACTIVE_AUTHORIZATIONS = 16;
const AUTHORIZATION_RETENTION_MS = 60 * 60 * 1000;
const PASSWORD_MIN_CHARS = 12;
const PASSWORD_MIN_BYTES = 12;
const PASSWORD_MAX_BYTES = 72;

export class ConfigError extends Error {
  constructor(code) {
    super(code);
    this.name = "ConfigError";
    this.code = code;
  }
}

function readIntegerEnv(env, name, fallback, min, max) {
  const raw = env[name];
  if (raw === undefined || raw === "") return fallback;
  if (!/^\d+$/.test(String(raw))) {
    throw new ConfigError(`CONFIG_INVALID_${name}`);
  }
  const value = Number(raw);
  if (!Number.isSafeInteger(value) || value < min || value > max) {
    throw new ConfigError(`CONFIG_INVALID_${name}`);
  }
  return value;
}

function validatePublishableKey(key) {
  if (typeof key !== "string") return false;
  if (key.length < 24 || key.length > 4096) return false;
  if (/[\s\u0000-\u001f\u007f]/.test(key)) return false;
  return key.startsWith("sb_publishable_");
}

function validateServiceKey(key) {
  if (typeof key !== "string") return false;
  if (key.length < 24 || key.length > 8192) return false;
  if (/[\s\u0000-\u001f\u007f]/.test(key)) return false;
  if (key.startsWith("sb_publishable_")) return false;
  if (key.startsWith("test-")) return false;
  if (key.startsWith("sb_secret_")) return key.length >= 32;
  const parts = key.split(".");
  if (parts.length !== 3) return false;
  try {
    const payload = JSON.parse(
      Buffer.from(parts[1], "base64url").toString("utf8"),
    );
    return (
      payload !== null &&
      typeof payload === "object" &&
      payload.role === "service_role"
    );
  } catch {
    return false;
  }
}

export function loadConfigFromEnv(env = process.env) {
  const testFlag = env.P32_RESET_TEST_MODE;
  if (testFlag !== undefined && testFlag !== "" && testFlag !== "0" && testFlag !== "1") {
    throw new ConfigError("CONFIG_INVALID_P32_RESET_TEST_MODE");
  }
  const testMode = testFlag === "1";

  let supabaseUrl;
  let serviceKey;
  let publishableKey;

  if (testMode) {
    let parsed = null;
    try {
      parsed = new URL(String(env.P32_MOCK_SUPABASE_URL ?? ""));
    } catch {
      parsed = null;
    }
    if (
      !parsed ||
      parsed.protocol !== "http:" ||
      !["127.0.0.1", "localhost"].includes(parsed.hostname) ||
      !parsed.port ||
      parsed.pathname !== "/" ||
      parsed.search ||
      parsed.hash ||
      parsed.username ||
      parsed.password
    ) {
      throw new ConfigError("CONFIG_INVALID_P32_MOCK_SUPABASE_URL");
    }
    supabaseUrl = `http://${parsed.hostname}:${parsed.port}`;

    serviceKey = env.SUPABASE_SERVICE_ROLE_KEY || TEST_SERVICE_KEY;
    if (
      typeof serviceKey !== "string" ||
      !/^test-[A-Za-z0-9_-]{16,}$/.test(serviceKey)
    ) {
      throw new ConfigError("CONFIG_TEST_SERVICE_KEY_INVALID");
    }
    publishableKey = env.SUPABASE_PUBLISHABLE_KEY || TEST_PUBLISHABLE_KEY;
    if (
      typeof publishableKey !== "string" ||
      !publishableKey.startsWith("sb_publishable_test_") ||
      publishableKey.length < 24
    ) {
      throw new ConfigError("CONFIG_TEST_PUBLISHABLE_KEY_INVALID");
    }
  } else {
    supabaseUrl = SUPABASE_URL;
    if (env.P32_MOCK_SUPABASE_URL) {
      throw new ConfigError("CONFIG_MOCK_URL_WITHOUT_TEST_MODE");
    }
    serviceKey = env.SUPABASE_SERVICE_ROLE_KEY;
    if (!validateServiceKey(serviceKey)) {
      throw new ConfigError("CONFIG_SERVICE_KEY_INVALID_OR_MISSING");
    }
    publishableKey = env.SUPABASE_PUBLISHABLE_KEY;
    if (!validatePublishableKey(publishableKey)) {
      throw new ConfigError("CONFIG_PUBLISHABLE_KEY_INVALID_OR_MISSING");
    }
  }

  const rawAdmins = String(env.P32_ADMIN_USER_IDS ?? "").trim();
  if (!rawAdmins) throw new ConfigError("CONFIG_ADMIN_ALLOWLIST_MISSING");
  const adminUserIds = [
    ...new Set(
      rawAdmins
        .split(",")
        .map((item) => item.trim().toLowerCase())
        .filter(Boolean),
    ),
  ];
  if (adminUserIds.length === 0 || adminUserIds.length > 16) {
    throw new ConfigError("CONFIG_ADMIN_ALLOWLIST_INVALID");
  }
  for (const id of adminUserIds) {
    if (!UUID_RE.test(id)) throw new ConfigError("CONFIG_ADMIN_ALLOWLIST_INVALID");
  }
  if (adminUserIds.includes(TARGET_UID)) {
    throw new ConfigError("CONFIG_ADMIN_ALLOWLIST_CONTAINS_TARGET");
  }

  const authorizationTtlSeconds = readIntegerEnv(
    env,
    "P32_AUTHORIZATION_TTL_SECONDS",
    600,
    testMode ? 1 : 60,
    1800,
  );
  const authorizeMaxFailures = readIntegerEnv(
    env,
    "P32_AUTHORIZE_MAX_FAILURES",
    5,
    1,
    1000,
  );
  const resetMaxFailures = readIntegerEnv(
    env,
    "P32_RESET_MAX_FAILURES",
    10,
    1,
    1000,
  );
  const failureWindowSeconds = readIntegerEnv(
    env,
    "P32_FAILURE_WINDOW_SECONDS",
    900,
    testMode ? 1 : 60,
    86400,
  );
  const upstreamTimeoutMs = readIntegerEnv(
    env,
    "P32_UPSTREAM_TIMEOUT_MS",
    15000,
    testMode ? 25 : 1000,
    60000,
  );
  const port = readIntegerEnv(env, "P32_RESET_PORT", 8787, 0, 65535);

  return Object.freeze({
    testMode,
    supabaseUrl,
    serviceKey,
    publishableKey,
    adminUserIds: Object.freeze(adminUserIds),
    authorizationTtlSeconds,
    authorizeMaxFailures,
    resetMaxFailures,
    failureWindowSeconds,
    upstreamTimeoutMs,
    port,
  });
}

function isPlainObject(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function hasExactKeys(object, keys) {
  const own = Object.keys(object);
  return (
    own.length === keys.length &&
    keys.every((key) => Object.prototype.hasOwnProperty.call(object, key))
  );
}

function cleanEmail(value) {
  if (typeof value !== "string") return "";
  const email = value.trim();
  if (email.length < 3 || email.length > 320) return "";
  if (/[\s\u0000-\u001f\u007f]/.test(email)) return "";
  if (!email.includes("@") || email.startsWith("@") || email.endsWith("@")) {
    return "";
  }
  return email;
}

export function validateNewPassword(value) {
  if (typeof value !== "string") return false;
  if (value.length < PASSWORD_MIN_CHARS) return false;
  const bytes = Buffer.byteLength(value, "utf8");
  if (bytes < PASSWORD_MIN_BYTES || bytes > PASSWORD_MAX_BYTES) return false;
  if (/[\u0000-\u001f\u007f]/.test(value)) return false;
  if (!/\p{L}/u.test(value) || !/\p{N}/u.test(value)) return false;
  return true;
}

function parseAuthorizePayload(body) {
  if (!isPlainObject(body) || !hasExactKeys(body, ["admin_email", "admin_password"])) {
    return null;
  }
  const email = cleanEmail(body.admin_email);
  const password = body.admin_password;
  if (!email) return null;
  if (typeof password !== "string" || password.length < 1 || password.length > 1024) {
    return null;
  }
  return { email, password };
}

function parseResetPayload(body) {
  if (
    !isPlainObject(body) ||
    !hasExactKeys(body, ["authorization_code", "new_password"])
  ) {
    return { ok: false, status: "INVALID_INPUT" };
  }
  if (
    typeof body.authorization_code !== "string" ||
    typeof body.new_password !== "string"
  ) {
    return { ok: false, status: "INVALID_INPUT" };
  }
  return {
    ok: true,
    code: body.authorization_code.trim(),
    newPassword: body.new_password,
  };
}

function sha256Hex(value) {
  return crypto.createHash("sha256").update(value, "utf8").digest("hex");
}

function canonicalize(value) {
  if (Array.isArray(value)) {
    return `[${value.map(canonicalize).join(",")}]`;
  }
  if (value !== null && typeof value === "object") {
    return `{${Object.keys(value)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonicalize(value[key])}`)
      .join(",")}}`;
  }
  const scalar = JSON.stringify(value);
  return scalar === undefined ? "null" : scalar;
}

function snapshotUser(user) {
  return {
    id: typeof user.id === "string" ? user.id : "",
    aud: typeof user.aud === "string" ? user.aud : "",
    role: typeof user.role === "string" ? user.role : "",
    email: typeof user.email === "string" ? user.email : "",
    phone: typeof user.phone === "string" ? user.phone : "",
    app_metadata: isPlainObject(user.app_metadata) ? user.app_metadata : {},
    user_metadata: isPlainObject(user.user_metadata) ? user.user_metadata : {},
    is_anonymous: user.is_anonymous === true,
  };
}

function compareSnapshot(baseline, user) {
  const current = snapshotUser(user);
  if (current.id !== baseline.id || current.id !== TARGET_UID) {
    return "RESET_DONE_UID_CHANGED";
  }
  if (current.role !== baseline.role || current.aud !== baseline.aud) {
    return "RESET_DONE_ROLE_CHANGED";
  }
  if (
    canonicalize(current.app_metadata) !== canonicalize(baseline.app_metadata) ||
    canonicalize(current.user_metadata) !== canonicalize(baseline.user_metadata)
  ) {
    return "RESET_DONE_METADATA_CHANGED";
  }
  if (current.email !== baseline.email || current.phone !== baseline.phone) {
    return "RESET_DONE_EMAIL_CHANGED";
  }
  if (current.is_anonymous !== baseline.is_anonymous) {
    return "RESET_DONE_IDENTITY_CHANGED";
  }
  return null;
}

function errorStatus(error) {
  return error && Number.isInteger(error.status) ? error.status : 0;
}

function decodeJwtPart(part) {
  if (typeof part !== "string" || !/^[A-Za-z0-9_-]+$/.test(part)) return null;
  try {
    const value = JSON.parse(Buffer.from(part, "base64url").toString("utf8"));
    return isPlainObject(value) ? value : null;
  } catch {
    return null;
  }
}

export function decodeJwt(token) {
  if (typeof token !== "string" || token.length > MAX_TOKEN_LENGTH) return null;
  const parts = token.split(".");
  if (parts.length !== 3 || parts.some((part) => !part)) return null;
  const header = decodeJwtPart(parts[0]);
  const payload = decodeJwtPart(parts[1]);
  return header && payload ? { header, payload } : null;
}

function isIsoTimestamp(value) {
  if (typeof value !== "string" || value.length > 64) return false;
  if (!ISO_TIMESTAMP_RE.test(value)) return false;
  return Number.isFinite(Date.parse(value));
}

function outcome(http, status, extra = null) {
  return {
    http,
    body: extra ? { status, ...extra } : { status },
  };
}

class FailureWindow {
  constructor({ maxFailures, windowMs, now }) {
    this.maxFailures = maxFailures;
    this.windowMs = windowMs;
    this.now = now;
    this.events = [];
  }

  prune() {
    const cutoff = this.now() - this.windowMs;
    while (this.events.length > 0 && this.events[0] <= cutoff) {
      this.events.shift();
    }
  }

  blocked() {
    this.prune();
    return this.events.length >= this.maxFailures;
  }

  recordFailure() {
    this.prune();
    this.events.push(this.now());
  }

  reset() {
    this.events = [];
  }
}

export function createResetService(config, deps = {}) {
  const now = typeof deps.now === "function" ? deps.now : Date.now;
  const baseFetch =
    typeof deps.fetchImpl === "function"
      ? (input, init) => deps.fetchImpl(input, init)
      : (input, init) => fetch(input, init);
  const allowedOrigin = new URL(config.supabaseUrl).origin;

  const authorizations = new Map();
  const authorizeLimiter = new FailureWindow({
    maxFailures: config.authorizeMaxFailures,
    windowMs: config.failureWindowSeconds * 1000,
    now,
  });
  const resetLimiter = new FailureWindow({
    maxFailures: config.resetMaxFailures,
    windowMs: config.failureWindowSeconds * 1000,
    now,
  });

  async function guardedFetch(input, init = {}) {
    const raw =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.toString()
          : input && typeof input.url === "string"
            ? input.url
            : "";
    let target;
    try {
      target = new URL(raw);
    } catch {
      throw new Error("UPSTREAM_URL_INVALID");
    }
    if (target.origin !== allowedOrigin) {
      throw new Error("UPSTREAM_ORIGIN_REJECTED");
    }
    if (!config.testMode && target.protocol !== "https:") {
      throw new Error("UPSTREAM_ORIGIN_REJECTED");
    }
    const timeoutSignal = AbortSignal.timeout(config.upstreamTimeoutMs);
    const signal =
      init && init.signal
        ? AbortSignal.any([init.signal, timeoutSignal])
        : timeoutSignal;
    return baseFetch(target.toString(), {
      ...init,
      redirect: "error",
      signal,
    });
  }

  function newClient(key) {
    return createClient(config.supabaseUrl, key, {
      auth: {
        persistSession: false,
        autoRefreshToken: false,
        detectSessionInUrl: false,
        flowType: "implicit",
      },
      global: { fetch: guardedFetch },
    });
  }

  function newAnonClient() {
    return newClient(config.publishableKey);
  }

  function newAdminClient() {
    return newClient(config.serviceKey);
  }

  async function readTextLimited(response) {
    let text;
    try {
      text = await response.text();
    } catch {
      return null;
    }
    if (typeof text !== "string" || text.length > MAX_RESPONSE_LENGTH) {
      return null;
    }
    return text;
  }

  async function jsonCall(path, { method, headers, body }) {
    const response = await guardedFetch(`${config.supabaseUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
    const text = await readTextLimited(response);
    let parsed = null;
    if (text !== null && text.length > 0) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = null;
      }
    }
    return { status: response.status, body: parsed };
  }

  function pruneAuthorizations() {
    const nowMs = now();
    for (const [hash, record] of authorizations) {
      const usedLongAgo =
        record.state === "used" &&
        Number.isFinite(record.usedAtMs) &&
        nowMs - record.usedAtMs > AUTHORIZATION_RETENTION_MS;
      const expiredLongAgo = nowMs - record.expiresAtMs > AUTHORIZATION_RETENTION_MS;
      if (usedLongAgo || expiredLongAgo) authorizations.delete(hash);
    }
  }

  function activeAuthorizationCount() {
    const nowMs = now();
    let count = 0;
    for (const record of authorizations.values()) {
      if (record.state === "active" && nowMs < record.expiresAtMs) count += 1;
    }
    return count;
  }

  async function readTargetBaseline(admin) {
    let result;
    try {
      result = await admin.auth.admin.getUserById(TARGET_UID);
    } catch {
      return { ok: false, http: 503, status: "TARGET_CHECK_FAILED" };
    }
    if (result.error) {
      const status = errorStatus(result.error);
      if (status === 404) {
        return { ok: false, http: 409, status: "TARGET_NOT_FOUND" };
      }
      return { ok: false, http: 503, status: "TARGET_CHECK_FAILED" };
    }
    const user = result.data && result.data.user;
    if (!isPlainObject(user)) {
      return { ok: false, http: 503, status: "TARGET_CHECK_FAILED" };
    }
    if (user.id !== TARGET_UID) {
      return { ok: false, http: 409, status: "TARGET_MISMATCH" };
    }
    if (user.role !== EXPECTED_AUTH_ROLE || user.aud !== EXPECTED_AUTH_ROLE) {
      return { ok: false, http: 409, status: "TARGET_ROLE_UNEXPECTED" };
    }
    if (user.is_anonymous === true) {
      return { ok: false, http: 409, status: "TARGET_MISMATCH" };
    }
    const email = typeof user.email === "string" ? user.email : "";
    if (email.length < 3 || email.length > 320 || !email.includes("@")) {
      return { ok: false, http: 409, status: "TARGET_MISMATCH" };
    }
    return { ok: true, snapshot: snapshotUser(user) };
  }

  async function checkRunnerPermissions(accessToken) {
    const tokenHeaders = {
      apikey: config.publishableKey,
      Authorization: `Bearer ${accessToken}`,
      Accept: "application/json",
    };
    const rpcHeaders = {
      ...tokenHeaders,
      "Content-Type": "application/json",
      "Accept-Profile": DATA_SCHEMA,
      "Content-Profile": DATA_SCHEMA,
    };

    function rpcFailure(result) {
      if (result.status === 401 || result.status === 403) {
        return "RESET_DONE_RPC_DENIED";
      }
      if (result.status === 404) return "RESET_DONE_RPC_MISSING";
      if (
        result.status === 406 ||
        (isPlainObject(result.body) && result.body.code === "PGRST106")
      ) {
        return "RESET_DONE_SCHEMA_NOT_EXPOSED";
      }
      if (result.status >= 500 && result.status <= 599) {
        return "RESET_DONE_STORE_UNAVAILABLE";
      }
      return "RESET_DONE_PERMISSION_CHECK_FAILED";
    }

    try {
      const timeResult = await jsonCall("/rest/v1/rpc/pareto32_server_time", {
        method: "POST",
        headers: rpcHeaders,
        body: {},
      });
      if (timeResult.status !== 200) return rpcFailure(timeResult);
      if (
        !isPlainObject(timeResult.body) ||
        timeResult.body.protocol !== STORE_PROTOCOL ||
        !isIsoTimestamp(timeResult.body.server_now)
      ) {
        return "RESET_DONE_RPC_RESPONSE_INVALID";
      }

      const reservationResult = await jsonCall(
        "/rest/v1/rpc/pareto32_get_reservation",
        {
          method: "POST",
          headers: rpcHeaders,
          body: { p_season: 2026, p_week: 16 },
        },
      );
      if (reservationResult.status !== 200) return rpcFailure(reservationResult);
      if (
        !(
          reservationResult.body === null ||
          isPlainObject(reservationResult.body)
        )
      ) {
        return "RESET_DONE_RPC_RESPONSE_INVALID";
      }

      const tableResult = await jsonCall(
        "/rest/v1/reservations?select=season,week&limit=1",
        {
          method: "GET",
          headers: {
            ...tokenHeaders,
            "Accept-Profile": DATA_SCHEMA,
          },
        },
      );
      const pgCode =
        isPlainObject(tableResult.body) && typeof tableResult.body.code === "string"
          ? tableResult.body.code
          : "";
      if (
        tableResult.status === 401 ||
        tableResult.status === 403 ||
        pgCode === "42501"
      ) {
        return null;
      }
      if (tableResult.status === 200 || tableResult.status === 206) {
        return "RESET_DONE_PERMISSION_NOT_RESTRICTED";
      }
      if (tableResult.status === 406 || pgCode === "PGRST106") {
        return "RESET_DONE_SCHEMA_NOT_EXPOSED";
      }
      if (tableResult.status >= 500 && tableResult.status <= 599) {
        return "RESET_DONE_STORE_UNAVAILABLE";
      }
      return "RESET_DONE_PERMISSION_CHECK_FAILED";
    } catch {
      return "RESET_DONE_VERIFY_UNAVAILABLE";
    }
  }

  async function verifyRunnerSession(email, password, admin) {
    const anon = newAnonClient();
    let accessToken = null;
    try {
      let signIn;
      try {
        signIn = await anon.auth.signInWithPassword({ email, password });
      } catch {
        return { ok: false, status: "RESET_DONE_VERIFY_UNAVAILABLE" };
      }
      password = "";
      if (
        signIn.error ||
        !signIn.data ||
        !signIn.data.session ||
        !signIn.data.user ||
        typeof signIn.data.session.access_token !== "string"
      ) {
        const status = errorStatus(signIn.error);
        return {
          ok: false,
          status:
            status === 0 || status >= 500
              ? "RESET_DONE_VERIFY_UNAVAILABLE"
              : "RESET_DONE_SIGNIN_FAILED",
        };
      }
      accessToken = signIn.data.session.access_token;
      if (signIn.data.user.id !== TARGET_UID) {
        return { ok: false, status: "RESET_DONE_UID_NOT_VERIFIED" };
      }
      const decoded = decodeJwt(accessToken);
      if (!decoded) {
        return { ok: false, status: "RESET_DONE_TOKEN_NOT_VERIFIED" };
      }
      const { header, payload } = decoded;
      if (payload.sub !== TARGET_UID || payload.is_anonymous !== false) {
        return { ok: false, status: "RESET_DONE_UID_NOT_VERIFIED" };
      }
      if (header.alg !== "ES256" || payload.role !== RUNNER_ROLE) {
        return { ok: false, status: "RESET_DONE_ROLE_NOT_VERIFIED" };
      }
      if (!Number.isFinite(payload.exp) || payload.exp <= now() / 1000) {
        return { ok: false, status: "RESET_DONE_TOKEN_NOT_VERIFIED" };
      }
      const permissionStatus = await checkRunnerPermissions(accessToken);
      if (permissionStatus) return { ok: false, status: permissionStatus };
      return { ok: true, status: "RUNNER_SESSION_VERIFIED" };
    } catch {
      return { ok: false, status: "RESET_DONE_VERIFY_UNAVAILABLE" };
    } finally {
      password = "";
      if (accessToken) {
        try {
          await admin.auth.admin.signOut(accessToken, "local");
        } catch {
          // Best-effort session cleanup. Tokens are never logged.
        }
      }
      accessToken = null;
    }
  }

  function mapAdminSignInFailure(error) {
    const status = errorStatus(error);
    if (status === 429) return outcome(429, "ADMIN_RATE_LIMITED");
    if (status === 0 || status >= 500) {
      return outcome(503, "ADMIN_AUTH_UNAVAILABLE");
    }
    return outcome(401, "ADMIN_AUTH_FAILED");
  }

  async function authorize(body) {
    if (authorizeLimiter.blocked()) {
      return outcome(429, "AUTHORIZE_RATE_LIMITED");
    }
    const input = parseAuthorizePayload(body);
    if (!input) return outcome(400, "INVALID_INPUT");

    const anon = newAnonClient();
    let adminAccessToken = null;
    try {
      let signIn;
      try {
        signIn = await anon.auth.signInWithPassword({
          email: input.email,
          password: input.password,
        });
      } catch {
        return outcome(503, "ADMIN_AUTH_UNAVAILABLE");
      }
      input.password = "";
      if (
        signIn.error ||
        !signIn.data ||
        !signIn.data.session ||
        !signIn.data.user ||
        typeof signIn.data.session.access_token !== "string"
      ) {
        const mapped = mapAdminSignInFailure(signIn.error);
        if (
          mapped.body.status === "ADMIN_AUTH_FAILED" ||
          mapped.body.status === "ADMIN_RATE_LIMITED"
        ) {
          authorizeLimiter.recordFailure();
        }
        return mapped;
      }
      adminAccessToken = signIn.data.session.access_token;
      const signInUserId =
        typeof signIn.data.user.id === "string" ? signIn.data.user.id : "";

      // Independent verification: Supabase Auth must validate the token and
      // return the same user identity before the allowlist check.
      let verified;
      try {
        verified = await anon.auth.getUser(adminAccessToken);
      } catch {
        return outcome(503, "ADMIN_AUTH_UNAVAILABLE");
      }
      if (verified.error || !verified.data || !verified.data.user) {
        const status = errorStatus(verified.error);
        if (status === 0 || status >= 500) {
          return outcome(503, "ADMIN_AUTH_UNAVAILABLE");
        }
        authorizeLimiter.recordFailure();
        return outcome(401, "ADMIN_AUTH_FAILED");
      }
      const verifiedUser = verified.data.user;
      if (
        typeof verifiedUser.id !== "string" ||
        verifiedUser.id !== signInUserId
      ) {
        authorizeLimiter.recordFailure();
        return outcome(401, "ADMIN_AUTH_FAILED");
      }
      if (
        !config.adminUserIds.includes(verifiedUser.id) ||
        verifiedUser.role !== EXPECTED_AUTH_ROLE ||
        verifiedUser.aud !== EXPECTED_AUTH_ROLE ||
        verifiedUser.is_anonymous === true
      ) {
        authorizeLimiter.recordFailure();
        return outcome(403, "ADMIN_NOT_AUTHORIZED");
      }

      const admin = newAdminClient();
      const target = await readTargetBaseline(admin);
      if (!target.ok) return outcome(target.http, target.status);

      pruneAuthorizations();
      if (activeAuthorizationCount() >= MAX_ACTIVE_AUTHORIZATIONS) {
        return outcome(429, "AUTHORIZATION_BUSY");
      }

      const code =
        AUTH_CODE_PREFIX + crypto.randomBytes(32).toString("base64url");
      const nowMs = now();
      const expiresAtMs = nowMs + config.authorizationTtlSeconds * 1000;
      authorizations.set(sha256Hex(code), {
        state: "active",
        adminUserId: verifiedUser.id,
        targetUid: TARGET_UID,
        createdAtMs: nowMs,
        expiresAtMs,
      });
      authorizeLimiter.reset();
      return outcome(201, "AUTHORIZATION_CREATED", {
        authorization_code: code,
        expires_at: new Date(expiresAtMs).toISOString(),
        expires_in_seconds: config.authorizationTtlSeconds,
        target_uid: TARGET_UID,
      });
    } catch {
      return outcome(503, "ADMIN_AUTH_UNAVAILABLE");
    } finally {
      input.password = "";
      if (adminAccessToken) {
        try {
          const admin = newAdminClient();
          await admin.auth.admin.signOut(adminAccessToken, "local");
        } catch {
          // Best-effort session cleanup. Tokens are never logged.
        }
      }
      adminAccessToken = null;
    }
  }

  async function reset(body) {
    if (resetLimiter.blocked()) {
      return outcome(429, "RESET_RATE_LIMITED");
    }
    const parsed = parseResetPayload(body);
    if (!parsed.ok) return outcome(400, parsed.status);

    const code = parsed.code;
    if (!AUTH_CODE_RE.test(code)) {
      resetLimiter.recordFailure();
      return outcome(400, "AUTHORIZATION_INVALID");
    }
    pruneAuthorizations();
    const record = authorizations.get(sha256Hex(code));
    if (!record) {
      resetLimiter.recordFailure();
      return outcome(400, "AUTHORIZATION_INVALID");
    }
    if (record.state === "used") {
      return outcome(409, "AUTHORIZATION_USED");
    }
    const nowMs = now();
    if (nowMs >= record.expiresAtMs) {
      return outcome(410, "AUTHORIZATION_EXPIRED");
    }

    let newPassword = parsed.newPassword;
    parsed.newPassword = "";
    if (!validateNewPassword(newPassword)) {
      newPassword = "";
      return outcome(400, "NEW_PASSWORD_WEAK");
    }

    // Atomic single-use claim before any await. A replay, including a
    // concurrent request, sees AUTHORIZATION_USED. If a later step fails, the
    // code stays used and the administrator must issue a new authorization.
    record.state = "used";
    record.usedAtMs = nowMs;
    resetLimiter.reset();

    const admin = newAdminClient();
    try {
      const baseline = await readTargetBaseline(admin);
      if (!baseline.ok) return outcome(baseline.http, baseline.status);

      let updated;
      try {
        updated = await admin.auth.admin.updateUserById(TARGET_UID, {
          password: newPassword,
        });
      } catch {
        return outcome(502, "RESET_FAILED");
      }
      if (updated.error) return outcome(502, "RESET_FAILED");
      if (
        updated.data &&
        isPlainObject(updated.data.user) &&
        updated.data.user.id !== TARGET_UID
      ) {
        return outcome(502, "RESET_DONE_UID_CHANGED");
      }

      let readback;
      try {
        readback = await admin.auth.admin.getUserById(TARGET_UID);
      } catch {
        return outcome(502, "RESET_DONE_READBACK_FAILED");
      }
      if (
        readback.error ||
        !readback.data ||
        !isPlainObject(readback.data.user)
      ) {
        return outcome(502, "RESET_DONE_READBACK_FAILED");
      }
      const mismatch = compareSnapshot(baseline.snapshot, readback.data.user);
      if (mismatch) return outcome(502, mismatch);

      const verify = await verifyRunnerSession(
        baseline.snapshot.email,
        newPassword,
        admin,
      );
      if (!verify.ok) return outcome(502, verify.status);
      return outcome(200, "RESET_CONFIRMED");
    } finally {
      newPassword = "";
    }
  }

  return Object.freeze({
    authorize,
    reset,
    // Read-only view for local diagnostics/tests. Never includes codes or tokens.
    stats() {
      pruneAuthorizations();
      return {
        active_authorizations: activeAuthorizationCount(),
        tracked_authorizations: authorizations.size,
      };
    },
  });
}
