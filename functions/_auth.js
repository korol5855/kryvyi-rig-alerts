const COOKIE_NAME = "__Host-krr_admin";
const SESSION_SECONDS = 8 * 60 * 60;
const REMEMBER_SECONDS = 365 * 24 * 60 * 60;
const encoder = new TextEncoder();

function toBase64Url(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function fromBase64Url(value) {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(normalized + "=".repeat((4 - normalized.length % 4) % 4));
  return Uint8Array.from(binary, (char) => char.charCodeAt(0));
}

function constantTimeEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string" || left.length !== right.length) return false;
  let mismatch = 0;
  for (let i = 0; i < left.length; i++) mismatch |= left.charCodeAt(i) ^ right.charCodeAt(i);
  return mismatch === 0;
}

async function signature(value, secret) {
  const key = await crypto.subtle.importKey(
    "raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  return toBase64Url(new Uint8Array(await crypto.subtle.sign("HMAC", key, encoder.encode(value))));
}

export function cookieOptions(maxAge = SESSION_SECONDS) {
  return COOKIE_NAME + "=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=" + maxAge;
}

export async function createAdminCookie(env, remember = false) {
  const lifetime = remember ? REMEMBER_SECONDS : SESSION_SECONDS;
  if (!env.ADMIN_SESSION_SECRET || env.ADMIN_SESSION_SECRET.length < 32) {
    throw new Error("ADMIN_SESSION_SECRET must contain at least 32 characters");
  }
  const payload = toBase64Url(encoder.encode(JSON.stringify({
    role: "admin",
    exp: Math.floor(Date.now() / 1000) + lifetime
  })));
  const signed = payload + "." + await signature(payload, env.ADMIN_SESSION_SECRET);
  return COOKIE_NAME + "=" + signed + "; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=" + lifetime;
}

export async function isAdminRequest(request, env) {
  if (!env.ADMIN_SESSION_SECRET || env.ADMIN_SESSION_SECRET.length < 32) return false;
  const cookieHeader = request.headers.get("Cookie") || "";
  const pair = cookieHeader.split(";").map((part) => part.trim()).find((part) => part.startsWith(COOKIE_NAME + "="));
  if (!pair) return false;
  const token = pair.slice(COOKIE_NAME.length + 1);
  const dot = token.lastIndexOf(".");
  if (dot <= 0) return false;
  const payload = token.slice(0, dot);
  const supplied = token.slice(dot + 1);
  try {
    const expected = await signature(payload, env.ADMIN_SESSION_SECRET);
    if (!constantTimeEqual(supplied, expected)) return false;
    const data = JSON.parse(new TextDecoder().decode(fromBase64Url(payload)));
    return data.role === "admin" && Number.isInteger(data.exp) && data.exp > Math.floor(Date.now() / 1000);
  } catch {
    return false;
  }
}

export { constantTimeEqual };
