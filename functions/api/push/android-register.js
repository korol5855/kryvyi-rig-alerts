const GROUP_RE = /^(?:[1-9]|1[0-8])\.1$/;

export async function onRequestPost({ request, env }) {
  if (!env.PUSH_DB) return Response.json({ error: "push_storage_not_configured" }, { status: 503 });
  try {
    const body = await request.json();
    const token = typeof body.token === "string" ? body.token.trim() : "";
    const groups = Array.isArray(body.groups)
      ? [...new Set(body.groups.filter((group) => typeof group === "string" && GROUP_RE.test(group)))]
      : [];
    if (token.length < 100 || token.length > 4096) {
      return Response.json({ error: "invalid_registration" }, { status: 400 });
    }
    await env.PUSH_DB.prepare(
      "CREATE TABLE IF NOT EXISTS android_push_tokens (token TEXT PRIMARY KEY NOT NULL, groups_json TEXT NOT NULL, updated_at TEXT NOT NULL)"
    ).run();
    if (body.enabled === false) {
      await env.PUSH_DB.prepare("DELETE FROM android_push_tokens WHERE token = ?1").bind(token).run();
      return Response.json({ ok: true, enabled: false }, { headers: { "Cache-Control": "no-store" } });
    }
    if (!groups.length || groups.length > 2) {
      return Response.json({ error: "invalid_registration" }, { status: 400 });
    }
    await env.PUSH_DB.prepare(
      "INSERT INTO android_push_tokens (token, groups_json, updated_at) VALUES (?1, ?2, ?3) " +
      "ON CONFLICT(token) DO UPDATE SET groups_json = excluded.groups_json, updated_at = excluded.updated_at"
    ).bind(token, JSON.stringify(groups), new Date().toISOString()).run();
    return Response.json({ ok: true }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error("Android push registration failed:", String(error));
    return Response.json({ error: "registration_failed" }, { status: 500 });
  }
}
