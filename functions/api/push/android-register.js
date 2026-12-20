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
      "CREATE TABLE IF NOT EXISTS android_push_tokens (" +
      "token TEXT PRIMARY KEY NOT NULL, groups_json TEXT NOT NULL, updated_at TEXT NOT NULL, " +
      "install_id TEXT, notifications_enabled INTEGER NOT NULL DEFAULT 1, " +
      "notification_permission INTEGER NOT NULL DEFAULT 1, app_version TEXT NOT NULL DEFAULT '')"
    ).run();
    const columns = await env.PUSH_DB.prepare("PRAGMA table_info(android_push_tokens)").all();
    const existingColumns = new Set((columns.results || []).map((column) => column.name));
    for (const [name, definition] of [
      ["install_id", "TEXT"],
      ["notifications_enabled", "INTEGER NOT NULL DEFAULT 1"],
      ["notification_permission", "INTEGER NOT NULL DEFAULT 1"],
      ["app_version", "TEXT NOT NULL DEFAULT ''"]
    ]) {
      if (!existingColumns.has(name)) {
        await env.PUSH_DB.prepare("ALTER TABLE android_push_tokens ADD COLUMN " + name + " " + definition).run();
      }
    }
    await env.PUSH_DB.prepare(
      "CREATE INDEX IF NOT EXISTS idx_android_push_install_id ON android_push_tokens(install_id)"
    ).run();
    const existing = await env.PUSH_DB.prepare(
      "SELECT groups_json, install_id FROM android_push_tokens WHERE token = ?1"
    ).bind(token).first();
    const selectedGroups = groups.length ? groups : (() => {
      try { return JSON.parse(existing?.groups_json || "[]"); } catch { return []; }
    })();
    if (!Array.isArray(selectedGroups) || !selectedGroups.length || selectedGroups.length > 2 ||
        selectedGroups.some((group) => !GROUP_RE.test(group))) {
      return Response.json({ error: "invalid_registration" }, { status: 400 });
    }
    const installId = typeof body.install_id === "string" && /^[a-f0-9-]{36}$/i.test(body.install_id)
      ? body.install_id : (existing?.install_id || null);
    const notificationsEnabled = body.enabled === false ? 0 : 1;
    const notificationPermission = body.notification_permission === false ? 0 : 1;
    const appVersion = typeof body.app_version === "string" ? body.app_version.slice(0, 32) : "";
    if (installId) {
      await env.PUSH_DB.prepare(
        "DELETE FROM android_push_tokens WHERE install_id = ?1 AND token != ?2"
      ).bind(installId, token).run();
    }
    await env.PUSH_DB.prepare(
      "INSERT INTO android_push_tokens " +
      "(token, groups_json, updated_at, install_id, notifications_enabled, notification_permission, app_version) " +
      "VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7) " +
      "ON CONFLICT(token) DO UPDATE SET groups_json = excluded.groups_json, updated_at = excluded.updated_at, " +
      "install_id = COALESCE(excluded.install_id, android_push_tokens.install_id), " +
      "notifications_enabled = excluded.notifications_enabled, " +
      "notification_permission = excluded.notification_permission, app_version = excluded.app_version"
    ).bind(
      token, JSON.stringify(selectedGroups), new Date().toISOString(), installId,
      notificationsEnabled, notificationPermission, appVersion
    ).run();
    return Response.json({ ok: true }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error("Android push registration failed:", String(error));
    return Response.json({ error: "registration_failed" }, { status: 500 });
  }
}
