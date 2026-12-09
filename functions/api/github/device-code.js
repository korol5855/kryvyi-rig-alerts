export async function onRequestPost({ request }) {
  try {
    const body = await request.json();
    const clientId = typeof body.client_id === "string" ? body.client_id.trim() : "";
    const scope = typeof body.scope === "string" ? body.scope : "public_repo";
    if (!clientId || clientId.length > 128) {
      return Response.json({ error: "invalid_client_id", error_description: "Client ID is required." }, { status: 400 });
    }
    const upstream = await fetch("https://github.com/login/device/code", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ client_id: clientId, scope })
    });
    const data = await upstream.json();
    return Response.json(data, { status: upstream.status, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    return Response.json({ error: "proxy_error", error_description: error instanceof Error ? error.message : "Unable to contact GitHub." }, { status: 502 });
  }
}
