import { ensurePushStorageReady } from "../../_push-storage.js";

const GROUP_RE = /^(?:[1-9]|1[0-8])\.1$/;

function detectPlatform(request) {
  const ua = (request.headers.get("User-Agent") || "").slice(0, 1000);
  const platformHint = (request.headers.get("Sec-CH-UA-Platform") || "").toLowerCase();
  if (/Android/i.test(ua) || platformHint.includes("android")) return "android";
  if (/(iPhone|iPad|iPod)/i.test(ua) || platformHint.includes("ios") ||
      (/Macintosh/i.test(ua) && request.headers.get("Sec-CH-UA-Mobile") === "?1")) return "ios";
  if (/Windows|Macintosh|X11|Linux|CrOS/i.test(ua)) return "desktop";
  return "unknown";
}

async function ensureBrowserPlatformColumn(db) {
  const columns = await db.prepare("PRAGMA table_info(push_subscriptions)").all();
  const names = new Set((columns.results || []).map((column) => column.name));
  if (!names.has("platform")) await db.prepare(
    "ALTER TABLE push_subscriptions ADD COLUMN platform TEXT NOT NULL DEFAULT 'unknown'"
  ).run();
}

export async function onRequestPost({ request, env }) {
  if (!env.PUSH_DB) {
    return Response.json({ error: "push_storage_not_configured" }, { status: 503 });
  }
  let stage = "parse_request";
  try {
    const body = await request.json();
    const group = typeof body.group === "string" ? body.group : "";
    const subscription = body.subscription;
    stage = "parse_endpoint";
    const endpoint = typeof subscription?.endpoint === "string" ? new URL(subscription.endpoint) : null;
    const allowedPushHost = endpoint && (
      endpoint.hostname === "fcm.googleapis.com" ||
      endpoint.hostname === "web.push.apple.com" ||
      endpoint.hostname === "updates.push.services.mozilla.com" ||
      endpoint.hostname.endsWith(".push.services.mozilla.com")
    );
    if (!GROUP_RE.test(group) || !endpoint || endpoint.protocol !== "https:" ||
        endpoint.href.length > 2048 || !allowedPushHost || !subscription.keys ||
        typeof subscription.keys.p256dh !== "string" || typeof subscription.keys.auth !== "string") {
      return Response.json({ error: "invalid_subscription" }, { status: 400 });
    }

    stage = "storage_migration";
    await ensurePushStorageReady(env);

    stage = "db_schema";
    await ensureBrowserPlatformColumn(env.PUSH_DB);
    const platform = detectPlatform(request);

    stage = "db_lookup";
    let id = typeof body.id === "string" && /^[a-f0-9-]{36}$/i.test(body.id) ? body.id : "";
    if (id) {
      const existing = await env.PUSH_DB.prepare(
        "SELECT id FROM push_subscriptions WHERE id = ?1"
      ).bind(id).first();
      if (!existing) id = "";
    }
    if (!id) id = crypto.randomUUID();

    stage = "db_write";
    await env.PUSH_DB.prepare(
      "INSERT INTO push_subscriptions (id, group_id, subscription_json, created_at, platform) VALUES (?1, ?2, ?3, ?4, ?5) " +
      "ON CONFLICT(id) DO UPDATE SET group_id = excluded.group_id, subscription_json = excluded.subscription_json, created_at = excluded.created_at, platform = excluded.platform"
    ).bind(id, group, JSON.stringify(subscription), new Date().toISOString(), platform).run();

    return Response.json({ ok: true, id }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const errorName = typeof error?.name === "string" ? error.name.slice(0, 80) : "Error";
    const errorMessage = typeof error?.message === "string"
      ? error.message.replace(/[\r\n\t]+/g, " ").slice(0, 300)
      : String(error).slice(0, 300);
    console.error("Push subscription failed at " + stage + ": " + errorName + ": " + errorMessage);
    return Response.json({
      error: "subscription_failed",
      stage,
      detail: { name: errorName, message: errorMessage }
    }, { status: 500 });
  }
}

export async function onRequestDelete({ request, env }) {
  if (!env.PUSH_DB) {
    return Response.json({ error: "push_storage_not_configured" }, { status: 503 });
  }
  try {
    const body = await request.json();
    const id = typeof body.id === "string" && /^[a-f0-9-]{36}$/i.test(body.id) ? body.id : "";
    if (!id) return Response.json({ error: "invalid_subscription_id" }, { status: 400 });
    await ensurePushStorageReady(env);
    await env.PUSH_DB.prepare("DELETE FROM push_subscriptions WHERE id = ?1").bind(id).run();
    return Response.json({ ok: true });
  } catch (error) {
    console.error("Push unsubscribe failed:", error);
    return Response.json({ error: "unsubscribe_failed" }, { status: 500 });
  }
}
