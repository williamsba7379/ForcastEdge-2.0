#!/usr/bin/env node
// Research-only loopback HTTP server for the Pareto 3.2 runner password reset.
// Research only. NO BET. No real password was reset by this code or its tests.
//
// The server binds 127.0.0.1 only. The browser talks to this server with
// same-origin JSON requests. This server talks to the pinned Supabase project.
// Secret keys never leave this process. Logs contain only fixed route labels,
// the method, the HTTP status and the stable status code. Request data is
// never logged.

import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import {
  ConfigError,
  createResetService,
  loadConfigFromEnv,
} from "./reset_service.mjs";

const PAGE_DIR = fileURLToPath(new URL("./page/", import.meta.url));
export const MAX_BODY_BYTES = 8192;
const MAX_ASSET_BYTES = 300000;
const BIND_HOST = "127.0.0.1";

export const EXPECTED_CSP =
  "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; " +
  "img-src 'none'; font-src 'none'; base-uri 'none'; form-action 'none'; " +
  "frame-src 'none'; object-src 'none'; manifest-src 'none'; media-src 'none'; " +
  "worker-src 'none'";

const SECURITY_HEADERS = Object.freeze({
  "Content-Security-Policy": EXPECTED_CSP,
  "Cache-Control": "no-store, no-transform, max-age=0",
  Pragma: "no-cache",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
  "Permissions-Policy":
    "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
  "Cross-Origin-Resource-Policy": "same-origin",
  "X-Permitted-Cross-Domain-Policies": "none",
  "X-Frame-Options": "DENY",
  "Strict-Transport-Security": "max-age=31536000",
});

const ASSET_ROUTES = [
  ["/", "index.html", "text/html; charset=utf-8", "STATIC_INDEX"],
  ["/index.html", "index.html", "text/html; charset=utf-8", "STATIC_INDEX"],
  ["/app.js", "app.js", "text/javascript; charset=utf-8", "STATIC_APP"],
  ["/style.css", "style.css", "text/css; charset=utf-8", "STATIC_STYLE"],
  [
    "/integrity.js",
    "integrity.js",
    "text/javascript; charset=utf-8",
    "STATIC_INTEGRITY",
  ],
  ["/robots.txt", "robots.txt", "text/plain; charset=utf-8", "STATIC_ROBOTS"],
];

export function loadPageAssets(pageDir = PAGE_DIR) {
  const base = path.resolve(pageDir);
  const assets = new Map();
  for (const [route, filename, contentType, label] of ASSET_ROUTES) {
    const target = path.resolve(base, filename);
    if (!target.startsWith(base + path.sep)) {
      throw new Error("PAGE_ASSET_MISSING");
    }
    let body;
    try {
      body = fs.readFileSync(target);
    } catch {
      throw new Error("PAGE_ASSET_MISSING");
    }
    if (body.length === 0 || body.length > MAX_ASSET_BYTES) {
      throw new Error("PAGE_ASSET_MISSING");
    }
    assets.set(route, { body, contentType, label });
  }
  return assets;
}

function safeMethod(method) {
  const value = String(method || "").toUpperCase();
  return [
    "GET",
    "HEAD",
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
    "OPTIONS",
  ].includes(value)
    ? value
    : "OTHER";
}

function outcome(httpStatus, status, extra = null) {
  return {
    http: httpStatus,
    body: extra ? { status, ...extra } : { status },
  };
}

function sendRaw(res, method, httpStatus, contentType, body, extraHeaders = {}) {
  if (res.headersSent || res.writableEnded || res.destroyed) return;
  const headers = {
    "Content-Type": contentType,
    "Content-Length": String(body.length),
    ...SECURITY_HEADERS,
    ...extraHeaders,
  };
  res.writeHead(httpStatus, headers);
  if (method === "HEAD") res.end();
  else res.end(body);
}

function sendText(res, method, httpStatus, text, state, extraHeaders, code) {
  const body = Buffer.from(text, "utf8");
  sendRaw(res, method, httpStatus, "text/plain; charset=utf-8", body, extraHeaders);
  state.http = httpStatus;
  state.status = code;
}

