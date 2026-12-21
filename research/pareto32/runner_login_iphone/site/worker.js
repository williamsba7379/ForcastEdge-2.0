// Static Worker for the temporary Pareto 3.2 iPhone runner sign-in page.
// Research only. NO BET. It serves fixed files with strict headers, rejects
// every write method, and holds no credentials or logs.

const CSP =
  "default-src 'none'; script-src 'self'; style-src 'self'; " +
  "connect-src 'self' " +
  "https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1/token " +
  "https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1/rpc/ " +
  "https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1/reservations; " +
  "img-src 'none'; font-src 'none'; base-uri 'none'; form-action 'none'; " +
  "frame-src 'none'; object-src 'none'; manifest-src 'none'; media-src 'none'; " +
  "worker-src 'none'";

const FILES = new Map([
  ["/", ["/index.html", "text/html; charset=utf-8"]],
  ["/index.html", ["/index.html", "text/html; charset=utf-8"]],
  ["/app.js", ["/app.js", "text/javascript; charset=utf-8"]],
  ["/style.css", ["/style.css", "text/css; charset=utf-8"]],
  ["/integrity.js", ["/integrity.js", "text/javascript; charset=utf-8"]],
  ["/robots.txt", ["/robots.txt", "text/plain; charset=utf-8"]],
]);

function securityHeaders(contentType, contentLength) {
  return {
    "Content-Type": contentType,
    "Content-Length": String(contentLength),
    "Content-Security-Policy": CSP,
    "Cache-Control": "no-store, no-transform, max-age=0",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Permissions-Policy":
      "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Permitted-Cross-Domain-Policies": "none",
    "X-Frame-Options": "DENY",
    "Strict-Transport-Security": "max-age=31536000",
  };
}

function textResponse(status, text, extraHeaders, omitBody) {
  const body = new TextEncoder().encode(text);
  const headers = {
    ...securityHeaders("text/plain; charset=utf-8", body.byteLength),
    ...extraHeaders,
  };
  return new Response(omitBody ? null : body, { status, headers });
}

export default {
  async fetch(request, env) {
    const method = request.method.toUpperCase();
    if (method !== "GET" && method !== "HEAD") {
      return textResponse(
        405,
        "METHOD_NOT_ALLOWED\n",
        { Allow: "GET, HEAD" },
        method === "HEAD",
      );
    }

    const url = new URL(request.url);
    if (url.search) {
      return textResponse(404, "NOT_FOUND\n", {}, method === "HEAD");
    }

    const entry = FILES.get(url.pathname);
    if (!entry) {
      return textResponse(404, "NOT_FOUND\n", {}, method === "HEAD");
    }

    let assetResponse;
    try {
      const assetUrl = new URL(entry[0], url.origin).toString();
      assetResponse = await env.ASSETS.fetch(
        new Request(assetUrl, { method: "GET" }),
      );
    } catch {
      return textResponse(503, "STORE_UNAVAILABLE\n", {}, method === "HEAD");
    }

    if (!assetResponse || assetResponse.status !== 200) {
      return textResponse(404, "NOT_FOUND\n", {}, method === "HEAD");
    }

    const body = await assetResponse.arrayBuffer();
    const headers = securityHeaders(entry[1], body.byteLength);
    return new Response(method === "HEAD" ? null : body, {
      status: 200,
      headers,
    });
  },
};
