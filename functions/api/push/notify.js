import { ensurePushStorageReady } from "../../_push-storage.js";
import { sendAndroidFcm } from "../../_android-fcm.js";

const encoder = new TextEncoder();
const GROUP_RE = /^(?:[1-9]|1[0-8])\.1$/;

function concatBytes(...parts) {
  const size = parts.reduce((sum, part) => sum + part.length, 0);
  const result = new Uint8Array(size);
  let offset = 0;
  for (const part of parts) {
    result.set(part, offset);
    offset += part.length;
  }
  return result;
}

function b64urlToBytes(value) {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized + "=".repeat((4 - normalized.length % 4) % 4);
  const binary = atob(padded);
  return Uint8Array.from(binary, (char) => char.charCodeAt(0));
}

function bytesToB64url(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

async function hmac(keyBytes, data) {
  const key = await crypto.subtle.importKey(
    "raw", keyBytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, data));
}

async function hkdfExpand(prk, info, length) {
  let previous = new Uint8Array(0);
  const output = [];
  let size = 0;
  for (let counter = 1; size < length; counter++) {
    previous = await hmac(prk, concatBytes(previous, info, new Uint8Array([counter])));
    output.push(previous);
    size += previous.length;
  }
  return concatBytes(...output).slice(0, length);
}

async function encryptPayload(subscription, payload) {
  const receiverPublic = b64urlToBytes(subscription.keys.p256dh);
  const authSecret = b64urlToBytes(subscription.keys.auth);
  const receiverKey = await crypto.subtle.importKey(
    "raw", receiverPublic, { name: "ECDH", namedCurve: "P-256" }, false, []
  );
  const ephemeral = await crypto.subtle.generateKey(
    { name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]
  );
  const senderPublic = new Uint8Array(await crypto.subtle.exportKey("raw", ephemeral.publicKey));
  const sharedSecret = new Uint8Array(await crypto.subtle.deriveBits(
    { name: "ECDH", public: receiverKey }, ephemeral.privateKey, 256
  ));

  const authPrk = await hmac(authSecret, sharedSecret);
  const keyInfo = concatBytes(
    encoder.encode("WebPush: info\0"), receiverPublic, senderPublic
  );
  const inputKeyMaterial = await hkdfExpand(authPrk, keyInfo, 32);
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const contentPrk = await hmac(salt, inputKeyMaterial);
  const cek = await hkdfExpand(contentPrk, encoder.encode("Content-Encoding: aes128gcm\0"), 16);
  const nonce = await hkdfExpand(contentPrk, encoder.encode("Content-Encoding: nonce\0"), 12);

  const plain = concatBytes(encoder.encode(JSON.stringify(payload)), new Uint8Array([2]));
  const aesKey = await crypto.subtle.importKey("raw", cek, { name: "AES-GCM" }, false, ["encrypt"]);
  const ciphertext = new Uint8Array(await crypto.subtle.encrypt(
    { name: "AES-GCM", iv: nonce, tagLength: 128 }, aesKey, plain
  ));

  const recordSize = new Uint8Array([0, 0, 16, 0]);
  const keyLength = new Uint8Array([senderPublic.length]);
  return concatBytes(salt, recordSize, keyLength, senderPublic, ciphertext);
}

async function createVapidToken(endpoint, env) {
  const publicBytes = b64urlToBytes(env.VAPID_PUBLIC_KEY);
  if (publicBytes.length !== 65 || !env.VAPID_PRIVATE_KEY) {
    throw new Error("Invalid VAPID key configuration");
  }
  const jwk = {
    kty: "EC",
    crv: "P-256",
    x: bytesToB64url(publicBytes.slice(1, 33)),
    y: bytesToB64url(publicBytes.slice(33, 65)),
    d: env.VAPID_PRIVATE_KEY,
    ext: true,
    key_ops: ["sign"]
  };
  const privateKey = await crypto.subtle.importKey(
    "jwk", jwk, { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]
  );
  const audience = new URL(endpoint).origin;
  const header = bytesToB64url(encoder.encode(JSON.stringify({ typ: "JWT", alg: "ES256" })));
  const claims = bytesToB64url(encoder.encode(JSON.stringify({
    aud: audience,
    exp: Math.floor(Date.now() / 1000) + 12 * 60 * 60,
    sub: "https://svitlo.krrigalerts.pp.ua"
  })));
  const unsigned = header + "." + claims;
  const signature = new Uint8Array(await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" }, privateKey, encoder.encode(unsigned)
  ));
  return unsigned + "." + bytesToB64url(signature);
}

function constantTimeEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string" || left.length !== right.length) return false;
  let mismatch = 0;
  for (let i = 0; i < left.length; i++) mismatch |= left.charCodeAt(i) ^ right.charCodeAt(i);
  return mismatch === 0;
}

