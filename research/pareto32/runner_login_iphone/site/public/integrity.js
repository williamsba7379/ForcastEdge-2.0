(() => {
  "use strict";

  const EXPECTED = Object.freeze({
    "app.js": "b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a",
    "style.css": "ee04f82e491230e86c52984739c8e074cbd85eb2d6104b1ce52d3f44ac438f08",
  });
  const CONTROL_IDS = ["publishable-key", "email", "password", "sign-in"];
  const MAX_BYTES = 200000;
  const FETCH_TIMEOUT_MS = 15000;

  const rootEl = document.getElementById("integrity");
  const statusEl = document.getElementById("integrity-status");
  const codeEl = document.getElementById("source-id");
  const controls = CONTROL_IDS.map((id) => document.getElementById(id)).filter(
    (element) => element !== null,
  );

  function setControlsDisabled(disabled) {
    for (const control of controls) {
      control.disabled = disabled;
    }
  }

  function setGate(state, code, displayCode) {
    rootEl.dataset.state = state;
    statusEl.textContent = code;
    if (state === "pass") {
      codeEl.textContent = displayCode || "PENDING";
      setControlsDisabled(false);
      return;
    }
    codeEl.textContent = state === "checking" ? "PENDING" : "BLOCKED";
    setControlsDisabled(true);
  }

  async function sha256Hex(bytes) {
    const digest = await window.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(digest), (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("");
  }

  async function fetchBytes(name) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
    try {
      const response = await fetch(`./${name}`, {
        method: "GET",
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        referrerPolicy: "no-referrer",
        mode: "same-origin",
        signal: controller.signal,
      });
      if (response.status !== 200) {
        throw new Error("status");
      }
      const declaredLength = Number(response.headers.get("content-length") || "0");
      if (declaredLength > MAX_BYTES) {
        throw new Error("size");
      }
      const bytes = new Uint8Array(await response.arrayBuffer());
      if (bytes.byteLength === 0 || bytes.byteLength > MAX_BYTES) {
        throw new Error("size");
      }
      return bytes;
    } finally {
      clearTimeout(timer);
    }
  }

  function formatSourceId(hex) {
    return hex
      .slice(0, 12)
      .toUpperCase()
      .match(/.{1,4}/g)
      .join("-");
  }

  async function run() {
    if (!rootEl || !statusEl || !codeEl) {
      setControlsDisabled(true);
      return;
    }

    setGate("checking", "CHECKING_SOURCE");

    if (
      window.isSecureContext !== true ||
      !window.crypto ||
      !window.crypto.subtle ||
      controls.length !== CONTROL_IDS.length
    ) {
      setGate("fail", "SOURCE_CHECK_UNAVAILABLE");
      return;
    }

    try {
      const hashes = {};
      for (const name of Object.keys(EXPECTED)) {
        const bytes = await fetchBytes(name);
        const actual = await sha256Hex(bytes);
        if (actual !== EXPECTED[name]) {
          setGate("fail", "SOURCE_MISMATCH");
          return;
        }
        hashes[name] = actual;
      }

      const combined = `${hashes["app.js"]}\n${hashes["style.css"]}\n`;
      const sourceId = formatSourceId(
        await sha256Hex(new TextEncoder().encode(combined)),
      );
      if (codeEl.dataset.sourceId !== sourceId) {
        setGate("fail", "SOURCE_ID_MISMATCH");
        return;
      }

      setGate("pass", "SOURCE_VERIFIED", sourceId);
    } catch (error) {
      if (error && error.name === "AbortError") {
        setGate("fail", "SOURCE_CHECK_TIMEOUT");
      } else {
        setGate("fail", "SOURCE_CHECK_FAILED");
      }
    }
  }

  void run();
})();
