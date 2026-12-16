import { cookieOptions } from "../../_auth.js";

export async function onRequestPost() {
  return Response.json({ ok: true }, {
    headers: { "Set-Cookie": cookieOptions(0), "Cache-Control": "no-store" }
  });
}
