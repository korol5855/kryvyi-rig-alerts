const PREFIX = "address_point_v1:";
const GROUP_RE = /^(?:[1-9]|1[0-8])\.1$/;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function json(data, status = 200) {
  return Response.json(data, {
    status,
    headers: { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" }
  });
}

function cleanTown(value) {
  return typeof value === "string" ? value.trim().replace(/[<>\u0000-\u001f]/g, "").slice(0, 100) : "";
}

function parseRecord(key, value) {
  if (!key.startsWith(PREFIX)) return null;
  try {
    const row = JSON.parse(value);
    if (!row || !UUID_RE.test(row.id) || !GROUP_RE.test(row.group) ||
        typeof row.town !== "string" || !Number.isFinite(row.lat) ||
        !Number.isFinite(row.lon)) return null;
    return {
      id: row.id,
      group: row.group,
      town: cleanTown(row.town),
      lat: row.lat,
      lon: row.lon,
      updatedAt: typeof row.updatedAt === "string" ? row.updatedAt : ""
    };
  } catch {
    return null;
  }
}

export async function onRequestGet({ env }) {
  if (!env.PUSH_DB) return json({ error: "address_storage_not_configured" }, 503);
  try {
    const result = await env.PUSH_DB.prepare(
      "SELECT key, value FROM push_meta WHERE key LIKE ?1 ORDER BY key LIMIT 5000"
    ).bind(PREFIX + "%").all();
    const points = (result.results || [])
      .map(row => parseRecord(row.key, row.value))
      .filter(Boolean);
    return json({ ok: true, points });
  } catch (error) {
    console.error("Address point list failed:", String(error));
    return json({ error: "address_points_unavailable" }, 503);
  }
}

export async function onRequestPost({ request, env }) {
  if (!env.PUSH_DB) return json({ error: "address_storage_not_configured" }, 503);
  try {
    const body = await request.json();
    const id = typeof body?.id === "string" ? body.id.toLowerCase() : "";
    const group = typeof body?.group === "string" ? body.group : "";
    const town = cleanTown(body?.town);
    const lat = Number(body?.lat);
    const lon = Number(body?.lon);
    if (!UUID_RE.test(id) || !GROUP_RE.test(group) || !town ||
        !Number.isFinite(lat) || !Number.isFinite(lon) ||
        lat < 45 || lat > 53 || lon < 21 || lon > 41) {
      return json({ error: "invalid_address_point" }, 400);
    }

    // Only an anonymous random point ID, settlement center and group are stored.
    // Street and house number never leave the browser.
    const record = {
      id,
      group,
      town,
      lat: Math.round(lat * 10000) / 10000,
      lon: Math.round(lon * 10000) / 10000,
      updatedAt: new Date().toISOString()
    };
    const key = PREFIX + id + ":" + group;
    await env.PUSH_DB.prepare(
      "INSERT INTO push_meta (key, value) VALUES (?1, ?2) " +
      "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
    ).bind(key, JSON.stringify(record)).run();

    return json({ ok: true, point: record });
  } catch (error) {
    console.error("Address point save failed:", String(error));
    return json({ error: "address_point_save_failed" }, 503);
  }
}
