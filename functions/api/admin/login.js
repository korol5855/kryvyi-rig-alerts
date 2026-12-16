import { createAdminCookie, constantTimeEqual } from "../../_auth.js";

export async function onRequestPost({ request, env }) {
  if (!env.ADMIN_PASSWORD || !env.ADMIN_SESSION_SECRET || env.ADMIN_SESSION_SECRET.length < 32) {
    return Response.json({ error: "admin_auth_not_configured", diagnostics: { adminPasswordPresent: Boolean(env.ADMIN_PASSWORD), sessionSecretPresent: Boolean(env.ADMIN_SESSION_SECRET), sessionSecretLengthValid: typeof env.ADMIN_SESSION_SECRET === "string" && env.ADMIN_SESSION_SECRET.length >= 32 } }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  const origin = request.headers.get("Origin");
  if (origin) {
    try {
      if (new URL(origin).host !== new URL(request.url).host) {
        return Response.json({ error: "origin_not_allowed" }, { status: 403 });
      }
    } catch {
      return Response.json({ error: "origin_not_allowed" }, { status: 403 });
    }
  }
  try {
    const raw = await request.text();
    if (raw.length > 2048) return Response.json({ error: "invalid_request" }, { status: 400 });
    const body = JSON.parse(raw);
    const password = typeof body.password === "string" ? body.password : "";
    if (!constantTimeEqual(password, env.ADMIN_PASSWORD)) {
      return Response.json({ error: "invalid_credentials" }, { status: 401, headers: { "Cache-Control": "no-store" } });
    }
    const cookie = await createAdminCookie(env);
    return Response.json({ ok: true }, {
      headers: { "Set-Cookie": cookie, "Cache-Control": "no-store", "Pragma": "no-cache" }
    });
  } catch {
    return Response.json({ error: "invalid_request" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
}
