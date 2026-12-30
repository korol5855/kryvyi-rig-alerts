import { isAdminRequest } from "../../_auth.js";
import { getEmergencySnapshot, MANUAL_KEY, normalizeManual } from "../../_emergency.js";

const json = (body, status = 200) => Response.json(body, {
  status,
  headers: { "Cache-Control": "no-store, max-age=0", "Pragma": "no-cache" }
});

function sameOrigin(request) {
  const origin = request.headers.get("Origin");
  if (!origin) return true;
  try { return new URL(origin).host === new URL(request.url).host; }
  catch { return false; }
}

export async function onRequestGet({ request, env }) {
  if (!await isAdminRequest(request, env)) return json({ error: "admin_auth_required" }, 401);
  try {
    const forceRefresh = new URL(request.url).searchParams.get("refresh") === "1";
    const snapshot = await getEmergencySnapshot(env, { forceRefresh });
    return json({
      automatic: snapshot.automatic,
      manual: snapshot.manual,
      effective: snapshot.effective,
      storageReady: !!env.SITE_SETTINGS
    });
  } catch {
    return json({ error: "emergency_status_read_failed" }, 500);
  }
}

export async function onRequestPut({ request, env }) {
  if (!await isAdminRequest(request, env)) return json({ error: "admin_auth_required" }, 401);
  if (!sameOrigin(request)) return json({ error: "origin_not_allowed" }, 403);
  if (!env.SITE_SETTINGS || typeof env.SITE_SETTINGS.put !== "function") {
    return json({ error: "SITE_SETTINGS_binding_missing" }, 503);
  }
  const length = Number(request.headers.get("Content-Length") || 0);
  if (length > 6000) return json({ error: "payload_too_large" }, 413);
  try {
    const raw = await request.text();
    if (raw.length > 6000) return json({ error: "payload_too_large" }, 413);
    const input = JSON.parse(raw);
    const manual = normalizeManual(input);
    if (manual) await env.SITE_SETTINGS.put(MANUAL_KEY, JSON.stringify(manual));
    else if (typeof env.SITE_SETTINGS.delete === "function") await env.SITE_SETTINGS.delete(MANUAL_KEY);
    const snapshot = await getEmergencySnapshot(env);
    return json({
      ok: true,
      automatic: snapshot.automatic,
      manual: snapshot.manual,
      effective: snapshot.effective
    });
  } catch (error) {
    const invalid = ["invalid_manual_settings", "invalid_source_url"].includes(error?.message);
    return json({ error: invalid ? error.message : "emergency_status_write_failed" }, invalid ? 400 : 500);
  }
}
