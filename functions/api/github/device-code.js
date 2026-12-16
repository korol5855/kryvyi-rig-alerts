export async function onRequestPost({ request }) {
  try {
    const body = await request.json();
    const clientId = typeof body.client_id === "string" ? body.client_id.trim() : "";
    const scope = typeof body.scope === "string" ? body.scope : "public_repo";
    if (!clientId || clientId.length > 128) {
      return Response.json({ error: "invalid_client_id", error_description: "Client ID is required." }, { status: 400 });
    }
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    let upstream;
    try {
      upstream = await fetch("https://github.com/login/device/code", {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ client_id: clientId, scope }),
        signal: controller.signal
      });
    } finally {
      clearTimeout(timeout);
    }
    const data = await upstream.json();
    return Response.json(data, { status: upstream.status, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const timedOut = error instanceof Error && error.name === "AbortError";
    return Response.json({
      error: timedOut ? "github_timeout" : "proxy_error",
      error_description: timedOut ? "GitHub не відповів за 12 секунд. Спробуй ще раз." : (error instanceof Error ? error.message : "Unable to contact GitHub.")
    }, { status: timedOut ? 504 : 502, headers: { "Cache-Control": "no-store" } });
  }
}
