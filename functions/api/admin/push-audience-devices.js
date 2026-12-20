import { isAdminRequest } from "../../_auth.js";
import { ensurePushStorageReady } from "../../_push-storage.js";

export async function onRequestGet({ request, env }) {
  if (!(await isAdminRequest(request, env))) {
    return Response.json({ error: "unauthorized" }, { status: 401, headers: { "Cache-Control": "no-store" } });
  }
  if (!env.PUSH_DB) return Response.json({ error: "push_storage_not_configured" }, { status: 503 });

  try {
    await ensurePushStorageReady(env);
    const digest = await crypto.subtle.digest(
      "SHA-256", new TextEncoder().encode("KR Alerts Android install campaign v1")
    );
    const campaignHash = Array.from(new Uint8Array(digest))
      .map((byte) => byte.toString(16).padStart(2, "0")).join("");
    const prefix = "sent:install_campaign:" + campaignHash + ":";
    const [subscriptions, markers] = await Promise.all([
      env.PUSH_DB.prepare(
        "SELECT id, group_id, subscription_json, created_at, platform " +
        "FROM push_subscriptions ORDER BY created_at DESC LIMIT 500"
      ).all(),
      env.PUSH_DB.prepare(
        "SELECT marker FROM push_notification_sends WHERE substr(marker, 1, ?1) = ?2"
      ).bind(prefix.length, prefix).all()
    ]);

    const sentIds = new Set((markers.results || []).map((row) => row.marker.slice(prefix.length)));
    const devices = await Promise.all((subscriptions.results || []).map(async (row) => {
      let endpointHost = "невідомо";
      let fingerprint = "—";
      try {
        const subscription = JSON.parse(row.subscription_json || "{}");
        const endpoint = typeof subscription.endpoint === "string" ? subscription.endpoint : "";
        if (endpoint) {
          endpointHost = new URL(endpoint).hostname;
          const endpointDigest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(endpoint));
          fingerprint = Array.from(new Uint8Array(endpointDigest)).slice(0, 6)
            .map((byte) => byte.toString(16).padStart(2, "0")).join("");
        }
      } catch {}
      return {
        group: String(row.group_id || "—"),
        platform: String(row.platform || "unknown"),
        registered_at: String(row.created_at || ""),
        endpoint_host: endpointHost,
        fingerprint,
        campaign_accepted: sentIds.has(String(row.id))
      };
    }));

    return Response.json({
      devices,
      total: devices.length,
      truncated: devices.length === 500,
      checked_at: new Date().toISOString()
    }, { headers: { "Cache-Control": "no-store", "Pragma": "no-cache" } });
  } catch (error) {
    console.error("Push audience device diagnostics failed:", String(error));
    return Response.json({ error: "push_audience_devices_failed" }, { status: 500 });
  }
}