function sendJson(res, method, result, state, extraHeaders = {}) {
  const body = Buffer.from(JSON.stringify(result.body), "utf8");
  sendRaw(
    res,
    method,
    result.http,
    "application/json; charset=utf-8",
    body,
    extraHeaders,
  );
  state.http = result.http;
  state.status =
    typeof result.body.status === "string" ? result.body.status : "UNKNOWN";
}

function requestOriginAllowed(req) {
  const site = req.headers["sec-fetch-site"];
  if (
    typeof site === "string" &&
    site !== "same-origin" &&
    site !== "none"
  ) {
    return false;
  }
  const origin = req.headers.origin;
  if (origin === undefined) return true;
  if (typeof origin !== "string" || origin.length > 512) return false;
  // WebKit can send Origin: null for a loopback HTTP same-origin POST.
  // Accept it only when the browser also marks the request same-origin.
  if (origin === "null") return site === "same-origin";
  let parsed;
  try {
    parsed = new URL(origin);
  } catch {
    return false;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
  const host =
    typeof req.headers.host === "string" ? req.headers.host.toLowerCase() : "";
  if (!host) return false;
  return parsed.host.toLowerCase() === host;
}

function readBody(req, maxBytes) {
  return new Promise((resolve) => {
    let settled = false;
    let tooLarge = false;
    let size = 0;
    const chunks = [];
    const finish = (result) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };
    req.on("data", (chunk) => {
      if (settled || tooLarge) return;
      size += chunk.length;
      if (size > maxBytes) {
        tooLarge = true;
        chunks.length = 0;
        finish({ ok: false, status: "REQUEST_TOO_LARGE" });
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      if (settled || tooLarge) return;
      const text = Buffer.concat(chunks).toString("utf8");
      if (text.length === 0) {
        finish({ ok: false, status: "INVALID_INPUT" });
        return;
      }
      try {
        finish({ ok: true, value: JSON.parse(text) });
      } catch {
        finish({ ok: false, status: "INVALID_INPUT" });
      }
    });
    req.on("error", () => finish({ ok: false, status: "INVALID_INPUT" }));
    req.on("aborted", () => finish({ ok: false, status: "INVALID_INPUT" }));
  });
}

export function createHttpServer(service, options = {}) {
  const assets = options.assets || loadPageAssets(options.pageDir || PAGE_DIR);
  const logger =
    typeof options.logger === "function"
      ? options.logger
      : (entry) => {
          process.stdout.write(`${JSON.stringify(entry)}\n`);
        };

  async function route(req, res, state) {
    const method = safeMethod(req.method);
    const rawUrl = typeof req.url === "string" ? req.url : "";
    let url = null;
    if (rawUrl.startsWith("/") && rawUrl.length <= 2048) {
      try {
        url = new URL(rawUrl, "http://127.0.0.1");
      } catch {
        url = null;
      }
    }
    const pathname = url ? url.pathname : "";
    const hasQuery = !url || rawUrl.includes("?") || url.search.length > 0;

    const asset = assets.get(pathname);
    if (asset) {
      state.route = asset.label;
      if (hasQuery) {
        sendText(res, method, 404, "NOT_FOUND\n", state, {}, "NOT_FOUND");
        return;
      }
      if (method !== "GET" && method !== "HEAD") {
        sendText(
          res,
          method,
          405,
          "METHOD_NOT_ALLOWED\n",
          state,
          { Allow: "GET, HEAD" },
          "METHOD_NOT_ALLOWED",
        );
        return;
      }
      sendRaw(res, method, 200, asset.contentType, asset.body);
      state.http = 200;
      state.status = "OK";
      return;
    }

    const apiRoute =
      pathname === "/api/admin/authorize"
        ? "API_AUTHORIZE"
        : pathname === "/api/reset"
          ? "API_RESET"
          : "";
    if (apiRoute) {
      state.route = apiRoute;
      if (hasQuery) {
        sendJson(res, method, outcome(404, "NOT_FOUND"), state);
        return;
      }
      if (method !== "POST") {
        sendJson(res, method, outcome(405, "METHOD_NOT_ALLOWED"), state, {
          Allow: "POST",
        });
        return;
      }
      if (!requestOriginAllowed(req)) {
        sendJson(res, method, outcome(403, "ORIGIN_REJECTED"), state);
        return;
      }
      const mediaType = String(req.headers["content-type"] || "")
        .split(";")[0]
        .trim()
        .toLowerCase();
      if (mediaType !== "application/json") {
        sendJson(res, method, outcome(415, "UNSUPPORTED_MEDIA_TYPE"), state);
        return;
      }
      const declaredLength = Number(req.headers["content-length"]);
      if (Number.isFinite(declaredLength) && declaredLength > MAX_BODY_BYTES) {
        sendJson(res, method, outcome(413, "REQUEST_TOO_LARGE"), state, {
          Connection: "close",
        });
        return;
      }
      const body = await readBody(req, MAX_BODY_BYTES);
      if (!body.ok) {
        const httpStatus = body.status === "REQUEST_TOO_LARGE" ? 413 : 400;
        sendJson(
          res,
          method,
          outcome(httpStatus, body.status),
          state,
          body.status === "REQUEST_TOO_LARGE" ? { Connection: "close" } : {},
        );
        return;
      }
      let result;
      try {
        result =
          apiRoute === "API_AUTHORIZE"
            ? await service.authorize(body.value)
            : await service.reset(body.value);
      } catch {
        result = outcome(500, "INTERNAL_ERROR");
      }
      sendJson(res, method, result, state);
      return;
    }

    sendText(res, method, 404, "NOT_FOUND\n", state, {}, "NOT_FOUND");
  }

  return http.createServer({ maxHeaderSize: 8192 }, async (req, res) => {
    const method = safeMethod(req.method);
    const state = { route: "UNKNOWN", http: 0, status: "INTERNAL_ERROR" };
    try {
      await route(req, res, state);
      if (state.http === 0) {
        state.http = 500;
        state.status = "INTERNAL_ERROR";
      }
    } catch {
      state.http = 500;
      state.status = "INTERNAL_ERROR";
      try {
        sendJson(res, method, outcome(500, "INTERNAL_ERROR"), state);
      } catch {
        // The socket may already be closed. Nothing is logged except the code.
      }
    }
    try {
      logger({
        ts: new Date().toISOString(),
        event: "REQUEST",
        route: state.route,
        method,
        http: state.http,
        status: state.status,
      });
    } catch {
      // Logging must never affect the response.
    }
  });
}

async function main() {
  let config;
  try {
    config = loadConfigFromEnv(process.env);
  } catch (error) {
    const code = error instanceof ConfigError ? error.code : "CONFIG_INVALID";
    process.stderr.write(`STARTUP_FAILED=${code}\n`);
    process.exitCode = 1;
    return;
  }

  let assets;
  try {
    assets = loadPageAssets();
  } catch {
    process.stderr.write("STARTUP_FAILED=PAGE_ASSET_MISSING\n");
    process.exitCode = 1;
    return;
  }

  const service = createResetService(config);
  const server = createHttpServer(service, { assets });
  server.requestTimeout = 30000;
  server.headersTimeout = 15000;
  server.keepAliveTimeout = 5000;
  server.on("error", () => {
    process.stderr.write("STARTUP_FAILED=SERVER_ERROR\n");
    process.exitCode = 1;
  });
  server.listen(config.port, BIND_HOST, () => {
    const address = server.address();
    const port = address && typeof address === "object" ? address.port : 0;
    process.stdout.write(`RESET_SERVER_PORT=${port}\n`);
    process.stdout.write(
      `${JSON.stringify({
        ts: new Date().toISOString(),
        event: "STARTUP",
        bind: BIND_HOST,
        port,
        test_mode: config.testMode,
        target_uid: "fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5",
      })}\n`,
    );
  });

  const stop = () => {
    server.close(() => process.exit(0));
  };
  process.on("SIGTERM", stop);
  process.on("SIGINT", stop);
}

const isMain =
  typeof process.argv[1] === "string" &&
  import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) {
  void main();
}
