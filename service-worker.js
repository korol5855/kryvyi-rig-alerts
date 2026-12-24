const CACHE_NAME = "krr-alerts-app-shell-v6";
const APP_URL = new URL("./", self.registration.scope).href;
const LOGO_URL = new URL("./assets/logo.png", self.registration.scope).href;
const ICON_URL = new URL("./assets/app-icon.svg", self.registration.scope).href;
const PWA_ICON_192_URL = new URL("./assets/pwa-icon-192.png", self.registration.scope).href;
const PWA_ICON_512_URL = new URL("./assets/pwa-icon-512.png", self.registration.scope).href;
const AURORA_BG_URL = new URL("./assets/kr-aurora-bg.svg", self.registration.scope).href;
const AURORA_BG_MOBILE_URL = new URL("./assets/kr-aurora-bg-mobile.svg", self.registration.scope).href;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      // The app shell is required; optional images must not block SW installation.
      .then(async (cache) => {
        const shellResponse = await fetch(APP_URL, { cache: "no-store", credentials: "same-origin" });
        if (!shellResponse.ok) throw new Error("Не вдалося оновити оболонку застосунку");
        await cache.put(APP_URL, shellResponse);
        await Promise.allSettled([
          LOGO_URL,
          ICON_URL,
          PWA_ICON_192_URL,
          PWA_ICON_512_URL,
          AURORA_BG_URL,
          AURORA_BG_MOBILE_URL
        ].map((url) => cache.add(url)));
      })
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((key) => key.startsWith("krr-alerts-app-shell-") && key !== CACHE_NAME)
          .map((key) => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("push", (event) => {
  let payload = {};
  try { payload = event.data ? event.data.json() : {}; } catch (error) {}
  const title = payload.title || "Кривий Ріг Alerts";
  const options = {
    body: payload.body || "Графік відключень оновлено.",
    icon: "./assets/pwa-icon-192.png",
    badge: "./assets/pwa-icon-192.png",
    tag: payload.tag || "krr-alerts-update",
    renotify: true,
    data: { url: payload.url || "./" }
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || "./", self.registration.scope).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if (client.url.startsWith(self.registration.scope) && "focus" in client) {
          return client.navigate(target).then(() => client.focus());
        }
      }
      return self.clients.openWindow(target);
    })
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Live schedule JSON is deliberately never cached by the service worker.
  if (url.pathname.endsWith(".json") || url.pathname.includes("/api/")) return;

  if (request.mode === "navigate") {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE_NAME);
      const cached = await cache.match(APP_URL);

      // Show the saved app shell immediately; refresh it in the background.
      const refresh = fetch(request, { cache: "no-store" }).then(async (response) => {
        if (response.ok) await cache.put(APP_URL, response.clone());
        return response;
      });

      if (cached) {
        event.waitUntil(refresh.catch(() => {}));
        return cached;
      }

      try {
        return await refresh;
      } catch (error) {
        return Response.error();
      }
    })());
    return;
  }

  if ([LOGO_URL, ICON_URL, PWA_ICON_192_URL, PWA_ICON_512_URL, AURORA_BG_URL, AURORA_BG_MOBILE_URL].includes(url.href)) {
    event.respondWith(
      caches.match(request).then((cached) => cached || fetch(request))
    );
  }
});
