import { isAdminRequest } from "../../_auth.js";
import { ensurePushStorageReady } from "../../_push-storage.js";
import { onRequestPost as sendPush } from "../push/notify.js";

const CAMPAIGN_KEY = "android_install_campaign_v1";
const LOCK_KEY = "android_install_campaign_lock_v1";
const APK_URL = "https://kryvyi-rig-alerts.pages.dev/api/app-update/apk";
const GROUPS = Array.from({ length: 18 }, (_, index) => (index + 1) + ".1");

export async function onRequestPost({ request, env }) {
  if (!(await isAdminRequest(request, env))) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }
  if (!env.PUSH_DB || !env.PUSH_NOTIFY_SECRET || !env.VAPID_PUBLIC_KEY || !env.VAPID_PRIVATE_KEY) {
    return Response.json({ error: "push_not_configured" }, { status: 503 });
  }
  try {
    await ensurePushStorageReady(env);
    const prior = await env.PUSH_DB.prepare(
      "SELECT value FROM push_meta WHERE key = ?1"
    ).bind(CAMPAIGN_KEY).first();
    if (prior?.value === "done") {
      return Response.json({ already_sent: true }, { status: 409, headers: { "Cache-Control": "no-store" } });
    }
    const lock = await env.PUSH_DB.prepare(
      "INSERT OR IGNORE INTO push_meta (key, value) VALUES (?1, 'running')"
    ).bind(LOCK_KEY).run();
    if (Number(lock.meta?.changes || 0) !== 1) {
      return Response.json({ campaign_running: true }, { status: 409, headers: { "Cache-Control": "no-store" } });
    }

    const digest = await crypto.subtle.digest(
      "SHA-256", new TextEncoder().encode("KR Alerts Android install campaign v1")
    );
    const hash = Array.from(new Uint8Array(digest))
      .map((byte) => byte.toString(16).padStart(2, "0")).join("");
    const today = new Date().toISOString().slice(0, 10);
    const payload = {
      browserOnly: true,
      changes: [{
        kind: "install_campaign",
        hash,
        day: "today",
        date: today,
        groups: GROUPS,
        title: "📲 KR Alerts — Android-застосунок",
        body: "Завантажте застосунок KR Alerts. Натисніть, щоб встановити.",
        url: APK_URL
      }]
    };
    const internalRequest = new Request("https://internal.invalid/api/push/notify", {
      method: "POST",
      headers: {
        "Authorization": "Bearer " + env.PUSH_NOTIFY_SECRET,
        "Content-Type": "application/json"
      },
      body: JSON.stringify(payload)
    });
    const response = await sendPush({ request: internalRequest, env });
    const result = await response.json();
    if (!response.ok || Number(result.failed || 0) > 0) {
      await env.PUSH_DB.prepare("DELETE FROM push_meta WHERE key = ?1").bind(LOCK_KEY).run();
      return Response.json({ error: "campaign_delivery_incomplete", delivery: result }, {
        status: 502, headers: { "Cache-Control": "no-store" }
      });
    }
    await env.PUSH_DB.prepare(
      "INSERT INTO push_meta (key, value) VALUES (?1, 'done') " +
      "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
    ).bind(CAMPAIGN_KEY).run();
    await env.PUSH_DB.prepare("UPDATE push_meta SET value = 'done' WHERE key = ?1").bind(LOCK_KEY).run();
    return Response.json({ ok: true, delivery: result }, {
      headers: { "Cache-Control": "no-store" }
    });
  } catch (error) {
    try { await env.PUSH_DB.prepare("DELETE FROM push_meta WHERE key = ?1").bind(LOCK_KEY).run(); } catch {}
    console.error("Android install campaign failed:", String(error));
    return Response.json({ error: "campaign_failed" }, { status: 500 });
  }
}
