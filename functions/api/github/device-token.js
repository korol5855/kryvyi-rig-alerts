export async function onRequestPost({ request }) {
  try {
    const body = await request.json();
    const clientId = typeof body.client_id === "string" ? body.client_id.trim() : "";
    const deviceCode = typeof body.device_code === "string" ? body.device_code.trim() : "";
    if (!clientId || !deviceCode) {
      return Response.json({ error: "invalid_request", error_description: "Client ID and device code are required." }, { status: 400 });
    }
    const upstream = await fetch("https://github.com/login/oauth/access_token", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        client_id: clientId,
        device_code: deviceCode,
        grant_type: "urn:ietf:params:oauth:grant-type:device_code"
      })
    });
    const data = await upstream.json();
    return Response.json(data, { status: upstream.status, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    return Response.json({ error: "proxy_error", error_description: error instanceof Error ? error.message : "Unable to contact GitHub." }, { status: 502 });
  }
}
