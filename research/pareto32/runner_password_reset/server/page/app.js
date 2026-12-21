(() => {
  "use strict";

  const CODE_PATTERN = /^p32r_[A-Za-z0-9_-]{43}$/;
  const STATUS_PATTERN = /^[A-Z][A-Z0-9_]{2,63}$/;
  const CONTROL_RE = /[\u0000-\u001f\u007f]/;
  const WHITESPACE_RE = /[\s\u0000-\u001f\u007f]/;
  const REQUEST_TIMEOUT_MS = 30000;
  const MAX_RESPONSE_LENGTH = 20000;
  const PASSWORD_MIN_CHARS = 12;
  const PASSWORD_MIN_BYTES = 12;
  const PASSWORD_MAX_BYTES = 72;

  const adminEmailEl = document.getElementById("admin-email");
  const adminPasswordEl = document.getElementById("admin-password");
  const authorizeButtonEl = document.getElementById("authorize");
  const authorizeStatusEl = document.getElementById("authorize-status");
  const approvalEl = document.getElementById("approval");
  const approvalCodeEl = document.getElementById("approval-code");
  const approvalExpiryEl = document.getElementById("approval-expiry");
  const resetCodeEl = document.getElementById("reset-code");
  const newPasswordEl = document.getElementById("new-password");
  const confirmPasswordEl = document.getElementById("confirm-password");
  const resetButtonEl = document.getElementById("reset");
  const resetStatusEl = document.getElementById("reset-status");

  const controls = [
    adminEmailEl,
    adminPasswordEl,
    authorizeButtonEl,
    resetCodeEl,
    newPasswordEl,
    confirmPasswordEl,
    resetButtonEl,
  ];
  let busy = false;

  function setStatus(element, code) {
    const value = typeof code === "string" ? code : "";
    element.textContent = STATUS_PATTERN.test(value) ? value : "UNEXPECTED_RESPONSE";
  }

  function setBusy(value) {
    busy = value;
    for (const control of controls) {
      if (control) control.disabled = value;
    }
    if (authorizeButtonEl) {
      authorizeButtonEl.setAttribute("aria-busy", value ? "true" : "false");
    }
    if (resetButtonEl) {
      resetButtonEl.setAttribute("aria-busy", value ? "true" : "false");
    }
  }

  function validEmail(value) {
    if (typeof value !== "string") return "";
    const email = value.trim();
    if (email.length < 3 || email.length > 320) return "";
    if (WHITESPACE_RE.test(email)) return "";
    if (!email.includes("@") || email.startsWith("@") || email.endsWith("@")) {
      return "";
    }
    return email;
  }

  function passwordPolicyOk(value) {
    if (typeof value !== "string") return false;
    if (value.length < PASSWORD_MIN_CHARS) return false;
    const bytes = new TextEncoder().encode(value).length;
    if (bytes < PASSWORD_MIN_BYTES || bytes > PASSWORD_MAX_BYTES) return false;
    if (CONTROL_RE.test(value)) return false;
    if (!/\p{L}/u.test(value) || !/\p{N}/u.test(value)) return false;
    return true;
  }

  function clearApproval() {
    if (approvalEl) approvalEl.hidden = true;
    if (approvalCodeEl) approvalCodeEl.textContent = "PENDING";
    if (approvalExpiryEl) approvalExpiryEl.textContent = "";
  }

  function clearSensitiveInputs() {
    if (adminEmailEl) adminEmailEl.value = "";
    if (adminPasswordEl) adminPasswordEl.value = "";
    if (resetCodeEl) resetCodeEl.value = "";
    if (newPasswordEl) newPasswordEl.value = "";
    if (confirmPasswordEl) confirmPasswordEl.value = "";
    clearApproval();
  }

  async function fetchJson(path, payload) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    try {
      const response = await fetch(path, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify(payload),
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        referrerPolicy: "no-referrer",
        mode: "same-origin",
        signal: controller.signal,
      });
      const text = await response.text();
      if (
        typeof text !== "string" ||
        text.length === 0 ||
        text.length > MAX_RESPONSE_LENGTH
      ) {
        return { outcome: "UNEXPECTED_RESPONSE", body: null };
      }
      let parsed;
      try {
        parsed = JSON.parse(text);
      } catch {
        return { outcome: "UNEXPECTED_RESPONSE", body: null };
      }
      const status =
        parsed &&
        typeof parsed === "object" &&
        typeof parsed.status === "string" &&
        STATUS_PATTERN.test(parsed.status)
          ? parsed.status
          : "UNEXPECTED_RESPONSE";
      return { outcome: status, body: parsed };
    } catch (error) {
      if (error && error.name === "AbortError") {
        return { outcome: "REQUEST_TIMEOUT", body: null };
      }
      return { outcome: "NETWORK_ERROR", body: null };
    } finally {
      clearTimeout(timer);
    }
  }

  async function authorize() {
    if (busy) return;

    const email = validEmail(adminEmailEl.value);
    let adminPassword = adminPasswordEl.value;
    adminPasswordEl.value = "";

    if (
      !email ||
      typeof adminPassword !== "string" ||
      adminPassword.length < 1 ||
      adminPassword.length > 1024
    ) {
      adminPassword = "";
      clearApproval();
      setStatus(authorizeStatusEl, "INVALID_INPUT");
      return;
    }

    setBusy(true);
    setStatus(authorizeStatusEl, "AUTHORIZING");
    try {
      const result = await fetchJson("/api/admin/authorize", {
        admin_email: email,
        admin_password: adminPassword,
      });
      adminPassword = "";
      if (result.outcome === "AUTHORIZATION_CREATED") {
        const body = result.body;
        if (
          body &&
          typeof body.authorization_code === "string" &&
          CODE_PATTERN.test(body.authorization_code) &&
          Number.isInteger(body.expires_in_seconds) &&
          body.expires_in_seconds >= 1 &&
          body.expires_in_seconds <= 1800
        ) {
          const minutes = Math.max(
            1,
            Math.round(body.expires_in_seconds / 60),
          );
          approvalCodeEl.textContent = body.authorization_code;
          approvalExpiryEl.textContent = `Use this code within ${minutes} ${
            minutes === 1 ? "minute" : "minutes"
          }. It works once.`;
          approvalEl.hidden = false;
          adminEmailEl.value = "";
          setStatus(authorizeStatusEl, "AUTHORIZATION_CREATED");
        } else {
          clearApproval();
          setStatus(authorizeStatusEl, "UNEXPECTED_RESPONSE");
        }
      } else {
        clearApproval();
        setStatus(authorizeStatusEl, result.outcome);
      }
    } finally {
      adminPassword = "";
      adminPasswordEl.value = "";
      setBusy(false);
    }
  }

  async function resetPassword() {
    if (busy) return;

    const code = resetCodeEl.value.trim();
    let newPassword = newPasswordEl.value;
    const confirmPassword = confirmPasswordEl.value;
    resetCodeEl.value = "";
    newPasswordEl.value = "";
    confirmPasswordEl.value = "";

    if (!CODE_PATTERN.test(code)) {
      newPassword = "";
      setStatus(resetStatusEl, "AUTHORIZATION_INVALID");
      return;
    }
    if (newPassword !== confirmPassword) {
      newPassword = "";
      setStatus(resetStatusEl, "PASSWORD_MISMATCH");
      return;
    }
    if (!passwordPolicyOk(newPassword)) {
      newPassword = "";
      setStatus(resetStatusEl, "NEW_PASSWORD_WEAK");
      return;
    }

    setBusy(true);
    setStatus(resetStatusEl, "RESETTING");
    try {
      const result = await fetchJson("/api/reset", {
        authorization_code: code,
        new_password: newPassword,
      });
      newPassword = "";
      clearApproval();
      setStatus(resetStatusEl, result.outcome);
    } finally {
      newPassword = "";
      resetCodeEl.value = "";
      newPasswordEl.value = "";
      confirmPasswordEl.value = "";
      setBusy(false);
    }
  }

  authorizeButtonEl.addEventListener("click", () => {
    void authorize();
  });

  resetButtonEl.addEventListener("click", () => {
    void resetPassword();
  });

  for (const input of [adminEmailEl, adminPasswordEl]) {
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        void authorize();
      }
    });
  }

  for (const input of [resetCodeEl, newPasswordEl, confirmPasswordEl]) {
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        void resetPassword();
      }
    });
  }

  window.addEventListener("pagehide", clearSensitiveInputs);
  window.addEventListener("pageshow", () => {
    clearSensitiveInputs();
    setStatus(authorizeStatusEl, "IDLE");
    setStatus(resetStatusEl, "IDLE");
  });
})();
