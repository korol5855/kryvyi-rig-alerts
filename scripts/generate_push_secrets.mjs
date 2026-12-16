#!/usr/bin/env node
import { randomBytes } from "node:crypto";

const pair = await crypto.subtle.generateKey(
  { name: "ECDSA", namedCurve: "P-256" },
  true,
  ["sign", "verify"]
);
const privateJwk = await crypto.subtle.exportKey("jwk", pair.privateKey);
const publicRaw = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
const publicKey = Buffer.from(publicRaw).toString("base64url");
const notifySecret = randomBytes(32).toString("base64url");

console.log("VAPID_PUBLIC_KEY=" + publicKey);
console.log("VAPID_PRIVATE_KEY=" + privateJwk.d);
console.log("PUSH_NOTIFY_SECRET=" + notifySecret);
console.log("");
console.log("Keep VAPID_PRIVATE_KEY and PUSH_NOTIFY_SECRET private. Do not commit them.");
