export async function onRequestGet({ env }) {
  if (!env.PUSH_DB) {
    return Response.json({ error: "push_storage_not_configured" }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  try {
    const browser = await env.PUSH_DB.prepare(
      "SELECT COUNT(DISTINCT subscription_json) AS count FROM push_subscriptions"
    ).first();
    const android = await env.PUSH_DB.prepare(
      "SELECT COUNT(*) AS count FROM android_push_tokens WHERE notifications_enabled = 1 AND notification_permission = 1"
    ).first();
    const browserCount = Number(browser?.count || 0);
    const androidCount = Number(android?.count || 0);
    return Response.json({
      count: browserCount + androidCount,
      browser: browserCount,
      android: androidCount
    }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error("Active push audience count failed:", String(error));
    return Response.json({ error: "counter_unavailable" }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
}
