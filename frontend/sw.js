/* LibraCore 3.0 Service Worker — Caches public app shell/static assets only.
   Never caches /api/* responses, authenticated pages, or private book content. */

const CACHE_VERSION = "libracore-shell-v3.0.1";
const SHELL_ASSETS = [
  "/offline.html",
  "/manifest.json",
  "/css/style.css",
  "/css/auth.css",
  "/js/app.js",
  "/js/auth.js",
  "/js/dashboard.js",
  "/js/books.js",
  "/js/transactions.js",
  "/js/portals.js",
  "/js/reader.js",
  "/js/pwa.js",
  "/assets/logo.svg",
  "/assets/icons/icon-192.png",
  "/assets/icons/icon-512.png",
  "/assets/icons/apple-touch-icon.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION).then((cache) => cache.addAll(SHELL_ASSETS))
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key.startsWith("libracore-") && key !== CACHE_VERSION)
          .map((key) => caches.delete(key))
      )
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);

  if (url.origin !== self.location.origin) {
    return;
  }

  // Strictly network-only for all API endpoints and non-GET requests
  if (req.method !== "GET" || url.pathname.startsWith("/api/")) {
    if (url.pathname.startsWith("/api/") && req.method === "GET") {
      event.respondWith(
        fetch(req).catch(() =>
          new Response(
            JSON.stringify({
              error: "You are offline. Reconnect to reach the LibraCore server.",
              offline: true
            }),
            { status: 503, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } }
          )
        )
      );
    }
    return;
  }

  // Navigation requests: network-first, fall back to offline.html (never cache auth HTML)
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(() => caches.match("/offline.html"))
    );
    return;
  }

  // Static shell assets: stale-while-revalidate for fast mobile loading
  const isStaticShell =
    url.pathname.startsWith("/css/") ||
    url.pathname.startsWith("/js/") ||
    url.pathname.startsWith("/assets/") ||
    url.pathname === "/manifest.json" ||
    url.pathname === "/offline.html";

  if (isStaticShell) {
    event.respondWith(
      caches.open(CACHE_VERSION).then((cache) =>
        cache.match(req).then((cached) => {
          const networkFetch = fetch(req)
            .then((res) => {
              if (res && res.ok) {
                cache.put(req, res.clone());
              }
              return res;
            })
            .catch(() => cached);
          return cached || networkFetch;
        })
      )
    );
  }
});
