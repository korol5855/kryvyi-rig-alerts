import { isAdminRequest } from "../../_auth.js";

const OWNER = "korol5855";
const REPOSITORY = "kryvyi-rig-alerts";
const EVENT_TYPE = "emergency-manual";
const COMMAND_KEY = "emergency_manual_command_v1";

function json(body, status = 200) {
  return Response.json(body, {
    status,
    headers: { "Cache-Control": "no-store", "Pragma": "no-cache" }
  });
}

export async function onRequestPost({ request, env }) {
  if (!(await isAdminRequest(request, env))) {
    return json({ error: "unauthorized" }, 401);
  }

  const origin = request.headers.get("Origin");
  if (origin) {
    try {
      if (new URL(origin).host !== new URL(request.url).host) {
        return json({ error: "origin_not_allowed" }, 403);
      }
    } catch {
      return json({ error: "origin_not_allowed" }, 403);
    }
  }

  if (!env.PUSH_DB || !env.PUSH_NOTIFY_SECRET) {
    return json({
      error: "emergency_queue_not_configured",
      message: "Сховище ручних команд екстреного статусу не налаштоване."
    }, 503);
  }

  let input;
  try {
    const raw = await request.text();
    if (raw.length > 1024) return json({ error: "payload_too_large" }, 413);
    input = JSON.parse(raw);
  } catch {
    return json({ error: "invalid_json" }, 400);
  }

  const action = input?.action;
  if (action !== "activate" && action !== "deactivate") {
    return json({ error: "invalid_action" }, 400);
  }

  const requestedAt = new Date().toISOString();
  const requestId = crypto.randomUUID();
  const command = JSON.stringify({
    action,
    requested_at: requestedAt,
    request_id: requestId
  });

  try {
    await env.PUSH_DB.prepare(
      "INSERT INTO push_meta (key, value) VALUES (?1, ?2) " +
      "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
    ).bind(COMMAND_KEY, command).run();
  } catch (error) {
    console.error("Failed to queue manual emergency command:", String(error));
    return json({ error: "emergency_queue_write_failed" }, 500);
  }

  // Try to wake the schedule workflow immediately. The durable D1 command
  // remains queued if this fast-path dispatch is unavailable or superseded.
  let dispatched = false;
  let dispatchWarning = "";
  const token = typeof env.GITHUB_API_TOKEN === "string" ? env.GITHUB_API_TOKEN.trim() : "";
  if (token && token.length <= 500 && !/[\r\n]/.test(token)) {
    try {
      const upstream = await fetch(
        `https://api.github.com/repos/${OWNER}/${REPOSITORY}/dispatches`,
        {
          method: "POST",
          headers: {
            Accept: "application/vnd.github+json",
            Authorization: "Bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "Kryvyi-Rih-Alerts-Admin",
            "X-GitHub-Api-Version": "2022-11-28"
          },
          body: JSON.stringify({
            event_type: EVENT_TYPE,
            client_payload: { request_id: requestId }
          })
        }
      );
      dispatched = upstream.status === 204;
      if (!dispatched) {
        dispatchWarning = "Швидкий запуск недоступний; команда залишилася в черзі.";
        console.warn("Manual emergency fast-path dispatch failed:", upstream.status, (await upstream.text()).slice(0, 300));
      }
    } catch (error) {
      dispatchWarning = "Команда збережена й буде підхоплена автоматичною перевіркою.";
      console.warn("Manual emergency fast-path dispatch unavailable:", String(error));
    }
  } else {
    dispatchWarning = "Команда збережена й буде підхоплена автоматичною перевіркою.";
  }

  return json({
    ok: true,
    queued: true,
    dispatched,
    action,
    requestedAt,
    requestId,
    message: dispatchWarning
  }, 202);
}