async function sendOne(record, change, env) {
  const endpoint = new URL(record.subscription.endpoint);
  const allowedPushHost = endpoint.protocol === "https:" && (
    endpoint.hostname === "fcm.googleapis.com" ||
    endpoint.hostname === "web.push.apple.com" ||
    endpoint.hostname === "updates.push.services.mozilla.com" ||
    endpoint.hostname.endsWith(".push.services.mozilla.com")
  );
  if (!allowedPushHost) throw new Error("Unsupported push service endpoint");
  const kind = change.kind || "schedule_changed";
  const marker = "sent:" + kind + ":" + change.hash + ":" + record.id;
  const sentMarker = await env.PUSH_DB.prepare(
    "SELECT marker FROM push_notification_sends WHERE marker = ?1"
  ).bind(marker).first();
  if (sentMarker) return "already-sent";

  const dateLabel = typeof change.date === "string" ? change.date.split("-").reverse().join(".") : "";
  let title = "🔄 Графік оновлено";
  let body = "Перегляньте новий графік.";
  if (kind === "install_campaign" || kind === "daily_greeting") {
    title = change.title;
    body = change.body;
  } else if (kind === "tomorrow_schedule") {
    title = "📅 Графік на завтра доступний";
    body = "Перегляньте актуальний розклад.";
  } else if (kind === "emergency_started") {
    title = "🚨 Введено екстрені відключення";
    body = "Плановий графік тимчасово не діє. Стежте за оперативними оновленнями KR Alerts.";
  } else if (kind === "emergency_cancelled") {
    title = "✅ Екстрені відключення скасовано";
    body = "Плановий графік знову діє. Перевірте актуальний розклад своєї групи.";
  } else if (kind === "reminder_outage") {
    title = "⚠️ За 30 хвилин вимкнуть світло";
    body = "Група " + record.group + ": відключення о " + change.time + ".";
  } else if (kind === "reminder_power") {
    title = "💡 За 30 хвилин буде світло";
    body = "Група " + record.group + ": відновлення о " + change.time + ".";
  }
  const payload = {
    title,
    body,
    tag: "krr-" + kind + "-" + change.hash.slice(0, 12) + "-" + record.id,
    url: typeof change.url === "string" && change.url.startsWith("https://") ? change.url : "/",
    group: record.group,
    day: change.day,
    date: change.date,
    time: change.time
  };

  const encrypted = await encryptPayload(record.subscription, payload);
  const token = await createVapidToken(record.subscription.endpoint, env);
  let response;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      response = await fetch(record.subscription.endpoint, {
        method: "POST",
        headers: {
          "Authorization": "vapid t=" + token + ", k=" + env.VAPID_PUBLIC_KEY,
          "Content-Encoding": "aes128gcm",
          "Content-Type": "application/octet-stream",
          "TTL": "86400",
          "Urgency": "high"
        },
        body: encrypted
      });
    } catch (error) {
      if (attempt === 2) throw error;
      continue;
    }
    if (response.ok || response.status === 404 || response.status === 410 ||
        (response.status < 500 && response.status !== 429) || attempt === 2) break;
  }

  if (response.status === 404 || response.status === 410) {
    await env.PUSH_DB.prepare("DELETE FROM push_subscriptions WHERE id = ?1").bind(record.id).run();
    return "expired";
  }
  if (!response.ok) {
    const detail = await response.text();
    throw new Error("Push service returned " + response.status + ": " + detail.slice(0, 160));
  }

  await env.PUSH_DB.prepare(
    "INSERT OR IGNORE INTO push_notification_sends (marker, sent_at) VALUES (?1, ?2)"
  ).bind(marker, new Date().toISOString()).run();
  return "sent";
}

