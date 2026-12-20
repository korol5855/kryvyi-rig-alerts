import { isAdminRequest } from "../../_auth.js";
import { ensurePushStorageReady } from "../../_push-storage.js";

export async function onRequestGet({ request, env }) {
  if (!(await isAdminRequest(request, env))) {
    return Response.json({ error: "unauthorized" }, { status: 401, headers: { "Cache-Control": "no-store" } });
  }
  if (!env.PUSH_DB) return Response.json({ error: "push_storage_not_configured" }, { status: 503 });
  try {
    await ensurePushStorageReady(env);
    await env.PUSH_DB.prepare(
      "CREATE TABLE IF NOT EXISTS android_push_tokens (" +
      "token TEXT PRIMARY KEY NOT NULL, groups_json TEXT NOT NULL, updated_at TEXT NOT NULL, " +
      "install_id TEXT, notifications_enabled INTEGER NOT NULL DEFAULT 1, " +
      "notification_permission INTEGER NOT NULL DEFAULT 1, app_version TEXT NOT NULL DEFAULT '')"
    ).run();
    const columns = await env.PUSH_DB.prepare("PRAGMA table_info(android_push_tokens)").all();
    const existing = new Set((columns.results || []).map((column) => column.name));
    for (const [name, definition] of [
      ["install_id", "TEXT"],
      ["notifications_enabled", "INTEGER NOT NULL DEFAULT 1"],
      ["notification_permission", "INTEGER NOT NULL DEFAULT 1"],
      ["app_version", "TEXT NOT NULL DEFAULT ''"]
    ]) {
      if (!existing.has(name)) await env.PUSH_DB.prepare(
        "ALTER TABLE android_push_tokens ADD COLUMN " + name + " " + definition
      ).run();
    }
    const android = await env.PUSH_DB.prepare(
      "SELECT COUNT(*) AS total, " +
      "SUM(CASE WHEN notifications_enabled = 1 AND notification_permission = 1 THEN 1 ELSE 0 END) AS push_enabled, " +
      "SUM(CASE WHEN notifications_enabled = 0 THEN 1 ELSE 0 END) AS app_notifications_off, " +
      "SUM(CASE WHEN notification_permission = 0 THEN 1 ELSE 0 END) AS os_permission_off, " +
      "COUNT(DISTINCT install_id) AS installations FROM android_push_tokens"
    ).first();
    const browser = await env.PUSH_DB.prepare(
      "SELECT COUNT(*) AS total, COUNT(DISTINCT group_id) AS groups_count FROM push_subscriptions"
    ).first();
    return Response.json({
      android: {
        registered_tokens: Number(android?.total || 0),
        installations: Number(android?.installations || 0),
        push_enabled: Number(android?.push_enabled || 0),
        app_notifications_off: Number(android?.app_notifications_off || 0),
        os_permission_off: Number(android?.os_permission_off || 0)
      },
      browser: {
        subscriptions: Number(browser?.total || 0),
        groups_count: Number(browser?.groups_count || 0),
        platform: "unknown"
      },
      install_campaign: {
        ready: false,
        reason: "Платформу браузерних підписок ще не визначено. Тому безпечний список Android-користувачів без застосунку поки не сформувати."
      },
      checked_at: new Date().toISOString()
    }, { headers: { "Cache-Control": "no-store", "Pragma": "no-cache" } });
  } catch (error) {
    console.error("Push audience statistics failed:", String(error));
    return Response.json({ error: "push_audience_stats_failed" }, { status: 500 });
  }
}