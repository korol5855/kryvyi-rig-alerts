const ID_RE = /^[a-f0-9-]{36}$/i;
const VISITOR_PREFIX = "aud:v:";
const ONLINE_PREFIX = "aud:o:";
const ONLINE_TTL_SECONDS = 180;

async function countKeys(namespace, prefix) {
  let count = 0;
  let cursor;
  do {
    const page = await namespace.list({ prefix, limit: 1000, ...(cursor ? { cursor } : {}) });
    count += page.keys.length;
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return count;
}

export async function onRequestPost({ request, env }) {
  if (!env.PUSH_SUBSCRIPTIONS) {
    return Response.json({ error: "audience_storage_not_configured" }, { status: 503 });
  }

  try {
    const body = await request.json();
    const id = typeof body.id === "string" ? body.id : "";
    if (!ID_RE.test(id)) {
      return Response.json({ error: "invalid_visitor_id" }, { status: 400 });
    }

    const now = new Date().toISOString();
    await Promise.all([
      env.PUSH_SUBSCRIPTIONS.put(VISITOR_PREFIX + id, "1"),
      env.PUSH_SUBSCRIPTIONS.put(ONLINE_PREFIX + id, now, {
        expirationTtl: ONLINE_TTL_SECONDS
      })
    ]);

    return Response.json({ ok: true }, {
      headers: { "Cache-Control": "no-store" }
    });
  } catch {
    return Response.json({ error: "audience_heartbeat_failed" }, { status: 500 });
  }
}

export async function onRequestGet({ env }) {
  if (!env.PUSH_SUBSCRIPTIONS) {
    return Response.json({ error: "audience_storage_not_configured" }, { status: 503 });
  }

  try {
    const [total, online] = await Promise.all([
      countKeys(env.PUSH_SUBSCRIPTIONS, VISITOR_PREFIX),
      countKeys(env.PUSH_SUBSCRIPTIONS, ONLINE_PREFIX)
    ]);

    return Response.json({ total, online }, {
      headers: {
        "Cache-Control": "no-store, no-cache, must-revalidate",
        "CDN-Cache-Control": "no-store"
      }
    });
  } catch {
    return Response.json({ error: "audience_stats_unavailable" }, { status: 500 });
  }
}
