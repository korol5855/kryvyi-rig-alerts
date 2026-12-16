import { isAdminRequest } from "./_auth.js";

export async function onRequest({ request, env, next }) {
  const url = new URL(request.url);
  if (url.hostname === "kryvyi-rig-alerts.pages.dev") {
    url.hostname = "svitlo.krrigalerts.pp.ua";
    return Response.redirect(url, 301);
  }
  const protectedStudio = url.pathname === "/export-studio.html";
  const protectedGithubApi = url.pathname.startsWith("/api/github/");
  if (!protectedStudio && !protectedGithubApi) return next();

  if (await isAdminRequest(request, env)) return next();

  if (protectedGithubApi) {
    return Response.json({ error: "admin_auth_required" }, {
      status: 401,
      headers: { "Cache-Control": "no-store" }
    });
  }
  return Response.redirect(new URL("/admin/", url), 302);
}
