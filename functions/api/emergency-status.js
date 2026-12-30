import { getEmergencySnapshot } from "../_emergency.js";

export async function onRequestGet({ env }) {
  try {
    const snapshot = await getEmergencySnapshot(env);
    return Response.json({
      active: snapshot.effective.active,
      title: snapshot.effective.title,
      message: snapshot.effective.message,
      sourceUrl: snapshot.effective.sourceUrl,
      source: snapshot.effective.source,
      scopeLabel: snapshot.effective.scopeLabel,
      mode: snapshot.effective.mode,
      updatedAt: snapshot.effective.updatedAt,
      checkedAt: snapshot.effective.checkedAt
    }, {
      headers: {
        "Cache-Control": "no-store, max-age=0",
        "Pragma": "no-cache",
        "X-Content-Type-Options": "nosniff"
      }
    });
  } catch {
    return Response.json({ active: false, status: "unknown" }, {
      headers: { "Cache-Control": "no-store, max-age=0" }
    });
  }
}
