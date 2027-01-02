/* Service worker: cache aset statis + notifikasi HP (Web Push). Data (/api, /ws, /snapshots, /audio, /clips) selalu live. */
const CACHE = "guideo-v28";
const ASSETS = ["/", "/index.html", "/app.js?v=24", "/style.css?v=18", "/manifest.webmanifest", "/automation.js?v=13", "/voice.js?v=1", "/talk.js?v=11", "/listen.js?v=3", "/call.js?v=2", "/devices.js?v=5", "/automation-default.json", "/talk-worklet.js",
  "/vendor/leaflet-1.9.4/leaflet.js", "/vendor/leaflet-1.9.4/leaflet.css", "/fonts/inter-latin.woff2",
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
  if (url.pathname.startsWith("/api") || url.pathname.startsWith("/ws")
    || url.pathname.startsWith("/snapshots") || url.pathname.startsWith("/audio") || url.pathname.startsWith("/clips")) return;
  // pustaka: versi ada di nama folder, isinya tidak pernah berubah -> cache dulu (Orange Pi tidak perlu mengirim ulang)
  if (url.pathname.startsWith("/vendor/")) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((r) => {
      if (r.ok) { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); }
      return r;
    })));
    return;
  }
  // network-first agar pembaruan langsung terlihat; cache dipakai saat SBC tidak terjangkau.
  // 5xx = terowongan menjawab tetapi vest mati. "/?alarm=..." dari notifikasi memakai halaman yang sama dengan "/".
  const key = e.request.mode === "navigate" && url.pathname === "/" ? "/" : e.request;
  e.respondWith(
    fetch(e.request).then(async (r) => {
      if (r.status >= 500) return (await caches.match(key)) || r;
      if (r.ok) { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(key, copy)); }
      return r;
    }).catch(() => caches.match(key))
  );
});

// ---- Notifikasi HP: dikirim vest untuk setiap event yang memunculkan pop-up alarm ----
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = { body: e.data ? e.data.text() : "" }; }
  const sev = Number(d.severity) || 0;
  e.waitUntil(self.registration.showNotification(d.title || "GUIDEO: alarm", {
    body: d.body || "",
    tag: d.id || "guideo",            // event sama tidak dobel
    renotify: true,
    requireInteraction: sev >= 2,     // alarm tetap tampil sampai diketuk/digeser
    vibrate: sev >= 3 ? [500, 150, 500, 150, 500] : [300, 100, 300],
    icon: "/icons/icon-192.png",
    timestamp: d.ts ? Date.parse(d.ts) || Date.now() : Date.now(),
    data: { url: d.url || "/", id: d.id || null },
  }));
});

// Ketuk notifikasi: pakai jendela aplikasi yang sudah terbuka (kirim id alarm), atau buka baru di /?alarm=<id>
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const { url, id } = e.notification.data || {};
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of wins) {
      if (new URL(c.url).origin !== self.location.origin) continue;
      try { await c.focus(); } catch (_) { /* fokus bisa ditolak; pesan tetap dikirim */ }
      c.postMessage({ type: "open_alarm", id });
      return;
    }
    await self.clients.openWindow(new URL(url || "/", self.location.origin).href);
  })());
});

// Browser mengganti langganan (jarang): daftarkan yang baru ke vest
self.addEventListener("pushsubscriptionchange", (e) => {
  e.waitUntil((async () => {
    const key = e.oldSubscription && e.oldSubscription.options.applicationServerKey;
    const sub = e.newSubscription || (key && await self.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }));
    if (sub) await fetch("/api/push/subscribe", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(sub.toJSON()) });
  })().catch(() => {}));
});
