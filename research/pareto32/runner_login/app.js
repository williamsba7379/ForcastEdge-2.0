(() => {
  "use strict";

  const SUPABASE_ORIGIN = "https://lsedvcyicbsjtehtnqox.supabase.co";
  const AUTH_ENDPOINT = `${SUPABASE_ORIGIN}/auth/v1/token?grant_type=password`;
  const RPC_ENDPOINT_BASE = `${SUPABASE_ORIGIN}/rest/v1/rpc/`;
  const TABLE_ENDPOINT = `${SUPABASE_ORIGIN}/rest/v1/reservations?select=season,week&limit=1`;
  const DATA_SCHEMA = "pareto32_custody";
  const RUNNER_ROLE = "pareto32_custody_runner";
  const STORE_PROTOCOL = "pareto32-custody-v1";
  const REQUEST_TIMEOUT_MS = 20000;
  const MAX_TOKEN_LENGTH = 8192;
  const MAX_RESPONSE_LENGTH = 200000;

  const AUTH_ERROR_MAP = Object.freeze({
    invalid_credentials: "AUTH_INVALID_CREDENTIALS",
    email_not_confirmed: "AUTH_EMAIL_NOT_CONFIRMED",
    user_banned: "AUTH_USER_BANNED",
    over_request_rate_limit: "AUTH_RATE_LIMITED",
    over_email_send_rate_limit: "AUTH_RATE_LIMITED",
    validation_failed: "AUTH_INVALID_INPUT",
    email_address_invalid: "AUTH_INVALID_INPUT",
    weak_password: "AUTH_WEAK_PASSWORD",
    reauthentication_needed: "AUTH_REAUTH_REQUIRED",
    insufficient_aal: "AUTH_AAL_REQUIRED",
    mfa_verification_failed: "AUTH_MFA_FAILED",
    no_authorization: "AUTH_NO_AUTHORIZATION",
    signup_disabled: "AUTH_SIGNUP_DISABLED",
  });

  const statusEl = document.getElementById("status");
  const keyEl = document.getElementById("publishable-key");
  const emailEl = document.getElementById("email");
  const passwordEl = document.getElementById("password");
  const buttonEl = document.getElementById("sign-in");
  let busy = false;

  function setStatus(code) {
    statusEl.textContent = code;
  }

  function setBusy(value) {
    busy = value;
    buttonEl.disabled = value;
    buttonEl.setAttribute("aria-busy", value ? "true" : "false");
    keyEl.disabled = value;
    emailEl.disabled = value;
    passwordEl.disabled = value;
  }

  function validPublishableKey(value) {
    if (typeof value !== "string") return "";
    const key = value.trim();
    if (key.length < 20 || key.length > 4096) return "";
    if (!key.startsWith("sb_publishable_")) return "";
    if (/[\s\u0000-\u001f\u007f]/.test(key)) return "";
    return key;
  }

  function cleanEmail(value) {
    if (typeof value !== "string") return "";
    const email = value.trim();
    if (email.length < 3 || email.length > 320) return "";
    if (/[\s\u0000-\u001f\u007f]/.test(email)) return "";
    if (!email.includes("@") || email.startsWith("@") || email.endsWith("@")) return "";
    return email;
  }

  function decodeJwtPart(part) {
    if (typeof part !== "string" || !/^[A-Za-z0-9_-]+$/.test(part)) return null;
    try {
      const padded = part + "=".repeat((4 - (part.length % 4)) % 4);
      const binary = atob(padded);
      const bytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
      const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      const value = JSON.parse(text);
      if (!value || typeof value !== "object" || Array.isArray(value)) return null;
      return value;
    } catch {
      return null;
    }
  }

  function decodeJwt(token) {
    if (typeof token !== "string" || token.length > MAX_TOKEN_LENGTH) return null;
    const parts = token.split(".");
    if (parts.length !== 3 || parts.some((part) => !part)) return null;
    const header = decodeJwtPart(parts[0]);
    const payload = decodeJwtPart(parts[1]);
    if (!header || !payload) return null;
    return { header, payload };
  }

  function isIsoTimestamp(value) {
    if (typeof value !== "string" || value.length > 64) return false;
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return false;
    return Number.isFinite(Date.parse(value));
  }

  async function fetchWithTimeout(url, options, timeoutMs = REQUEST_TIMEOUT_MS) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await fetch(url, {
        ...options,
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        referrerPolicy: "no-referrer",
        mode: "cors",
        signal: controller.signal,
      });
    } finally {
      clearTimeout(timer);
    }
  }

  async function readJson(response) {
    const text = await response.text();
    if (typeof text !== "string" || text.length === 0 || text.length > MAX_RESPONSE_LENGTH) return null;
    try {
      return JSON.parse(text);
    } catch {
      return null;
    }
  }

  async function requestAuth(apikey, email, password) {
    const response = await fetchWithTimeout(AUTH_ENDPOINT, {
      method: "POST",
      headers: {
        apikey,
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ email, password }),
    });
    const body = await readJson(response);
    return { status: response.status, body };
  }

  function authFailureCode(status, body) {
    if (body && typeof body === "object" && typeof body.error_code === "string") {
      const mapped = AUTH_ERROR_MAP[body.error_code];
      if (mapped) return mapped;
    }
    if (status === 400) return "AUTH_REJECTED";
    if (status === 401) return "AUTH_INVALID_CREDENTIALS";
    if (status === 403) return "AUTH_FORBIDDEN";
    if (status === 422) return "AUTH_INVALID_INPUT";
    if (status === 429) return "AUTH_RATE_LIMITED";
    if (status >= 500 && status <= 599) return "AUTH_UNAVAILABLE";
    return "AUTH_FAILED";
  }

  async function callRpc(apikey, accessToken, name, payload) {
    const response = await fetchWithTimeout(RPC_ENDPOINT_BASE + name, {
      method: "POST",
      headers: {
        apikey,
        Authorization: `Bearer ${accessToken}`,
        Accept: "application/json",
        "Content-Type": "application/json",
        "Accept-Profile": DATA_SCHEMA,
        "Content-Profile": DATA_SCHEMA,
      },
      body: JSON.stringify(payload),
    });
    const body = await readJson(response);
    return { status: response.status, body };
  }

  function rpcFailureCode(result) {
    const status = result.status;
    const body = result.body;
    const pgCode = body && typeof body === "object" && typeof body.code === "string" ? body.code : "";
    if (status === 401 || status === 403) return "RPC_DENIED";
    if (status === 404) return "RPC_MISSING";
    if (status === 406 || pgCode === "PGRST106") return "SCHEMA_NOT_EXPOSED";
    if (status >= 500 && status <= 599) return "STORE_UNAVAILABLE";
    return "RPC_REJECTED";
  }

  async function verifyRunnerPermissions(apikey, accessToken) {
    try {
      const timeResult = await callRpc(apikey, accessToken, "pareto32_server_time", {});
      if (timeResult.status !== 200) return rpcFailureCode(timeResult);
      if (
        !timeResult.body ||
        typeof timeResult.body !== "object" ||
        timeResult.body.protocol !== STORE_PROTOCOL ||
        !isIsoTimestamp(timeResult.body.server_now)
      ) {
        return "RPC_RESPONSE_INVALID";
      }

      const reservationResult = await callRpc(
        apikey,
        accessToken,
        "pareto32_get_reservation",
        { p_season: 2026, p_week: 16 },
      );
      if (reservationResult.status !== 200) return rpcFailureCode(reservationResult);
      if (
        !(
          reservationResult.body === null ||
          (typeof reservationResult.body === "object" && !Array.isArray(reservationResult.body))
        )
      ) {
        return "RPC_RESPONSE_INVALID";
      }

      const tableResponse = await fetchWithTimeout(TABLE_ENDPOINT, {
        method: "GET",
        headers: {
          apikey,
          Authorization: `Bearer ${accessToken}`,
          Accept: "application/json",
          "Accept-Profile": DATA_SCHEMA,
        },
      });
      const tableBody = await readJson(tableResponse);
      const tableCode =
        tableBody && typeof tableBody === "object" && typeof tableBody.code === "string"
          ? tableBody.code
          : "";
      if (tableResponse.status === 401 || tableResponse.status === 403 || tableCode === "42501") {
        return "RUNNER_VERIFIED";
      }
      if (tableResponse.status === 200 || tableResponse.status === 206) {
        return "PERMISSION_NOT_RESTRICTED";
      }
      if (tableResponse.status === 406 || tableCode === "PGRST106") {
        return "SCHEMA_NOT_EXPOSED";
      }
      return "PERMISSION_CHECK_FAILED";
    } catch (error) {
      if (error && error.name === "AbortError") return "PERMISSION_TIMEOUT";
      return "PERMISSION_NETWORK_ERROR";
    }
  }

  async function signInAndVerify() {
    if (busy) return;

    const key = validPublishableKey(keyEl.value);
    const email = cleanEmail(emailEl.value);
    let password = passwordEl.value;
    passwordEl.value = "";

    if (!key) {
      keyEl.value = "";
      setStatus("KEY_NOT_PUBLISHABLE");
      return;
    }
    if (!email || typeof password !== "string" || password.length < 1 || password.length > 1024) {
      password = "";
      setStatus("AUTH_INVALID_INPUT");
      return;
    }

    setBusy(true);
    let stage = "AUTH";
    let accessToken = null;
    let authBody = null;

    try {
      const authResult = await requestAuth(key, email, password);
      password = "";
      authBody = authResult.body;

      if (authResult.status !== 200) {
        setStatus(authFailureCode(authResult.status, authBody));
        return;
      }
      if (!authBody || typeof authBody !== "object" || typeof authBody.access_token !== "string") {
        setStatus("AUTH_RESPONSE_INVALID");
        return;
      }

      accessToken = authBody.access_token;
      authBody = null;

      const decoded = decodeJwt(accessToken);
      if (!decoded) {
        setStatus("AUTH_RESPONSE_INVALID");
        return;
      }

      const { header, payload } = decoded;
      if (header.alg !== "ES256" || payload.role !== RUNNER_ROLE) {
        setStatus("AUTH_ROLE_REJECTED");
        return;
      }
      if (!Number.isFinite(payload.exp) || payload.exp <= Date.now() / 1000) {
        setStatus("AUTH_TOKEN_EXPIRED");
        return;
      }
      if (
        typeof payload.sub !== "string" ||
        payload.sub.length < 1 ||
        payload.is_anonymous !== false
      ) {
        setStatus("AUTH_CLAIMS_REJECTED");
        return;
      }

      setStatus("AUTH_OK");
      stage = "PERMISSION";
      const permissionCode = await verifyRunnerPermissions(key, accessToken);
      setStatus(permissionCode);
    } catch (error) {
      if (error && error.name === "AbortError") {
        setStatus(stage === "AUTH" ? "AUTH_TIMEOUT" : "PERMISSION_TIMEOUT");
      } else {
        setStatus(stage === "AUTH" ? "AUTH_NETWORK_ERROR" : "PERMISSION_NETWORK_ERROR");
      }
    } finally {
      password = "";
      accessToken = null;
      authBody = null;
      passwordEl.value = "";
      if (statusEl.textContent === "RUNNER_VERIFIED") {
        keyEl.value = "";
        emailEl.value = "";
      }
      setBusy(false);
    }
  }

  function clearSensitiveInputs() {
    passwordEl.value = "";
    keyEl.value = "";
    emailEl.value = "";
  }

  buttonEl.addEventListener("click", () => {
    void signInAndVerify();
  });

  for (const input of [keyEl, emailEl, passwordEl]) {
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        void signInAndVerify();
      }
    });
  }

  window.addEventListener("pagehide", clearSensitiveInputs);
  window.addEventListener("pageshow", () => {
    clearSensitiveInputs();
    setStatus("IDLE");
  });
})();
