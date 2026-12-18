// ForecastEdge Unified NFL Research 4.4 independent wake scheduler.
// Free Cloudflare Worker Cron Trigger. Research only. NO BET.
// It signs POST /tick with RESEARCH42_WORKER_HMAC. No GitHub scheduler is used.

function hex(buffer) {
  return Array.from(new Uint8Array(buffer)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function buildSignedRequest(tickUrl, hmacKey, nowMs = Date.now()) {
  const issued = Math.floor(nowMs / 1000);
  const nonce = crypto.randomUUID();
  const body = JSON.stringify({ issued, nonce });
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(hmacKey),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  const signature = hex(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(body)));
  return {
    url: `${tickUrl.replace(/\/+$/, "")}/tick`,
    init: {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Research42-Signature": signature,
        "User-Agent": "ForecastEdge-Research44-Scheduler",
      },
      body,
    },
  };
}

export async function wake(env, nowMs = Date.now()) {
  if (!env.WORKER_TICK_URL) throw new Error("WORKER_TICK_URL is not set");
  if (!env.RESEARCH42_WORKER_HMAC || env.RESEARCH42_WORKER_HMAC.length < 32) {
    throw new Error("RESEARCH42_WORKER_HMAC is not set or shorter than 32 characters");
  }
  const { url, init } = await buildSignedRequest(env.WORKER_TICK_URL, env.RESEARCH42_WORKER_HMAC, nowMs);
  const response = await fetch(url, init);
  const text = await response.text();
  if (!response.ok) {
    throw new Error(`tick failed with HTTP ${response.status}`);
  }
  let parsed = null;
  try { parsed = JSON.parse(text); } catch (e) { parsed = null; }
  if (!parsed || parsed.research_only !== true || parsed.wager !== "NO BET") {
    throw new Error("tick response failed research-only check");
  }
  return { status: response.status, worker_status: parsed.status, research_only: true };
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(wake(env));
  },
  async fetch(request, env) {
    if (request.method !== "GET") return new Response("method not allowed", { status: 405 });
    const url = new URL(request.url);
    if (url.pathname !== "/health") return new Response("not found", { status: 404 });
    return Response.json({
      service: "forecastedge-research-44-tick",
      status: "ok",
      research_only: true,
      wager: "NO BET",
      tick_url_configured: Boolean(env.WORKER_TICK_URL),
      hmac_configured: Boolean(env.RESEARCH42_WORKER_HMAC && env.RESEARCH42_WORKER_HMAC.length >= 32),
    });
  },
};
