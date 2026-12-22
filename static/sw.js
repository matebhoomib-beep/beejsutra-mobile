/* BeejSutra Mobile PWA Service Worker */
const CACHE_NAME = "beejsutra-mobile-v12";
const SHELL_ASSETS = [
  "/",
  "/manifest.webmanifest",
  "/static/styles.css",
  "/static/i18n.js",
  "/static/app.js",
  "/static/images/beejsutra-logo.jpg",
  "/static/images/icons/icon-192.png",
  "/static/images/icons/icon-512.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) {
    return;
  }

  // Always bypass HTTP cache for fresh HTML/JS/CSS updates; fallback cleanly when offline
  const netReq =
    req.mode === "navigate"
      ? new Request(req.url, { method: "GET", credentials: "same-origin", cache: "no-store" })
      : new Request(req.url, { method: "GET", credentials: "same-origin", cache: "no-store" });

  event.respondWith(
    fetch(netReq)
      .then((res) => {
        if (res && res.status === 200) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => {});
        }
        return res;
      })
      .catch(() =>
        caches.match(req).then((cached) => {
          if (cached) return cached;
          if (req.mode === "navigate") {
            return caches.match("/").then((root) => root || Response.error());
          }
          return Response.error();
        })
      )
  );
});
