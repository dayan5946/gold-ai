// Cloudflare Worker: receives TradingView alert JSON and exposes latest alert to GOLD AI.
// Bind a KV namespace named GOLD_ALERTS and configure secret GOLD_WEBHOOK_SECRET.
// Deploy as a Worker; use /webhook for TradingView and /latest from the website.

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, X-Gold-Secret",
  "Cache-Control": "no-store"
};

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, { headers: cors });

    if (url.pathname === "/webhook" && request.method === "POST") {
      if (!env.GOLD_ALERTS || !env.GOLD_WEBHOOK_SECRET) {
        return Response.json({ ok: false, error: "Worker KV or secret is not configured" }, { status: 503, headers: cors });
      }
      let body;
      try { body = await request.json(); } catch {
        return Response.json({ ok: false, error: "Invalid JSON" }, { status: 400, headers: cors });
      }
      if (body.secret !== env.GOLD_WEBHOOK_SECRET) {
        return Response.json({ ok: false, error: "Unauthorized" }, { status: 401, headers: cors });
      }
      if (body.source !== "GOLD_AI_TRADINGVIEW" || body.symbol !== "ICMARKETS:XAUUSD" ||
          !["BUY", "SELL", "WAIT"].includes(body.signal) ||
          !Number.isFinite(Number(body.price)) || !Number.isFinite(Number(body.buyScore)) ||
          !Number.isFinite(Number(body.sellScore))) {
        return Response.json({ ok: false, error: "Invalid alert fields" }, { status: 422, headers: cors });
      }
      const record = { ...body, receivedAt: new Date().toISOString() };
      delete record.secret;
      await env.GOLD_ALERTS.put("latest", JSON.stringify(record), { expirationTtl: 60 * 60 * 24 * 7 });
      return Response.json({ ok: true, receivedAt: record.receivedAt }, { headers: cors });
    }

    if (url.pathname === "/latest" && request.method === "GET") {
      if (!env.GOLD_ALERTS) return Response.json({ ok: false, error: "KV is not configured" }, { status: 503, headers: cors });
      const raw = await env.GOLD_ALERTS.get("latest");
      return Response.json(raw ? JSON.parse(raw) : { ok: true, signal: "NO_ALERT", message: "No TradingView alert received yet" }, { headers: cors });
    }

    return Response.json({ ok: false, error: "Not found" }, { status: 404, headers: cors });
  }
};
