const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function json(data, status = 200) {
  return Response.json(data, {
    status,
    headers: { "Cache-Control": "no-store" }
  });
}

async function getCount(db) {
  const row = await db.prepare(
    "SELECT value FROM push_meta WHERE key = ?1"
  ).bind("site_unique_visitors").first();
  const count = Number.parseInt(row?.value ?? "0", 10);
  return Number.isSafeInteger(count) && count >= 0 ? count : 0;
}

export async function onRequestGet({ env }) {
  if (!env.PUSH_DB) return json({ error: "storage_not_configured" }, 503);
  try {
    return json({ count: await getCount(env.PUSH_DB) });
  } catch (error) {
    console.error("Unique visitor count read failed:", error);
    return json({ error: "counter_unavailable" }, 503);
  }
}

export async function onRequestPost({ request, env }) {
  if (!env.PUSH_DB) return json({ error: "storage_not_configured" }, 503);

  try {
    const body = await request.json();
    const id = typeof body?.id === "string" ? body.id : "";
    if (!UUID_RE.test(id)) return json({ error: "invalid_visitor_id" }, 400);

    // The D1 trigger increments the aggregate only when this ID is inserted
    // for the first time. Repeated visits do not create extra writes.
    await env.PUSH_DB.prepare(
      "INSERT OR IGNORE INTO site_visitors (visitor_id, first_seen) VALUES (?1, ?2)"
    ).bind(id.toLowerCase(), new Date().toISOString()).run();

    return json({ ok: true, count: await getCount(env.PUSH_DB) });
  } catch (error) {
    console.error("Unique visitor registration failed:", error);
    return json({ error: "counter_unavailable" }, 503);
  }
}
