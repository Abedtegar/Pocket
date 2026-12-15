/* Service worker: cache aset statis saja. Data (/api, /ws, /snapshots) selalu live. */
const CACHE = "guideo-v15";
const ASSETS = ["/", "/index.html", "/app.js?v=11", "/style.css?v=12", "/manifest.webmanifest", "/automation.js?v=9", "/talk.js?v=8", "/talk-worklet.js", "/fonts/inter-latin.woff2",
  "/icons/icon.svg", "/icons/icon-192.png", "/icons/icon-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ASSETS)).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api") || url.pathname.startsWith("/ws") || url.pathname.startsWith("/snapshots")) return;
  // network-first agar pembaruan langsung terlihat; cache dipakai saat SBC tidak terjangkau
  e.respondWith(
    fetch(e.request).then((r) => {
      const copy = r.clone();
      caches.open(CACHE).then((c) => c.put(e.request, copy));
      return r;
    }).catch(() => caches.match(e.request))
  );
});
