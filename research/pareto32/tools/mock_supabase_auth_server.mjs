#!/usr/bin/env node
// Loopback mock Supabase Auth + PostgREST server for the Pareto 3.2 runner
// password reset tests. Test-only. No real project, key or account is used.
//
// This server listens on 127.0.0.1 only. It returns mock users and mock tokens
// for the pinned target UID so tests prove path, payload and guard behavior.
// It records only request metadata (method, path, header key class, body field
// names). It never logs request values or writes files.

import crypto from "node:crypto";
import http from "node:http";

export const TARGET_UID = "fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5";
export const ADMIN_UID = "11111111-1111-4111-8111-111111111111";
export const INTRUDER_UID = "22222222-2222-4222-8222-222222222222";
export const OTHER_UID = "33333333-3333-4333-8333-333333333333";
export const TEST_PUBLISHABLE_KEY =
  "sb_publishable_test_only_public_key_0000000000000000";
export const TEST_SERVICE_KEY =
  "test-only-service-key-not-real-0000000000000000";

export const MOCK_ADMIN_EMAIL = "pareto-admin-mock@example.invalid";
export const MOCK_ADMIN_PASSWORD = "mock-admin-password-not-real-91f2";
export const MOCK_INTRUDER_EMAIL = "pareto-intruder-mock@example.invalid";
export const MOCK_INTRUDER_PASSWORD = "mock-intruder-password-not-real-71c8";
export const MOCK_RUNNER_EMAIL = "pareto-runner-mock@example.invalid";
export const MOCK_RUNNER_OLD_PASSWORD =
  "mock-runner-old-password-not-real-6e4a";
export const MOCK_LEAK_CANARY =
  "MOCK_SUPABASE_MESSAGE_CANARY_SHOULD_NEVER_LEAK";

function b64url(value) {
  return Buffer.from(value, "utf8").toString("base64url");
}

function makeJwt(header, payload) {
  return `${b64url(JSON.stringify(header))}.${b64url(JSON.stringify(payload))}.${b64url("mock-signature-not-real")}`;
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function readJson(req) {
  return new Promise((resolve) => {
    const chunks = [];
    let size = 0;
    let done = false;
    req.on("data", (chunk) => {
      if (done) return;
      size += chunk.length;
      if (size > 65536) {
        done = true;
        resolve(null);
        req.resume();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      if (done) return;
      done = true;
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString("utf8")));
      } catch {
        resolve(null);
      }
    });
    req.on("error", () => {
      if (done) return;
      done = true;
      resolve(null);
    });
  });
}

function sleep(ms) {
  return ms > 0 ? new Promise((resolve) => setTimeout(resolve, ms)) : Promise.resolve();
}