export async function onRequestPost({ request, env }) {
  if (!env.PUSH_DB || !env.VAPID_PUBLIC_KEY || !env.VAPID_PRIVATE_KEY || !env.PUSH_NOTIFY_SECRET) {
    return Response.json({ error: "push_not_configured" }, { status: 503 });
  }
  const authorization = request.headers.get("Authorization") || "";
  if (!constantTimeEqual(authorization, "Bearer " + env.PUSH_NOTIFY_SECRET)) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }

  try {
    await ensurePushStorageReady(env);
    const body = await request.json();
    const changes = Array.isArray(body.changes) ? body.changes : [];
    const reminders = Array.isArray(body.reminders) ? body.reminders : [];
    if ((!changes.length && !reminders.length) || changes.length > 4 || reminders.length > 90) {
      return Response.json({ error: "invalid_notifications" }, { status: 400 });
    }
    const notifications = [...changes, ...reminders];

    const requestedGroups = [...new Set(notifications.flatMap((item) =>
      Array.isArray(item.groups) ? item.groups.filter((group) => GROUP_RE.test(group)) : []
    ))];
    let records = [];
    const hasGlobalBroadcast = notifications.some((item) =>
      ["schedule_changed", "tomorrow_schedule", "daily_greeting", "emergency_started", "emergency_cancelled"].includes(item.kind || "schedule_changed")
    );
    if (hasGlobalBroadcast) {
      const stored = await env.PUSH_DB.prepare(
        "SELECT id, group_id, subscription_json FROM push_subscriptions"
      ).all();
      records = (stored.results || []).flatMap((row) => {
        try {
          const subscription = JSON.parse(row.subscription_json);
          return GROUP_RE.test(row.group_id) && subscription
            ? [{ id: row.id, group: row.group_id, subscription }]
            : [];
        } catch {
          return [];
        }
      });
    } else if (requestedGroups.length) {
      const placeholders = requestedGroups.map(() => "?").join(", ");
      const stored = await env.PUSH_DB.prepare(
        "SELECT id, group_id, subscription_json FROM push_subscriptions WHERE group_id IN (" + placeholders + ")"
      ).bind(...requestedGroups).all();
      records = (stored.results || []).flatMap((row) => {
        try {
          const subscription = JSON.parse(row.subscription_json);
          return GROUP_RE.test(row.group_id) && subscription
            ? [{ id: row.id, group: row.group_id, subscription }]
            : [];
        } catch {
          return [];
        }
      });
    }

    const results = { sent: 0, expired: 0, skipped: 0, failed: 0 };
    for (const change of notifications) {
      const kind = change.kind || "schedule_changed";
      const scheduleChange = ["schedule_changed", "tomorrow_schedule"].includes(kind);
      const installCampaign = kind === "install_campaign";
      const dailyGreeting = kind === "daily_greeting";
      const emergencyChange = ["emergency_started", "emergency_cancelled"].includes(kind);
      const globalBroadcast = scheduleChange || dailyGreeting || emergencyChange;
      const reminder = ["reminder_outage", "reminder_power"].includes(kind);
      if ((!scheduleChange && !reminder && !installCampaign && !dailyGreeting && !emergencyChange) ||
          (scheduleChange && (!["today", "tomorrow"].includes(change.day) || typeof change.date !== "string")) ||
          (reminder && (typeof change.date !== "string" || typeof change.time !== "string" || !/^\d{2}:\d{2}$/.test(change.time))) ||
          (dailyGreeting && (typeof change.date !== "string" || typeof change.title !== "string" || typeof change.body !== "string")) ||
          typeof change.hash !== "string" || !/^[a-f0-9]{64}$/i.test(change.hash) ||
          !Array.isArray(change.groups) ||
          (installCampaign && (typeof change.title !== "string" || typeof change.body !== "string" || typeof change.url !== "string"))) continue;

      const changedGroups = new Set(change.groups.filter((group) => GROUP_RE.test(group)));
      if (!changedGroups.size && !globalBroadcast) continue;

      let targets = globalBroadcast
        ? records
        : records.filter((record) => changedGroups.has(record.group));
      // A browser endpoint can have duplicate stored rows for the same group
      // after reinstalling or re-enabling push with stale local IDs. Collapse
      // those rows, but preserve separate reminders for each selected group.
      const seenTargets = new Set();
      targets = targets.filter((record) => {
        const endpoint = record.subscription.endpoint;
        const key = globalBroadcast || installCampaign
          ? endpoint
          : endpoint + "\\0" + record.group;
        if (seenTargets.has(key)) return false;
        seenTargets.add(key);
        return true;
      });
      for (let index = 0; index < targets.length; index += 20) {
        const batch = await Promise.allSettled(targets.slice(index, index + 20).map((record) => sendOne(record, change, env)));
        for (let offset = 0; offset < batch.length; offset++) {
          const result = batch[offset];
          const record = targets[index + offset];
          if (result.status === "rejected") {
            results.failed++;
            console.error("Push delivery failed for subscription " + record.id + ": " + String(result.reason));
          } else if (result.value === "sent") {
            results.sent++;
          } else if (result.value === "expired") {
            results.expired++;
          } else {
            results.skipped++;
          }
        }
      }
    }

    if (env.ANDROID_FCM_SERVICE_ACCOUNT && body.browserOnly !== true) {
      try {
        await env.PUSH_DB.prepare(
          "CREATE TABLE IF NOT EXISTS android_push_tokens (" +
          "token TEXT PRIMARY KEY NOT NULL, groups_json TEXT NOT NULL, updated_at TEXT NOT NULL, " +
          "install_id TEXT, notifications_enabled INTEGER NOT NULL DEFAULT 1, " +
          "notification_permission INTEGER NOT NULL DEFAULT 1, app_version TEXT NOT NULL DEFAULT '')"
        ).run();
        const columns = await env.PUSH_DB.prepare("PRAGMA table_info(android_push_tokens)").all();
        const existingColumns = new Set((columns.results || []).map((column) => column.name));
        for (const [name, definition] of [
          ["install_id", "TEXT"],
          ["notifications_enabled", "INTEGER NOT NULL DEFAULT 1"],
          ["notification_permission", "INTEGER NOT NULL DEFAULT 1"],
          ["app_version", "TEXT NOT NULL DEFAULT ''"]
        ]) {
          if (!existingColumns.has(name)) {
            await env.PUSH_DB.prepare("ALTER TABLE android_push_tokens ADD COLUMN " + name + " " + definition).run();
          }
        }
        const androidRows = await env.PUSH_DB.prepare(
          "SELECT token, groups_json FROM android_push_tokens WHERE notifications_enabled = 1 AND notification_permission = 1"
        ).all();
        for (const change of notifications) {
          const kind = change.kind || "schedule_changed";
          const scheduleChange = ["schedule_changed", "tomorrow_schedule"].includes(kind);
          const reminder = ["reminder_outage", "reminder_power"].includes(kind);
          const dailyGreeting = kind === "daily_greeting";
          const emergencyChange = ["emergency_started", "emergency_cancelled"].includes(kind);
          const globalBroadcast = scheduleChange || dailyGreeting || emergencyChange;
          if ((!scheduleChange && !reminder && !dailyGreeting && !emergencyChange) || typeof change.hash !== "string" ||
              !/^[a-f0-9]{64}$/i.test(change.hash) || !Array.isArray(change.groups)) continue;
          const affected = new Set(change.groups.filter((group) => GROUP_RE.test(group)));
          for (const row of androidRows.results || []) {
            let matching = [];
            if (!globalBroadcast) {
              let selected;
              try { selected = JSON.parse(row.groups_json); } catch { continue; }
              if (!Array.isArray(selected)) continue;
              matching = selected.filter((group) => GROUP_RE.test(group) && affected.has(group));
              if (!matching.length) continue;
            }
            const deliveries = globalBroadcast ? [{ group: "", suffix: "all" }] :
              matching.map((group) => ({ group, suffix: group }));
            for (const delivery of deliveries) {
              const marker = "android:" + kind + ":" + change.hash + ":" +
                (await crypto.subtle.digest("SHA-256", new TextEncoder().encode(row.token))
                  .then((hash) => Array.from(new Uint8Array(hash)).map((byte) => byte.toString(16).padStart(2, "0")).join(""))) +
                ":" + delivery.suffix;
              const already = await env.PUSH_DB.prepare(
                "SELECT marker FROM push_notification_sends WHERE marker = ?1"
              ).bind(marker).first();
              if (already) { results.skipped++; continue; }
              let title = kind === "tomorrow_schedule" ? "📅 Графік на завтра доступний" : "🔄 Графік оновлено";
              let body = kind === "tomorrow_schedule" ? "Перегляньте актуальний розклад." : "Перегляньте новий графік.";
              if (dailyGreeting) {
                title = change.title;
                body = change.body;
              } else if (kind === "emergency_started") {
                title = "🚨 Введено екстрені відключення";
                body = "Плановий графік тимчасово не діє. Стежте за оперативними оновленнями KR Alerts.";
              } else if (kind === "emergency_cancelled") {
                title = "✅ Екстрені відключення скасовано";
                body = "Плановий графік знову діє. Перевірте актуальний розклад своєї групи.";
              } else if (kind === "reminder_outage") {
                title = "⚠️ За 30 хвилин вимкнуть світло";
                body = "Група " + delivery.group + ": відключення о " + change.time + ".";
              } else if (kind === "reminder_power") {
                title = "💡 За 30 хвилин буде світло";
                body = "Група " + delivery.group + ": відновлення о " + change.time + ".";
              }
              try {
                const sent = await sendAndroidFcm(env, row.token, { title, body, kind, group: delivery.group });
                if (sent === "expired") {
                  await env.PUSH_DB.prepare("DELETE FROM android_push_tokens WHERE token = ?1").bind(row.token).run();
                  results.expired++;
                } else if (sent === "sent") {
                  await env.PUSH_DB.prepare(
                    "INSERT OR IGNORE INTO push_notification_sends (marker, sent_at) VALUES (?1, ?2)"
                  ).bind(marker, new Date().toISOString()).run();
                  results.sent++;
                } else {
                  results.skipped++;
                }
              } catch (error) {
                results.failed++;
                console.error("Android FCM delivery failed:", String(error));
              }
            }
          }
        }
      } catch (error) {
        results.failed++;
        console.error("Android FCM processing failed:", String(error));
      }
    }

    return Response.json(results, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error("Push notification request failed:", error);
    return Response.json({ error: "notification_failed" }, { status: 500 });
  }
}
