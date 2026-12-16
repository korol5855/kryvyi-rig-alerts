const CACHE_NAME = "krr-alerts-app-shell-v1";
const APP_URL = new URL("./", self.registration.scope).href;
const LOGO_URL = new URL("./assets/logo.png", self.registration.scope).href;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll([APP_URL, LOGO_URL]))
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

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Live schedule JSON is deliberately never cached by the service worker.
  if (url.pathname.endsWith(".json") || url.pathname.includes("/api/")) return;

  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.put(APP_URL, copy)));
          }
          return response;
        })
        .catch(async () => {
          const cache = await caches.open(CACHE_NAME);
          return (await cache.match(APP_URL)) || Response.error();
        })
    );
    return;
  }

  if (url.href === LOGO_URL) {
    event.respondWith(
      caches.match(request).then((cached) => cached || fetch(request))
    );
  }
});
