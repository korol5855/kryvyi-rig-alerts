const GROUP_RE = /^(?:[1-9]|1[0-8])\.1$/;

async function migratePrefix(env, prefix, makeStatement) {
  let cursor;
  do {
    const page = await env.PUSH_SUBSCRIPTIONS.list({ prefix, cursor, limit: 1000 });
    const statements = [];
    for (let index = 0; index < page.keys.length; index += 25) {
      const keys = page.keys.slice(index, index + 25);
      const values = await Promise.all(keys.map(async (key) => ({
        key: key.name,
        value: prefix === "sub:" ? await env.PUSH_SUBSCRIPTIONS.get(key.name) : "1"
      })));
      for (const item of values) {
        if (!item.value) continue;
        const statement = makeStatement(item.key, item.value);
        if (statement) statements.push(statement);
      }
    }
    for (let index = 0; index < statements.length; index += 50) {
      await env.PUSH_DB.batch(statements.slice(index, index + 50));
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
}

export async function ensurePushStorageReady(env) {
  if (!env.PUSH_DB) throw new Error("push_d1_binding_missing");

  const state = await env.PUSH_DB.prepare(
    "SELECT value FROM push_meta WHERE key = ?1"
  ).bind("kv_migration_v1").first();

  if (state?.value !== "done") {
    const today = new Date().toISOString().slice(0, 10);
    const attemptState = await env.PUSH_DB.prepare(
      "SELECT value FROM push_meta WHERE key = ?1"
    ).bind("kv_migration_attempt_day").first();

    // KV list quota may be exhausted. Retry migration at most once per UTC day,
    // and never let a legacy-KV migration failure block new D1 subscriptions.
    if (attemptState?.value !== today) {
      await env.PUSH_DB.prepare(
        "INSERT INTO push_meta (key, value) VALUES (?1, ?2) ON CONFLICT(key) DO UPDATE SET value = excluded.value"
      ).bind("kv_migration_attempt_day", today).run();

      if (env.PUSH_SUBSCRIPTIONS) {
        try {
          await migratePrefix(env, "sub:", (key, value) => {
            try {
              const record = JSON.parse(value);
              if (!record || typeof record.id !== "string" ||
                  !GROUP_RE.test(record.group) || !record.subscription ||
                  typeof record.subscription.endpoint !== "string" ||
                  typeof record.subscription.keys?.p256dh !== "string" ||
                  typeof record.subscription.keys?.auth !== "string") return null;

              return env.PUSH_DB.prepare(
                "INSERT OR IGNORE INTO push_subscriptions (id, group_id, subscription_json, created_at) VALUES (?1, ?2, ?3, ?4)"
              ).bind(
                record.id,
                record.group,
                JSON.stringify(record.subscription),
                typeof record.createdAt === "string" ? record.createdAt : new Date().toISOString()
              );
            } catch {
              return null;
            }
          });

          await migratePrefix(env, "sent:", (key) => env.PUSH_DB.prepare(
            "INSERT OR IGNORE INTO push_notification_sends (marker, sent_at) VALUES (?1, ?2)"
          ).bind(key, new Date().toISOString()));

          await env.PUSH_DB.prepare(
            "INSERT INTO push_meta (key, value) VALUES (?1, ?2) ON CONFLICT(key) DO UPDATE SET value = excluded.value"
          ).bind("kv_migration_v1", "done").run();
        } catch (error) {
          console.warn("Legacy KV migration deferred; D1 remains available:", String(error));
        }
      } else {
        console.warn("Legacy KV binding unavailable; D1 remains available.");
      }
    }
  }

  const today = new Date().toISOString().slice(0, 10);
  const cleanupState = await env.PUSH_DB.prepare(
    "SELECT value FROM push_meta WHERE key = ?1"
  ).bind("sent_cleanup_day").first();

  if (cleanupState?.value !== today) {
    await env.PUSH_DB.prepare(
      "DELETE FROM push_notification_sends WHERE marker IN (" +
      "SELECT marker FROM push_notification_sends " +
      "WHERE sent_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-45 days') LIMIT 10000)"
    ).run();

    await env.PUSH_DB.prepare(
      "INSERT INTO push_meta (key, value) VALUES (?1, ?2) ON CONFLICT(key) DO UPDATE SET value = excluded.value"
    ).bind("sent_cleanup_day", today).run();
  }
}
