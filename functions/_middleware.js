import { isAdminRequest } from "./_auth.js";

export async function onRequest({ request, env, next }) {
  const url = new URL(request.url);
  const protectedStudio = url.pathname === "/export-studio.html";
  const protectedDiagnostics = url.pathname === "/admin/diagnostics.html";
  const protectedAppearance = url.pathname === "/admin/appearance.html";
  const protectedGithubApi = url.pathname.startsWith("/api/github/");
  if (!protectedStudio && !protectedDiagnostics && !protectedAppearance && !protectedGithubApi) return next();

  if (await isAdminRequest(request, env)) return next();

  if (protectedGithubApi) {
    return Response.json({ error: "admin_auth_required" }, {
      status: 401,
      headers: { "Cache-Control": "no-store" }
    });
  }
  return Response.redirect(new URL("/admin/", url), 302);
}
