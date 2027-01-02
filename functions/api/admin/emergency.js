import { isAdminRequest } from "../../_auth.js";

const OWNER = "korol5855";
const REPOSITORY = "kryvyi-rig-alerts";
const EVENT_TYPE = "emergency-manual";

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

  const token = typeof env.GITHUB_API_TOKEN === "string" ? env.GITHUB_API_TOKEN.trim() : "";
  if (!token || token.length > 500 || /[\r\n]/.test(token)) {
    return json({
      error: "github_server_token_not_configured",
      message: "Серверний GitHub token не налаштований для ручного керування."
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
          client_payload: {
            action,
            requested_at: requestedAt,
            request_id: requestId
          }
        })
      }
    );

    if (upstream.status !== 204) {
      const detail = await upstream.text();
      let message = detail.slice(0, 500);
      try {
        const parsed = JSON.parse(detail);
        if (typeof parsed.message === "string") message = parsed.message;
      } catch {}
      return json({
        error: "github_dispatch_failed",
        message: "GitHub не прийняв команду.",
        githubStatus: upstream.status,
        detail: message
      }, 502);
    }

    return json({
      ok: true,
      queued: true,
      action,
      requestedAt,
      requestId
    }, 202);
  } catch (error) {
    return json({
      error: "github_dispatch_unavailable",
      message: error instanceof Error ? error.message : "Не вдалося передати команду."
    }, 502);
  }
}