export async function createMockSupabase(options = {}) {
  const publishableKey = options.publishableKey || TEST_PUBLISHABLE_KEY;
  const serviceKey = options.serviceKey || TEST_SERVICE_KEY;
  const now = options.now || Date.now;

  const behavior = {
    adminSignInStatus: 200,
    adminSignInDelayMs: 0,
    userEndpointStatus: 200,
    userEndpointUserId: null,
    targetGetStatus: 200,
    updateStatus: 200,
    updateDelayMs: 0,
    updateTamper: null,
    hookActive: true,
    runnerTokenAlg: "ES256",
    runnerTokenRole: null,
    runnerTokenSub: null,
    runnerTokenExpired: false,
    runnerTokenAnonymous: false,
    runnerSignInStatus: 200,
    runnerSignInDelayMs: 0,
    serverTimeStatus: 200,
    serverTimeBody: undefined,
    serverTimeDelayMs: 0,
    reservationStatus: 200,
    reservationBody: null,
    reservationDelayMs: 0,
    tableStatus: 401,
    tableBody: { code: "42501", message: "permission denied for table reservations" },
    tableDelayMs: 0,
    logoutStatus: 204,
    targetIdOverride: null,
    targetRoleOverride: null,
    targetAudOverride: null,
    targetEmailOverride: null,
    targetAnonymousOverride: null,
    ...(options.behavior || {}),
  };

  const createdAt = "2026-12-01T00:00:00.000000+00:00";
  const target = {
    id: TARGET_UID,
    aud: "authenticated",
    role: "authenticated",
    email: MOCK_RUNNER_EMAIL,
    phone: "",
    email_confirmed_at: "2026-12-01T00:05:00.000000+00:00",
    confirmed_at: "2026-12-01T00:05:00.000000+00:00",
    last_sign_in_at: "2026-12-20T12:00:00.000000+00:00",
    app_metadata: {
      provider: "email",
      providers: ["email"],
      runner_scope: "pareto32_custody",
      runner_permissions: ["pareto32_server_time", "pareto32_get_reservation"],
    },
    user_metadata: { fixture: "mock-runner", label: "test-only" },
    created_at: createdAt,
    updated_at: createdAt,
    is_anonymous: false,
  };
  const admin = {
    id: ADMIN_UID,
    aud: "authenticated",
    role: "authenticated",
    email: MOCK_ADMIN_EMAIL,
    phone: "",
    email_confirmed_at: createdAt,
    confirmed_at: createdAt,
    last_sign_in_at: null,
    app_metadata: { provider: "email", providers: ["email"] },
    user_metadata: { fixture: "mock-admin" },
    created_at: createdAt,
    updated_at: createdAt,
    is_anonymous: false,
  };
  const intruder = {
    id: INTRUDER_UID,
    aud: "authenticated",
    role: "authenticated",
    email: MOCK_INTRUDER_EMAIL,
    phone: "",
    email_confirmed_at: createdAt,
    confirmed_at: createdAt,
    last_sign_in_at: null,
    app_metadata: { provider: "email", providers: ["email"] },
    user_metadata: { fixture: "mock-intruder" },
    created_at: createdAt,
    updated_at: createdAt,
    is_anonymous: false,
  };

  const runnerPassword = { value: MOCK_RUNNER_OLD_PASSWORD };
  const sessions = new Map();
  const calls = [];
  const violations = [];
  const updateCalls = [];
  const issuedTokens = [];
  let sequence = 0;

  function targetView() {
    const copy = clone(target);
    if (behavior.targetIdOverride) copy.id = behavior.targetIdOverride;
    if (behavior.targetRoleOverride) copy.role = behavior.targetRoleOverride;
    if (behavior.targetAudOverride) copy.aud = behavior.targetAudOverride;
    if (behavior.targetEmailOverride !== null) copy.email = behavior.targetEmailOverride;
    if (behavior.targetAnonymousOverride !== null) {
      copy.is_anonymous = behavior.targetAnonymousOverride;
    }
    return copy;
  }

  function kindOfApiKey(value) {
    if (!value) return "none";
    if (value === publishableKey) return "publishable";
    if (value === serviceKey) return "service";
    return "other";
  }

  function kindOfAuth(value) {
    if (!value) return "none";
    if (value === `Bearer ${publishableKey}`) return "publishable";
    if (value === `Bearer ${serviceKey}`) return "service";
    const token = value.startsWith("Bearer ") ? value.slice(7) : "";
    if (token && sessions.has(token)) return "session";
    return "other";
  }

  function recordCall(req, url, status, bodyKeys) {
    sequence += 1;
    calls.push({
      seq: sequence,
      method: req.method,
      path: url.pathname,
      search: url.search,
      apikeyKind: kindOfApiKey(req.headers.apikey),
      authKind: kindOfAuth(req.headers.authorization),
      bodyKeys: bodyKeys || null,
      status,
    });
  }

  function send(res, status, body, extraHeaders = {}) {
    if (status === 204 || body === undefined) {
      res.writeHead(status, { "content-type": "application/json", ...extraHeaders });
      res.end();
      return;
    }
    const text = JSON.stringify(body);
    res.writeHead(status, {
      "content-type": "application/json",
      "content-length": String(Buffer.byteLength(text)),
      ...extraHeaders,
    });
    res.end(text);
  }

  function sessionFor(user, role, overrides = {}) {
    const iat = Math.floor(now() / 1000);
    const exp = behavior.runnerTokenExpired && user.id === TARGET_UID ? iat - 30 : iat + 3600;
    const sessionId = overrides.sessionId || crypto.randomUUID();
    const alg = behavior.runnerTokenAlg && user.id === TARGET_UID ? behavior.runnerTokenAlg : "ES256";
    const payload = {
      iss: "mock-supabase-auth",
      aud: "authenticated",
      exp,
      iat,
      sub:
        behavior.runnerTokenSub && user.id === TARGET_UID
          ? behavior.runnerTokenSub
          : user.id,
      role: overrides.role || role,
      aal: "aal1",
      session_id: sessionId,
      email: user.email,
      phone: "",
      is_anonymous:
        behavior.runnerTokenAnonymous && user.id === TARGET_UID ? true : false,
      app_metadata: user.app_metadata,
      user_metadata: user.user_metadata,
      amr: [{ method: "password", timestamp: iat }],
    };
    const accessToken = makeJwt({ alg, kid: "mock-kid", typ: "JWT" }, payload);
    const refreshToken = `mock-refresh-${crypto.randomBytes(24).toString("base64url")}`;
    sessions.set(accessToken, {
      uid: user.id,
      role: payload.role,
      email: user.email,
      exp,
      revoked: false,
      sessionId,
    });
    issuedTokens.push(accessToken, refreshToken);
    return {
      access_token: accessToken,
      token_type: "bearer",
      expires_in: 3600,
      refresh_token: refreshToken,
      user: clone(user),
    };
  }

  function authenticateSession(req) {
    const auth = req.headers.authorization;
    if (typeof auth !== "string" || !auth.startsWith("Bearer ")) return null;
    const token = auth.slice(7);
    const session = sessions.get(token);
    if (!session) return null;
    if (session.revoked) return null;
    if (session.exp <= Math.floor(now() / 1000)) return null;
    return { token, session };
  }

  function sessionUser(session) {
    if (session.uid === TARGET_UID) return target;
    if (session.uid === ADMIN_UID) return admin;
    if (session.uid === INTRUDER_UID) return intruder;
    return null;
  }

  function applyTamper() {
    const tamper = behavior.updateTamper;
    if (!tamper) return;
    if (tamper === "role") target.role = "changed_role";
    else if (tamper === "aud") target.aud = "changed_audience";
    else if (tamper === "app_metadata") {
      target.app_metadata = { ...target.app_metadata, runner_scope: "changed" };
    } else if (tamper === "user_metadata") {
      target.user_metadata = { ...target.user_metadata, fixture: "changed" };
    } else if (tamper === "email") target.email = `changed-${target.email}`;
    else if (tamper === "phone") target.phone = "+15550000000";
    else if (tamper === "id") target.id = OTHER_UID;
    else if (tamper === "is_anonymous") target.is_anonymous = true;
  }

  async function handle(req, res) {
    const url = new URL(req.url || "/", "http://127.0.0.1");
    const method = (req.method || "GET").toUpperCase();
    const path = url.pathname;
    const apiKeyKind = kindOfApiKey(req.headers.apikey);
    const authKind = kindOfAuth(req.headers.authorization);
    let body = null;
    if (method === "POST" || method === "PUT" || method === "PATCH") {
      body = await readJson(req);
    }
    const bodyKeys = body && typeof body === "object" && !Array.isArray(body) ? Object.keys(body) : null;

    const respond = (status, responseBody, extraHeaders) => {
      recordCall(req, url, status, bodyKeys);
      send(res, status, responseBody, extraHeaders);
    };

    if (method === "POST" && path === "/auth/v1/token" && url.search === "?grant_type=password") {
      if (apiKeyKind !== "publishable") {
        violations.push("token_wrong_apikey");
        respond(401, { code: 401, error_code: "invalid_api_key", msg: MOCK_LEAK_CANARY });
        return;
      }
      if (!body || typeof body.email !== "string" || typeof body.password !== "string") {
        respond(400, { code: 400, error_code: "validation_failed", msg: MOCK_LEAK_CANARY });
        return;
      }
      if (body.email === MOCK_ADMIN_EMAIL && body.password === MOCK_ADMIN_PASSWORD) {
        await sleep(behavior.adminSignInDelayMs);
        if (behavior.adminSignInStatus !== 200) {
          respond(behavior.adminSignInStatus, {
            code: behavior.adminSignInStatus,
            error_code: "invalid_credentials",
            msg: `${MOCK_LEAK_CANARY}_ADMIN_AUTH`,
          });
          return;
        }
        respond(200, sessionFor(admin, "authenticated"));
        return;
      }
      if (body.email === MOCK_INTRUDER_EMAIL && body.password === MOCK_INTRUDER_PASSWORD) {
        respond(200, sessionFor(intruder, "authenticated"));
        return;
      }
      if (body.email === target.email && body.password === runnerPassword.value) {
        await sleep(behavior.runnerSignInDelayMs);
        if (behavior.runnerSignInStatus !== 200) {
          respond(behavior.runnerSignInStatus, {
            code: behavior.runnerSignInStatus,
            error_code: "invalid_credentials",
            msg: `${MOCK_LEAK_CANARY}_RUNNER_AUTH`,
          });
          return;
        }
        const role =
          behavior.runnerTokenRole ||
          (behavior.hookActive ? "pareto32_custody_runner" : "authenticated");
        respond(200, sessionFor(target, role));
        return;
      }
      respond(400, { code: 400, error_code: "invalid_credentials", msg: MOCK_LEAK_CANARY });
      return;
    }

    if (method === "GET" && path === "/auth/v1/user") {
      if (apiKeyKind !== "publishable") {
        violations.push("user_wrong_apikey");
        respond(401, { code: 401, error_code: "invalid_api_key", msg: MOCK_LEAK_CANARY });
        return;
      }
      const auth = authenticateSession(req);
      if (!auth) {
        respond(401, { code: 401, error_code: "bad_jwt", msg: MOCK_LEAK_CANARY });
        return;
      }
      const user = sessionUser(auth.session);
      if (!user) {
        respond(401, { code: 401, error_code: "bad_jwt", msg: MOCK_LEAK_CANARY });
        return;
      }
      if (behavior.userEndpointStatus !== 200) {
        respond(behavior.userEndpointStatus, {
          code: behavior.userEndpointStatus,
          error_code: "bad_jwt",
          msg: MOCK_LEAK_CANARY,
        });
        return;
      }
      const copy = clone(user);
      if (behavior.userEndpointUserId) copy.id = behavior.userEndpointUserId;
      respond(200, copy);
      return;
    }

    const adminUserMatch = path.match(/^\/auth\/v1\/admin\/users\/([0-9a-f-]{36})$/);
    if (adminUserMatch && (method === "GET" || method === "PUT")) {
      if (apiKeyKind !== "service" || authKind !== "service") {
        violations.push("admin_wrong_key");
        respond(401, { code: 401, error_code: "invalid_api_key", msg: MOCK_LEAK_CANARY });
        return;
      }
      if (adminUserMatch[1] !== TARGET_UID) {
        violations.push("admin_wrong_uid");
        respond(404, { code: 404, error_code: "user_not_found", msg: MOCK_LEAK_CANARY });
        return;
      }
      if (method === "GET") {
        if (behavior.targetGetStatus !== 200) {
          respond(behavior.targetGetStatus, {
            code: behavior.targetGetStatus,
            error_code: "user_not_found",
            msg: MOCK_LEAK_CANARY,
          });
          return;
        }
        respond(200, targetView());
        return;
      }

      await sleep(behavior.updateDelayMs);
      if (behavior.updateStatus !== 200) {
        respond(behavior.updateStatus, {
          code: behavior.updateStatus,
          error_code: "unexpected_failure",
          msg: MOCK_LEAK_CANARY,
        });
        return;
      }
      if (!body || typeof body !== "object" || typeof body.password !== "string") {
        violations.push("admin_update_missing_password");
        respond(400, { code: 400, error_code: "validation_failed", msg: MOCK_LEAK_CANARY });
        return;
      }
      updateCalls.push({
        fields: Object.keys(body),
        unexpectedFields: Object.keys(body).filter((key) => key !== "password"),
        passwordPresent: true,
      });
      runnerPassword.value = body.password;
      target.updated_at = new Date(now() + 1).toISOString();
      applyTamper();
      respond(200, targetView());
      return;
    }

    if (method === "POST" && path === "/auth/v1/logout") {
      if (apiKeyKind !== "service" && apiKeyKind !== "publishable") {
        violations.push("logout_wrong_apikey");
        respond(401, { code: 401, error_code: "invalid_api_key", msg: MOCK_LEAK_CANARY });
        return;
      }
      if (behavior.logoutStatus !== 204) {
        respond(behavior.logoutStatus, {
          code: behavior.logoutStatus,
          error_code: "logout_failed",
          msg: MOCK_LEAK_CANARY,
        });
        return;
      }
      const auth = authenticateSession(req);
      if (auth) {
        if (url.searchParams.get("scope") !== "others") {
          auth.session.revoked = true;
        }
      }
      respond(204, undefined);
      return;
    }

    if (method === "POST" && path === "/rest/v1/rpc/pareto32_server_time") {
      const auth = authenticateSession(req);
      if (
        apiKeyKind !== "publishable" ||
        !auth ||
        auth.session.role !== "pareto32_custody_runner"
      ) {
        violations.push("rpc_time_denied");
        respond(401, { code: "42501", message: MOCK_LEAK_CANARY });
        return;
      }
      await sleep(behavior.serverTimeDelayMs);
      if (behavior.serverTimeStatus !== 200) {
        respond(behavior.serverTimeStatus, {
          code: "42501",
          message: MOCK_LEAK_CANARY,
        });
        return;
      }
      respond(
        200,
        behavior.serverTimeBody !== undefined
          ? behavior.serverTimeBody
          : {
              protocol: "pareto32-custody-v1",
              server_now: "2026-12-21T18:00:00.123456+00:00",
            },
      );
      return;
    }

    if (method === "POST" && path === "/rest/v1/rpc/pareto32_get_reservation") {
      const auth = authenticateSession(req);
      if (
        apiKeyKind !== "publishable" ||
        !auth ||
        auth.session.role !== "pareto32_custody_runner"
      ) {
        violations.push("rpc_reservation_denied");
        respond(401, { code: "42501", message: MOCK_LEAK_CANARY });
        return;
      }
      await sleep(behavior.reservationDelayMs);
      if (behavior.reservationStatus !== 200) {
        respond(behavior.reservationStatus, {
          code:
            behavior.reservationStatus === 406 ? "PGRST106" : "42501",
          message: MOCK_LEAK_CANARY,
        });
        return;
      }
      respond(200, behavior.reservationBody);
      return;
    }

    if (method === "GET" && path === "/rest/v1/reservations") {
      const auth = authenticateSession(req);
      if (
        apiKeyKind !== "publishable" ||
        !auth ||
        auth.session.role !== "pareto32_custody_runner"
      ) {
        violations.push("table_denied");
        respond(401, { code: "42501", message: MOCK_LEAK_CANARY });
        return;
      }
      await sleep(behavior.tableDelayMs);
      respond(behavior.tableStatus, behavior.tableBody);
      return;
    }

    violations.push(`unexpected_route:${method}:${path}`);
    respond(404, { code: 404, error_code: "not_found", msg: MOCK_LEAK_CANARY });
  }

  const server = http.createServer((req, res) => {
    handle(req, res).catch(() => {
      if (!res.headersSent) {
        res.writeHead(500, { "content-type": "application/json" });
        res.end(JSON.stringify({ code: 500, error_code: "mock_error" }));
      } else if (!res.writableEnded) {
        res.end();
      }
    });
  });

  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  const address = server.address();
  const port = address && typeof address === "object" ? address.port : 0;

  return {
    url: `http://127.0.0.1:${port}`,
    port,
    publishableKey,
    serviceKey,
    behavior,
    calls,
    violations,
    updateCalls,
    issuedTokens() {
      return [...issuedTokens];
    },
    runnerPassword() {
      return runnerPassword.value;
    },
    activeSessionCount(uid) {
      let count = 0;
      for (const session of sessions.values()) {
        if (!session.revoked && session.exp > Math.floor(now() / 1000) && session.uid === uid) {
          count += 1;
        }
      }
      return count;
    },
    async close() {
      await new Promise((resolve) => {
        server.close(() => resolve());
        if (typeof server.closeAllConnections === "function") {
          server.closeAllConnections();
        }
      });
    },
  };
}
