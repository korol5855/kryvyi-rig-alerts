import { constantTimeEqual } from "../../_auth.js";

const COMMAND_KEY = "emergency_manual_command_v1";

function json(body, status = 200) {
  return Response.json(body, {
    status,
    headers: { "Cache-Control": "no-store", "Pragma": "no-cache" }
  });
}

function authorized(request, env) {
  const secret = typeof env.PUSH_NOTIFY_SECRET === "string" ? env.PUSH_NOTIFY_SECRET : "";
  const supplied = request.headers.get("Authorization") || "";
  return Boolean(secret) && constantTimeEqual(supplied, "Bearer " + secret);
}

async function readCommand(env) {
  if (!env.PUSH_DB) throw new Error("push_d1_binding_missing");
  const row = await env.PUSH_DB.prepare(
    "SELECT value FROM push_meta WHERE key = ?1"
  ).bind(COMMAND_KEY).first();
  if (!row?.value) return null;

  let command;
  try {
    command = JSON.parse(row.value);
  } catch {
    throw new Error("queued_emergency_command_is_invalid");
  }
  if (!command || !["activate", "deactivate"].includes(command.action) ||
      typeof command.requested_at !== "string" ||
      typeof command.request_id !== "string" || !command.request_id) {
    throw new Error("queued_emergency_command_is_invalid");
  }
  return command;
}

export async function onRequestGet({ request, env }) {
  if (!authorized(request, env)) return json({ error: "unauthorized" }, 401);
  try {
    const command = await readCommand(env);
    return json(command ? { pending: true, command } : { pending: false });
  } catch (error) {
    console.error("Unable to read queued emergency command:", String(error));
    return json({ error: "emergency_queue_read_failed" }, 500);
  }
}

export async function onRequestPost({ request, env }) {
  if (!authorized(request, env)) return json({ error: "unauthorized" }, 401);
  if (!env.PUSH_DB) return json({ error: "push_d1_binding_missing" }, 503);

  let input;
  try {
    const raw = await request.text();
    if (raw.length > 1024) return json({ error: "payload_too_large" }, 413);
    input = JSON.parse(raw);
  } catch {
    return json({ error: "invalid_json" }, 400);
  }

  const requestId = typeof input?.request_id === "string" ? input.request_id : "";
  if (!requestId) return json({ error: "request_id_required" }, 400);

  try {
    const row = await env.PUSH_DB.prepare(
      "SELECT value FROM push_meta WHERE key = ?1"
    ).bind(COMMAND_KEY).first();
    if (!row?.value) return json({ ok: true, acknowledged: false, reason: "already_empty" });

    let command;
    try { command = JSON.parse(row.value); } catch {}
    if (!command || command.request_id !== requestId) {
      return json({ ok: true, acknowledged: false, reason: "newer_command_is_queued" });
    }

    const result = await env.PUSH_DB.prepare(
      "DELETE FROM push_meta WHERE key = ?1 AND value = ?2"
    ).bind(COMMAND_KEY, row.value).run();

    return json({
      ok: true,
      acknowledged: Number(result.meta?.changes || 0) === 1
    });
  } catch (error) {
    console.error("Unable to acknowledge queued emergency command:", String(error));
    return json({ error: "emergency_queue_ack_failed" }, 500);
  }
}
