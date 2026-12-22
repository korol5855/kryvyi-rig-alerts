import { isAdminRequest } from "../../_auth.js";

export async function onRequestGet({ request, env }) {
  if (!(await isAdminRequest(request, env))) {
    return Response.json({ error: "unauthorized" }, {
      status: 401,
      headers: { "Cache-Control": "no-store" }
    });
  }
  const result = {
    database: { ok: false, info: "PUSH_DB" },
    browser: { configured: !!(env.VAPID_PUBLIC_KEY && env.VAPID_PRIVATE_KEY), info: "Web Push · VAPID" },
    android: { configured: !!env.ANDROID_FCM_SERVICE_ACCOUNT, info: "Firebase · FCM" },
    audience: { total: 0, browser: 0, android: 0 },
    lastSuccess: null
  };
  if (!env.PUSH_DB) {
    result.database.info = "Не налаштовано прив'язку PUSH_DB";
    return Response.json(result, { headers: { "Cache-Control": "no-store" } });
  }
  try {
    const browser = await env.PUSH_DB.prepare(
      "SELECT COUNT(DISTINCT subscription_json) AS count FROM push_subscriptions"
    ).first();
    const android = await env.PUSH_DB.prepare(
      "SELECT COUNT(*) AS count FROM android_push_tokens WHERE notifications_enabled = 1 AND notification_permission = 1"
    ).first();
    const last = await env.PUSH_DB.prepare(
      "SELECT MAX(sent_at) AS sent_at FROM push_notification_sends"
    ).first();
    result.audience.browser = Number(browser?.count || 0);
    result.audience.android = Number(android?.count || 0);
    result.audience.total = result.audience.browser + result.audience.android;
    result.lastSuccess = last?.sent_at || null;
    result.database = { ok: true, info: "D1 доступна · запити виконано" };
  } catch (error) {
    console.error("Push diagnostics failed:", String(error));
    result.database = { ok: false, info: "Помилка читання таблиць Push у D1" };
  }
  return Response.json(result, { headers: { "Cache-Control": "no-store" } });
}
