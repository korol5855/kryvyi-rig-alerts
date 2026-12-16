import { isAdminRequest } from "../../_auth.js";

const REPO_PATH = "/repos/korol5855/kryvyi-rig-alerts";

function allowed(path, method) {
  if (path === REPO_PATH && method === "GET") return true;
  const contents = new URL("https://api.github.com" + path);
  if (
    contents.pathname === REPO_PATH + "/contents/export-settings.json" &&
    (method === "GET" || method === "PUT") &&
    [...contents.searchParams.keys()].every((key) => key === "ref" || key === "t") &&
    (!contents.searchParams.has("ref") || contents.searchParams.get("ref") === "main")
  ) return true;
  if (
    contents.pathname === REPO_PATH + "/actions/workflows/update-schedule.yml/dispatches" &&
    method === "POST" &&
    !contents.search
  ) return true;
  return false;
}

export async function onRequestPost({ request, env }) {
  if (!(await isAdminRequest(request, env))) {
    return Response.json({ message: "admin_auth_required" }, {
      status: 401,
      headers: { "Cache-Control": "no-store" }
    });
  }

  try {
    const raw = await request.text();
    if (raw.length > 8_000_000) {
      return Response.json({ message: "request_too_large" }, { status: 413 });
    }
    const input = JSON.parse(raw);
    const path = typeof input.path === "string" ? input.path : "";
    const method = typeof input.method === "string" ? input.method.toUpperCase() : "GET";
    const token = typeof env.GITHUB_API_TOKEN === "string" ? env.GITHUB_API_TOKEN.trim() : "";

    if (!token || token.length > 500 || /[\\r\\n]/.test(token)) {
      return Response.json({ message: "github_server_token_not_configured" }, {
        status: 503,
        headers: { "Cache-Control": "no-store" }
      });
    }

    if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\") || !allowed(path, method)) {
      return Response.json({ message: "github_endpoint_not_allowed" }, { status: 403 });
    }

    const headers = {
      Accept: "application/vnd.github+json",
      Authorization: "Bearer " + token,
      "X-GitHub-Api-Version": "2022-11-28"
    };
    let body;
    if (method !== "GET") {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(input.body ?? {});
    }

    const upstream = await fetch("https://api.github.com" + path, {
      method,
      headers,
      body
    });
    const responseHeaders = new Headers({
      "Cache-Control": "no-store",
      "Pragma": "no-cache"
    });
    const contentType = upstream.headers.get("Content-Type");
    if (contentType) responseHeaders.set("Content-Type", contentType);
    return new Response(upstream.body, {
      status: upstream.status,
      headers: responseHeaders
    });
  } catch (error) {
    return Response.json({
      message: error instanceof Error ? error.message : "GitHub proxy request failed"
    }, { status: 502, headers: { "Cache-Control": "no-store" } });
  }
}
