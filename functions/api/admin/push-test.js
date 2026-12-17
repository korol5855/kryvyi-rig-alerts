import { isAdminRequest } from "../../_auth.js";
import { sendTestPush } from "../push/notify.js";

export async function onRequestPost({ request, env }) {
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
  if (!(await isAdminRequest(request, env))) {
    return Response.json({ error: "unauthorized" }, { status: 401, headers: { "Cache-Control": "no-store" } });
  }
  if (!env.PUSH_DB || !env.VAPID_PUBLIC_KEY || !env.VAPID_PRIVATE_KEY) {
    return Response.json({ error: "push_not_configured" }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
  try {
    const result = await sendTestPush(env, "8.1");
    if (!result.subscriptions) {
      return Response.json({ ok: false, error: "no_subscriptions", ...result }, { status: 404, headers: { "Cache-Control": "no-store" } });
    }
    return Response.json({ ok: true, ...result }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error("Admin push test failed:", error);
    return Response.json({ error: "push_test_failed" }, { status: 500, headers: { "Cache-Control": "no-store" } });
  }
}
