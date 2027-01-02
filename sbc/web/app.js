/* GUIDEO (web Guardian) — vanilla JS, satu halaman dengan beberapa layar. Logika hanya bergantung pada `id`/`data-*`. */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const TYPE_LABEL = {
  panic: "Tombol darurat ditekan", weapon: "Senjata tajam terdeteksi", hr_high: "Detak jantung tinggi",
  hr_low: "Detak jantung rendah", zone_enter: "Masuk zona rawan", camera_offline: "Kamera terputus",
  band_offline: "Band terputus", glasses_offline: "Kacamata terputus (lama)",
  gps_lost: "GPS hilang", battery_low: "Baterai rendah", battery_critical: "Baterai kritis",
  scream: "Teriakan atau tangisan terdengar", help_call: "Teriakan minta tolong", distress: "Teriakan atau perkelahian + tanda bahaya lain",
  fight: "Perkelahian terlihat di kamera",
  listen: "Dengar langsung dipakai", fault: "Bagian vest tidak bekerja", child_battery: "Baterai HP anak hampir habis", custom: "Aturan kustom",
};
const evLabel = (ev) => {
  const d = ev.data || {};
  if (ev.type === "custom" && d.title) return d.title;
  if (ev.type === "distress") return `${d.cause === "fight" ? "Perkelahian" : "Teriakan"} + tanda bahaya lain`;
  return TYPE_LABEL[ev.type] || ev.type;
};
// alasan offline dari server (engine/rules.py)
const OFFLINE_LABEL = { starting: "menunggu tersambung", usb: "kabel USB kamera terputus", sensor: "sensor kamera rusak",
  no_frame: "tidak ada gambar", ble: "di luar jangkauan atau mati", no_data: "tidak mengirim data" };

let currentTab = "live";
let lastStatus = null;
let online = false;         // WebSocket ke vest hidup; satu-satunya arti titik hijau di atas
let me = null;              // perangkat ini menurut vest: {id, name, role}
const isMonitor = () => !!me && me.role === "monitor";

// ---------------- Jembatan ke aplikasi Android ----------------
// `guideoApp` dipasang APK (MainActivity.kt) untuk alamat vest saja. Kedua arah berupa JSON; balasannya selalu keadaan penuh.
const IN_APK = /GUIDEO-APK/.test(navigator.userAgent); // alarm diterima aplikasi sendiri (/ws/alarm), tanpa Web Push
const App = {
  state: {},               // {mode, route, plain, reason, version, device, answer}
  ready: !!window.guideoApp,
  send(cmd, data = {}) { if (this.ready) window.guideoApp.postMessage(JSON.stringify({ cmd, ...data })); },
};
if (App.ready) window.guideoApp.onmessage = (e) => { App.state = JSON.parse(e.data); document.dispatchEvent(new Event("appstate")); };

// ---------------- Bantuan UI ----------------
const num = (x, digits = 1) => (x == null ? "–" : Number(x).toLocaleString("id-ID", { maximumFractionDigits: digits }));
const icon = (name, cls = "") => `<svg class="ic ${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
/** Tombol berikon; dipakai saat ikon dan tulisannya berganti bersama. */
function setBtn(btn, ic, text) { btn.innerHTML = `${icon(ic, "ic-18")}<span>${esc(text)}</span>`; }
/** Kunci tombol selama `fn` berjalan, supaya ketukan kedua tidak mengirim dua kali. */
async function once(btns, fn) {
  const all = [].concat(btns);
  if (all.some((b) => b.disabled)) return undefined;
  all.forEach((b) => { b.disabled = true; });
  try { return await fn(); } finally { all.forEach((b) => { b.disabled = false; }); }
}
/** Selama pop-up terbuka, isi di belakangnya tidak bisa difokus atau dibaca pembaca layar; setelah ditutup fokus kembali ke semula. */
let behind = null;
function syncModal() {
  const top = [$("#alarm"), $("#net")].find((x) => !x.classList.contains("hidden"));
  if (top && !behind) behind = document.activeElement;
  for (const el of $(".device").children) if (el.id !== "toast") el.inert = !!top && el !== top;
  if (top || !behind) return;
  if (behind.isConnected) behind.focus({ preventScroll: true });
  behind = null;
}
let toastTimer = null;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("is-on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("is-on"), 3000);
}
// "vision.classes" atau "alerts.cooldown_s.panic" -> kolomnya di formulir Pengaturan, atau tulisannya
const settingField = (name) => $(`#settings-form [name="${CSS.escape(name)}"]`) || $(`[data-cooldown="${CSS.escape(name.split(".").pop())}"]`);
function fieldLabel(name) {
  const el = settingField(name);
  return el ? el.closest(".field, label").textContent.trim().split("\n")[0] : name === "child.parent_phone" ? "nomor telepon" : name;
}
// pesan error API (detail JSON) -> teks yang bisa dibaca
function errText(e) {
  try {
    const d = JSON.parse(e.message);
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((x) => x.msg || JSON.stringify(x)).join(", ");
    if (d.fields) return "tidak ada yang disimpan. Periksa: " + d.fields.map(fieldLabel).join(", ");
    return JSON.stringify(d);
  } catch (_) { return e.message; }
}
// jalankan aksi; true bila berhasil, kalau gagal tampilkan sebabnya
async function act(fn, okMsg) {
  try { await fn(); if (okMsg) toast(okMsg); return true; }
  catch (e) { toast("Gagal: " + errText(e)); return false; }
}
const mapsUrl = (lat, lon) => `https://maps.google.com/?q=${lat},${lon}`;

// ---------------- API ----------------
let lost = false;               // vest tidak menjawab; permintaan baru langsung gagal daripada menunggu
const flight = new Set();       // permintaan biasa yang belum dijawab, dibatalkan begitu sambungan ke vest putus
function loseVest() { lost = true; flight.forEach((c) => c.abort()); }
async function api(path, opts = {}) {
  const o = { credentials: "same-origin", ...opts };
  if (o.body && typeof o.body !== "string") {
    o.body = JSON.stringify(o.body);
    o.headers = { "Content-Type": "application/json", ...(o.headers || {}) };
  }
  // perubahan tidak diantre di HP: zona dan aturan dijalankan vest, jadi "tersimpan" hanya boleh dikatakan vest
  const write = !!o.method && o.method !== "GET", auth = /^\/api\/(auth|login)$/.test(path);
  const saves = /^(PUT|PATCH)$/.test(o.method) || (write && /zones|presets|sounds|devices/.test(path));
  const off = saves ? "Vest offline, belum tersimpan" : "Vest offline";
  if (lost && !auth) throw new Error(off);        // tidak dikirim sama sekali, jadi pasti belum tersimpan
  // suara uji ditunggu sampai selesai, pairing band sampai detak pertama
  const slow = o.body instanceof Blob ? 120000 : /test\/speaker|speedtest|\/play$|band/.test(path) ? 90000 : 0;
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), slow || 20000);
  if (!slow && !auth) flight.add(ctl);
  let r, body;
  try {
    r = await fetch(path, { signal: ctl.signal, ...o });
    body = (r.headers.get("content-type") || "").includes("json") ? await r.json() : await r.text();
  } catch (_) {
    // sudah terkirim tetapi tidak dijawab: vest yang macet bisa saja menjalankannya setelah pulih
    throw new Error(!write ? off : saves ? "vest tidak menjawab, jadi belum pasti tersimpan. Periksa lagi setelah vest tersambung" : "vest tidak menjawab. Periksa lagi setelah vest tersambung");
  } finally { clearTimeout(timer); flight.delete(ctl); }
  if (r.status === 502) throw new Error(off);           // terowongan APK atau Tailscale: vest tidak terjangkau (vest sendiri tidak memakai 502)
  if (r.status === 401 && path !== "/api/login") { recheckAuth(); throw new Error("login diperlukan"); }
  if (!r.ok) throw new Error(typeof body === "object" ? JSON.stringify(body.detail ?? body) : body);
  return body;
}

// ---------------- Landing & login ----------------
const seenLanding = () => { try { return localStorage.getItem("guideo_seen"); } catch (_) { return "1"; } };
function showLogin(why = "") {
  $("#login-err").textContent = why;
  if (!$("#login-name").value) $("#login-name").value = App.state.device || "";
  $("#login").classList.remove("hidden");
  if (!seenLanding()) $("#landing").classList.remove("hidden");
  else if (document.activeElement !== $("#login-pass")) $("#login-pass").focus();
}
$("#landing-start").addEventListener("click", () => {
  try { localStorage.setItem("guideo_seen", "1"); } catch (_) { /* mode privat */ }
  $("#landing").classList.add("hidden");
  $("#login-pass").focus();
});
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#login-err").textContent = "";
  try {
    await api("/api/login", { method: "POST", body: { password: $("#login-pass").value, name: $("#login-name").value } });
    $("#login-pass").value = "";
    unlockAudio();
    if (await checkAuth()) { start(); App.send("login"); }
  } catch (err) {
    $("#login-err").textContent = errText(err) === "password salah" ? "Password atau kode salah" : "Gagal masuk: " + errText(err);
  }
});
$("#logout").addEventListener("click", async () => {
  if (!confirm("Keluar? Lokasi, riwayat, dan rekaman yang tersimpan di HP ini dihapus, dan alarm tidak diterima lagi.")) return;
  const off = !await api("/api/logout", { method: "POST" }).then(() => true, () => false);
  if (off && !confirm("Vest offline, jadi HP ini masih tercatat di menu Perangkat sampai dicabut dari sana. Tetap keluar?")) return;
  forget();
  App.send("logout");       // APK: cookie, rekaman, dan layanan alarm
  location.reload();
});

// ---------------- Siapa yang masuk ----------------
/** true = sudah masuk. Melempar galat bila vest tidak terjangkau. */
async function checkAuth(ms = 20000) {
  const a = await api("/api/auth", { signal: AbortSignal.timeout(ms) });
  if (a.auth_required && !a.logged_in) {
    me = null;
    forget();
    if (a.revoked) App.send("revoked");
    setOnline(false);
    showLogin(a.revoked ? "HP ini sudah dicabut oleh pengelola." : "");
    return false;
  }
  me = a.device;
  lost = false;
  document.body.classList.toggle("is-monitor", isMonitor());
  $("#login").classList.add("hidden");
  return true;
}
let rechecking = null;
function recheckAuth() { return rechecking = rechecking || checkAuth().catch(() => false).finally(() => { rechecking = null; }); }

// ---------------- Data terakhir (tampil saat vest offline) ----------------
// Hanya lokasi, riwayat, dan HP anak; disimpan di HP yang sudah masuk, dihapus saat keluar atau dicabut.
const LAST_KEY = "guideo_last", SAVE_EVERY_MS = 30000;
let last = null, lastSaved = 0;
try { last = JSON.parse(localStorage.getItem(LAST_KEY)); } catch (_) { /* mode privat atau rusak */ }
function remember(part) {
  last = { ...last, ...part, at: Date.now() };
  lastSaved = Date.now();
  try { localStorage.setItem(LAST_KEY, JSON.stringify(last)); } catch (_) { /* penuh atau mode privat */ }
}
function forget() {
  last = null; lastStatus = null;
  try { localStorage.removeItem(LAST_KEY); } catch (_) { /* mode privat */ }
  renderOffline();
  updateMapPosition();
}
/** Lokasi terakhir yang diketahui HP ini: {lat, lon, at, src, live}, atau null. */
function place() {
  const g = lastStatus ? lastStatus.gps : last && last.gps;
  if (!g || g.lat == null) return null;
  const base = lastStatus ? Date.parse(lastStatus.time) : last.at;
  return { ...g, at: base - (g.fix_age_s || 0) * 1000, live: online && g.fix };
}
function fmtWhen(ms) {
  const d = new Date(ms), same = d.toDateString() === new Date().toDateString();
  const jam = d.toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });
  return `${same ? "" : d.toLocaleDateString("id-ID", { day: "numeric", month: "short" }) + " "}${jam}, ${fmtAge(Math.max(0, (Date.now() - ms) / 1000))} yang lalu`;
}
/** Banyak pembaruan berturut-turut (mis. semua ditandai sekaligus) cukup dimuat sekali. */
function soon(fn) { let t; return () => { clearTimeout(t); t = setTimeout(fn, 300); }; }
const keepHistory = soon(async () => {
  const evs = await api("/api/events?limit=50").catch(() => null);
  if (evs) remember({ events: evs });
});
const reloadHistory = soon(() => {
  // jangan memuat ulang daftar saat orang tua sedang memutar rekaman atau klip di sana
  if (currentTab === "history" && !$$("#hist-list audio, #hist-list video").some((a) => !a.paused)) loadHistory();
});

// ---------------- Sambungan ----------------
function setOnline(v) {
  const changed = online !== v;
  online = v;
  if (v) lost = false;
  $("#conn").className = "conn " + (v ? "on" : "off");
  $("#conn").setAttribute("aria-label", v ? "Vest tersambung" : "Vest offline");
  renderOffline();
  if (window.renderNetSheet) renderNetSheet();
  if (changed) document.dispatchEvent(new Event("vestlink"));
  if (changed && v) refreshTab();
}
function renderOffline() {
  const p = place(), strip = $("#offline-strip");
  strip.classList.toggle("hidden", online);
  strip.textContent = last ? `Vest offline. Data terakhir ${fmtWhen(last.at)}.` : "Vest offline. Semua halaman bisa dibuka, datanya masih kosong.";
  $("#last-loc").classList.toggle("hidden", online || !p);
  if (p) {
    $("#last-loc-pos").textContent = `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`;
    $("#last-loc-when").textContent = `${fmtWhen(p.at)} · ${locSource(p)}`;
    $("#last-loc-maps").href = mapsUrl(p.lat, p.lon);
  }
}
setInterval(() => { if (!online) { renderOffline(); updateMapPosition(); } }, 30000);

// ---------------- Navigasi ----------------
const MAIN_TABS = ["live", "map", "zones"];
const SUB_TITLE = { history: "Riwayat Aktivitas", detail: "Detail Perangkat", camera: "Tuning Kamera", automation: "Otomasi", settings: "Pengaturan", devices: "Perangkat" };
let mainTab = "live", camView = "processed";
function setDrawer(open) { for (const id of ["#drawer", "#scrim"]) $(id).classList.toggle("is-open", open); }
$("#menu-open").addEventListener("click", () => { setDrawer(true); $("#menu-close").focus(); });
for (const id of ["#menu-close", "#scrim"]) $(id).addEventListener("click", () => setDrawer(false));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") setDrawer(false); });
$("#nav-back").addEventListener("click", () => showTab(mainTab));
$$("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$$("[data-go]").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.go)));
let diagTimer = null;
async function loadDiag() {
  if (isMonitor()) return;
  try { $("#diag").textContent = JSON.stringify(await api("/api/debug/sensors"), null, 2); }
  catch (e) { $("#diag").textContent = e.message; }
}

function showTab(name) {
  const changed = currentTab !== name, isMain = MAIN_TABS.includes(name);
  if (changed && currentTab === "settings" && unsaved()) toast("Pengaturan belum disimpan");
  currentTab = name;
  if (isMain) mainTab = name;
  setDrawer(false);
  $("#topbar").classList.toggle("is-sub", !isMain);
  $("#tabs").classList.toggle("is-hidden", !isMain);
  $("#screen-title").textContent = SUB_TITLE[name] || "";
  $$(".drawer__item").forEach((b) => b.classList.toggle("is-active", b.dataset.go === name));
  if (name === "detail") renderDetail(online ? lastStatus : null);
  clearInterval(diagTimer);
  if (name === "settings") { loadDiag(); diagTimer = setInterval(loadDiag, 1000); }
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${name}`));
  if (changed) $(`#tab-${name}`).scrollTop = 0;
  // stream hanya dibuka di tab yang terlihat (hemat CPU SBC)
  // Live: raw langsung dari kamera (delay minimal) + kotak deteksi digambar di canvas
  setStream($("#live-video"), name === "live" ? "raw" : null);
  setStream($("#cam-view"), name === "camera" ? camView : null);
  if (name === "map") initMap();
  if (name === "zones") initZoneMap();
  if (name === "history") loadHistory();
  if (name === "camera") loadCamera().catch(loadFailed);
  if (name === "settings") { if (!isMonitor()) loadSettings().catch(loadFailed); loadTestSounds(); pushRefresh(); }
  if (name === "automation" && window.openAutomation) window.openAutomation();
  if (name === "devices" && window.loadDevices) loadDevices();
}
const loadFailed = (e) => { if (online) toast("Gagal memuat: " + errText(e)); };    // offline sudah tertulis di atas
/** Vest tersambung lagi: isi halaman yang sedang dibuka. */
function refreshTab() {
  if (currentTab === "live" || currentTab === "detail") return;       // terisi dari status
  const y = $(`#tab-${currentTab}`).scrollTop;
  showTab(currentTab);
  $(`#tab-${currentTab}`).scrollTop = y;
}
// Video ditarik satu frame per permintaan (/api/frame): frame berikutnya baru diminta setelah frame ini
// tampil, jadi tidak ada frame yang mengantre di jaringan dan delay tidak menumpuk saat koneksi lambat.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function setStream(img, view) {
  const cur = img._stream;
  if (cur && cur.view === view) return;
  if (cur) { cur.stop = true; img._stream = null; }
  if (!view) { img.removeAttribute("src"); return; }
  const st = { view, stop: false };
  img._stream = st;
  pullFrames(img, st);
}
async function pullFrames(img, st) {
  let seq = -1, url = null, fails = 0;
  while (!st.stop) {
    if (document.hidden) { await sleep(500); continue; }
    if (!online) { img.dispatchEvent(new Event("streamerror")); await sleep(300); continue; }
    const t0 = performance.now();
    let gap = 1000 / 15;
    try {
      const r = await fetch(`/api/frame?view=${st.view}&after=${seq}`, { credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(8000) });
      if (st.stop) break;
      if (r.status === 401) { recheckAuth(); throw new Error("login diperlukan"); }
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      seq = Number(r.headers.get("X-Seq") ?? seq);
      gap = 1000 / (Number(r.headers.get("X-Max-Fps")) || 15);
      if (r.status === 200) {
        const u = URL.createObjectURL(await r.blob());
        if (st.stop) { URL.revokeObjectURL(u); break; }
        img.src = u;
        await img.decode().catch(() => {});
        if (url) URL.revokeObjectURL(url);
        url = u;
        fails = 0;
        img.dispatchEvent(new Event("frame"));
      }
    } catch (e) {
      if (st.stop) break;
      img.dispatchEvent(new Event("streamerror"));
      await sleep(Math.min(3000, 500 * ++fails));
      continue;
    }
    const wait = gap - (performance.now() - t0);
    if (wait > 0) await sleep(wait);
  }
  if (url && img.src !== url) URL.revokeObjectURL(url);
}
$("#live-video").addEventListener("frame", () => { $("#live-overlay").classList.add("hidden"); drawBoxes(); });
$("#live-video").addEventListener("streamerror", () => $("#live-overlay").classList.remove("hidden"));
$("#cam-view").addEventListener("frame", () => $("#cam-overlay").classList.add("hidden"));
$("#cam-view").addEventListener("streamerror", () => $("#cam-overlay").classList.remove("hidden"));
$$("[data-cam-view]").forEach((b) => b.addEventListener("click", () => {
  camView = b.dataset.camView;
  $$("[data-cam-view]").forEach((x) => x.classList.toggle("is-active", x === b));
  if (currentTab === "camera") setStream($("#cam-view"), camView);
}));

// ---------------- Kotak deteksi (dari WS "dets", koordinat frame raw) ----------------
const BOX_STALE_MS = 1500; // kotak dihapus bila tak ada pembaruan selama ini
let lastDets = null;
function onDets(d) { lastDets = { ...d, at: performance.now() }; drawBoxes(); }
function drawBoxes() {
  const cv = $("#live-boxes"), img = $("#live-video");
  if (!cv) return;
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  }
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const d = lastDets;
  if (!d || !d.dets.length || !d.w || performance.now() - d.at > BOX_STALE_MS) return;
  // posisi gambar di dalam kotak (object-fit: contain)
  const iw = img.naturalWidth || d.w, ih = img.naturalHeight || d.h;
  const s = Math.min(W / iw, H / ih), ox = (W - iw * s) / 2, oy = (H - ih * s) / 2;
  const kx = iw * s / d.w, ky = ih * s / d.h; // deteksi bisa dari frame beresolusi lain (framesize baru diganti)
  g.lineWidth = 2; g.font = "12px system-ui, sans-serif"; g.textBaseline = "bottom";
  for (const b of d.dets) {
    const [x1, y1, x2, y2] = b.box;
    const color = b.hot ? "#ff3b30" : "#ffb800";
    const x = ox + x1 * kx, y = oy + y1 * ky, w = (x2 - x1) * kx, h = (y2 - y1) * ky;
    g.strokeStyle = color; g.strokeRect(x, y, w, h);
    const text = `${b.label} ${b.conf.toFixed(2)}`;
    const tw = g.measureText(text).width + 6, ty = Math.max(14, y);
    g.fillStyle = color; g.fillRect(x, ty - 14, tw, 14);
    g.fillStyle = "#000"; g.fillText(text, x + 3, ty - 1);
  }
}
setInterval(() => lastDets && performance.now() - lastDets.at > BOX_STALE_MS && (drawBoxes(), lastDets = null), 500);
window.addEventListener("resize", drawBoxes);

// ---------------- WebSocket ----------------
let ws = null, wsHeard = 0;   // wsHeard: pesan terakhir dari vest; status datang tiap detik
let wsRefused = 0;            // WebSocket gagal padahal /api menjawab
const WS_SILENT_MS = 8000, WS_OPEN_MS = 12000;
function connectWs() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  wsHeard = Date.now();
  ws.onopen = () => { wsRefused = 0; wsHeard = Date.now(); setOnline(true); syncAlarms(); };
  ws.onclose = async (e) => {
    if (online && lastStatus) remember({ gps: lastStatus.gps, child: lastStatus.child });
    loseVest();
    setOnline(false);
    renderDisconnected();
    // 4401: dicabut, sesi habis, atau perannya diganti. 1006: juga bila vest menolak sebelum tersambung, misalnya dicabut saat HP ini offline
    const ok = e.code === 4401 || e.code === 1006 ? await checkAuth(5000).catch(() => null) : null;       // null = vest tidak terjangkau
    if (ok === false) { started = false; return; }
    // Chromium bisa menolak WebSocket dari halaman yang dimuat dari berkas HP: APK lalu memuat halaman dari vest
    if (App.ready && e.code === 1006 && ok && ++wsRefused === 3) App.send("live_page");
    setTimeout(connectWs, 2000);
  };
  ws.onmessage = (m) => {
    wsHeard = Date.now();
    const msg = JSON.parse(m.data);
    if (msg.type === "status") renderStatus(msg.data);
    else if (msg.type === "dets") onDets(msg.data);
    else if (msg.type === "call") document.dispatchEvent(new CustomEvent("call", { detail: msg.data }));
    else if (msg.type === "event") { onEvent(msg.data); keepHistory(); }
    else if (msg.type === "event_update") {
      if (!msg.data.notified) keepHistory();
      if (msg.data.acknowledged) dropAlarm(msg.data.id); // ditangani, mungkin dari HP lain
      if (msg.data.audio || msg.data.video) onClip(msg.data);
      reloadHistory();
    }
  };
}

// Vest macet atau jaringan hilang tanpa kabar: sambungannya tetap "terbuka", jadi diamnya yang dihitung
setInterval(() => {
  if (!ws || ws.readyState > 1 || Date.now() - wsHeard < (ws.readyState ? WS_SILENT_MS : WS_OPEN_MS)) return;
  const old = ws, closed = ws.onclose;
  old.onopen = old.onmessage = old.onclose = null;
  old.close();
  wsHeard = Date.now();
  closed({ code: 1006 });
}, 1000);

// ---------------- Status (Live + Detail) ----------------
function chip(text, cls) { return `<span class="chip ${cls}">${esc(text)}</span>`; }
function fmtAge(s) {
  return s < 60 ? `${Math.round(s)} dtk` : s < 3600 ? `${Math.round(s / 60)} mnt` : `${Math.round(s / 3600)} jam`;
}
function renderSpeed(n) {
  const sp = n.speed;
  $("#s-speed").textContent = num(sp.down_mbps);
  $("#s-speed-sub").textContent = [
    sp.running ? "sedang menguji…" : sp.error || (sp.age_s == null ? "belum diuji" : null),
    sp.up_mbps != null ? `unggah ${num(sp.up_mbps)} Mbps` : null,
    n.latency_ms != null ? `ping ${Math.round(n.latency_ms)} ms` : null,
    sp.age_s != null && !sp.running ? `diuji ${fmtAge(sp.age_s)} lalu` : null,
  ].filter(Boolean).join(" · ");
  $("#speed-btn").disabled = sp.running;
}
$("#speed-btn").addEventListener("click", async () => {
  $("#speed-btn").disabled = true;
  $("#s-speed-sub").textContent = "sedang menguji…";
  // hasil dan pesan gagal tampil lewat status WebSocket
  await api("/api/net/speedtest", { method: "POST" }).catch(() => {});
});
const HR_STALE_S = 30; // data lebih tua dari ini tidak ditampilkan sebagai detak saat ini
// arti titik di semua halaman: hijau = bekerja, merah = perlu diperiksa, abu-abu = tidak dipakai atau belum diketahui
function setDot(id, on) { $(id).className = "dot " + (on ? "on" : "off"); }
// Jangan biarkan angka lama terlihat seperti kondisi sekarang saat koneksi ke vest putus
function renderDisconnected() {
  $("#live-info").textContent = "Vest offline. Mencoba menyambung lagi…";
  $("#live-overlay-text").textContent = "Kamera offline";
  $("#s-bpm").textContent = "–"; $("#s-finger").textContent = "terputus";
  setDot("#live-dot", false);
  updateMapPosition();
  for (const id of ["#s-speed", "#s-vfps", "#s-cputemp"]) $(id).textContent = "–";
  for (const id of ["#s-speed-sub", "#s-dets", "#s-host"]) $(id).textContent = "";
  renderDetail(null);
  renderChild(last && last.child);
  if (window.renderVestParts) renderVestParts(null);
  renderStream(null);
}
function renderLive(s) {
  const hr = s.hr, cam = s.camera, band = s.band, st = s.stream;
  const fresh = band.online && hr.finger && hr.bpm && hr.age_s != null && hr.age_s < HR_STALE_S;
  $("#s-bpm").textContent = fresh ? hr.bpm : "–";
  $("#s-finger").textContent = fresh ? "" : !band.enabled ? "band belum dipasangkan" : !band.online ? "band terputus" : hr.age_s == null ? "belum ada data"
    : hr.finger ? "menunggu data" : "sensor tidak menempel";
  if (fresh) { const ic = $("#hr-icon"); ic.classList.remove("pulse"); void ic.getBoundingClientRect(); ic.classList.add("pulse"); }
  setDot("#live-dot", cam.online);
  $("#live-info").textContent = cam.online ? "Anda sedang melihat tampilan langsung dari kamera vest anak."
    : "Kamera vest tidak terhubung. Gambar di bawah bukan kondisi saat ini.";
  const noVideo = !st.connected || (st.frame_age_s != null && st.frame_age_s > 5);
  $("#live-overlay-text").textContent = noVideo ? "Kamera offline" : "Menunggu video…";
  if (noVideo) $("#live-overlay").classList.remove("hidden"); // jangan tampilkan gambar beku
  $("#alarm-strip").classList.toggle("hidden", !s.alarm.active);
}
const SIGNAL = ["sangat lemah", "lemah", "cukup", "baik", "sangat baik"];
const upper = (t) => t.charAt(0).toUpperCase() + t.slice(1);
/** Bagian vest untuk halaman Detail dan Perangkat: [nama, titik ("on" | "off" | ""), keterangan]. Kalimat gangguan datang dari
 *  vest (`faults` di engine/rules.py); sebab teknisnya hanya ada di Diagnostik. */
function vestParts(s) {
  const f = s.faults || {}, cam = s.camera, band = s.band, mic = s.mic, p = s.power, g = s.gps, c = s.child, m = s.net.modem, h = s.host || {}, fight = s.fight;
  const lostPart = (d) => d.offline_reason === "starting" ? ["", "menunggu tersambung"]
    : ["off", upper(OFFLINE_LABEL[d.offline_reason] || "tidak terhubung") + "."];
  const seen = c.seen_age_s != null && c.seen_age_s < CHILD_SEEN_S;
  const left = p.remaining_h != null ? `±${num(p.remaining_h)} jam` : "";
  return [
    ["Kamera", ...(cam.online ? ["on", `${num(s.stream.fps)} fps`] : lostPart(cam))],
    ["Band detak jantung", ...(!band.enabled ? ["", "belum dipasangkan"] : band.online ? ["on", band.batt_pct != null ? `${band.batt_pct}%` : "tersambung"] : lostPart(band))],
    ["Mikrofon", ...(!mic.enabled ? ["", "nonaktif"] : f.mic ? ["off", f.mic] : !mic.live ? (cam.online ? ["off", "Tidak ada suara dari mikrofon vest."] : ["", "menunggu kamera"])
      : f.sound || f.ffmpeg ? ["off", [f.sound, f.ffmpeg].filter(Boolean).join(" ")] : ["on", mic.sensitivity === "mati" ? "aktif, deteksi teriakan mati" : "aktif"])],
    ["Tombol darurat", ...(!s.panic.enabled ? ["", "nonaktif"] : f.button ? ["off", f.button] : s.panic.ok ? ["on", s.panic.pressed ? "sedang ditekan" : "siap"] : ["", "belum siap"])],
    ["Baterai", ...(f.power ? ["off", f.power] : p.pct == null ? ["", "belum terbaca"]
      : p.level === "critical" || p.level === "low" ? ["off", `Tinggal ${p.pct}%${left ? `, cukup untuk ${left}` : ""}. Isi daya ${p.level === "critical" ? "sekarang" : "segera"}.`]
      : ["on", [`${p.pct}%`, left, p.fake ? "nilai uji" : ""].filter(Boolean).join(", ")])],
    ["Lokasi", ...(!g.enabled ? ["", "nonaktif"] : g.fix ? ["on", g.src === "phone" ? "dari HP anak" : "dari GPS vest"] : ["", "mencari lokasi"])],
    ["HP anak", ...(!c.paired ? ["", "belum dipasangkan"] : c.beacon && c.beacon !== "ok" ? ["off", "Bluetooth vest tidak memancar, jadi HP anak tidak tahu kapan dekat vest."]
      : !seen ? ["", "tidak melapor"] : [c.near ? "on" : "", (c.near ? "dekat vest" : "jauh dari vest") + (c.battery != null ? `, ${c.battery}%` : "")])],
    ["Modem 4G", ...(s.internet ? ["on", m.ok && m.signal_dbm != null ? [m.carrier, `sinyal ${SIGNAL[m.bars]}`].filter(Boolean).join(", ") : "tersambung"]
      : ["off", (m.ok && !m.sim_ok ? "Kartu SIM tidak terbaca." : "Internet putus.") + " HP di luar hotspot GUIDEO tidak bisa tersambung ke vest."])],
    f.vision ? ["Deteksi benda tajam", "off", f.vision] : null,
    fight && fight.mode !== "mati" ? ["Deteksi perkelahian", ...(fight.active ? ["on", "aktif"] : fight.why ? ["off", fight.why] : ["", "sedang dimulai"])] : null,
    s.vision.thermal_throttled || h.cpu_temp_c >= 80 ? ["Suhu vest", "off", `${num(h.cpu_temp_c)} °C. ${s.vision.thermal_throttled ? "Deteksi diperlambat supaya vest tidak makin panas." : "Terlalu panas."}`] : null,
  ].filter(Boolean);
}
const PARTS = ["Kamera", "Band detak jantung", "Mikrofon", "Tombol darurat", "Baterai", "Lokasi", "HP anak", "Modem 4G"];
function devRow([name, state, text], actions = "") {
  return `<div class="dev"><span class="dot ${state}"></span><div class="dev__text"><p class="dev__name">${esc(name)}</p><p class="dev__sub">${esc(text)}</p></div>${
    actions && `<div class="dev__act">${actions}</div>`}</div>`;
}
/** Angka yang hanya berguna saat mencari sebab masalah. */
function techRows(s) {
  const p = s.power, h = s.host || {}, g = s.gps, m = s.net.modem, t = s.panic;
  return [
    ["Daya", p.voltage != null && p.level !== "unknown" ? `${num(p.voltage, 2)} V, ${num(p.current_a, 2)} A, ${num(p.power_w)} W` : "tidak terbaca"],
    ["Beban", h.load1 == null ? "–" : `${num(h.load1, 2)} dari ${h.cpus} inti, RAM ${num(h.mem_used_pct, 0)}%` + (h.cpu_mhz ? `, ${h.cpu_mhz} MHz` : "")],
    ["Frame kamera dibuang", num(s.camera.dropped || 0, 0)],
    ["Sinyal band", s.band.rssi != null ? `${s.band.rssi} dBm` : "–"],
    ["Sinyal modem", !m.configured ? "password modem belum diisi di vest" : m.signal_dbm != null ? `${m.signal_dbm} dBm` : m.error || "membaca…"],
    ["Suara sekitar", s.mic.noise_db != null ? `±${Math.round(s.mic.noise_db)} dB` : "–"],
    ["Satelit GPS", g.sats != null ? `${g.sats}` + (g.hdop != null ? `, HDOP ${num(g.hdop)}` : "") : "–"],
    ["Koordinat", g.lat != null ? `${g.lat.toFixed(5)}, ${g.lon.toFixed(5)}, ${fmtAge(g.fix_age_s || 0)} lalu` : "–"],
    ["Tombol darurat", [(t.type || "").toUpperCase(), t.last_press_age_s != null ? `ditekan ${fmtAge(t.last_press_age_s)} lalu` : "", t.noise_count ? `${t.noise_count} gangguan` : ""].filter(Boolean).join(", ") || "–"],
  ];
}
function renderDetail(s) {
  if (currentTab !== "detail") return;
  const parts = s ? vestParts(s) : PARTS.map((n) => [n, "", "–"]);
  const bad = parts.filter((x) => x[1] === "off");
  $("#d-bad").classList.toggle("hidden", !bad.length);
  $("#d-bad-list").innerHTML = bad.map((x) => devRow(x)).join("");
  $("#d-title").textContent = !s ? "Bagian vest" : bad.length ? "Lainnya" : "Tidak ada yang perlu diperiksa";
  $("#d-list").innerHTML = parts.filter((x) => x[1] !== "off").map(([name, state, text]) =>
    `<div class="row"><dt>${esc(name)}</dt><dd>${esc(text)}<span class="dot ${state}"></span></dd></div>`).join("");
  const now = !s ? [] : [
    s.alarm.active ? chip("Ada alarm yang belum ditangani", "bad") : "",
    s.mic.listening ? chip("Mikrofon vest sedang didengarkan", "warn") : "",
    s.talk && s.talk.active ? chip("Orang tua sedang bicara lewat vest", "warn") : "",
    s.recorder.active ? chip(`Merekam dataset, ${s.recorder.frames} frame`, "warn") : "",
  ].filter(Boolean);
  $("#d-now").innerHTML = now.join("");
  $("#d-now").classList.toggle("hidden", !now.length);
  $("#d-tech").innerHTML = (s ? techRows(s) : []).map(([k, v]) => `<div class="row"><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");
}
function renderStatus(s) {
  lastStatus = s;
  renderSpeed(s.net);
  if (Date.now() - lastSaved > SAVE_EVERY_MS) remember({ gps: s.gps, child: s.child });
  renderLive(s);
  renderDetail(s);
  if (window.renderVestParts) renderVestParts(s);
  renderStream(s);
  renderChild(s.child);
  const v = s.vision, h = s.host || {}, a = v.assist;
  $("#s-cputemp").textContent = num(h.cpu_temp_c);
  $("#s-host").textContent = h.cpu_temp_c == null ? "tidak terbaca" : h.cpu_temp_c >= 80 ? "terlalu panas" : h.cpu_temp_c >= 70 ? "hangat" : "normal";
  $("#s-vfps").textContent = v.paused || !v.model_ok ? "–" : num(v.fps);
  $("#s-dets").textContent = !v.enabled ? "nonaktif" : !v.model_ok ? "tidak berjalan" : v.paused ? "dihentikan sebentar"
    : v.detections.length ? v.detections.map((d) => `${d.label} ${(d.conf * 100).toFixed(0)}%`).join(", ")
    : [a && a.mode === "active" ? `oleh ${a.name}` : a && a.mode === "trial" ? "oleh vest, HP sedang diuji" : "oleh vest", v.saving ? "mode hemat" : ""].filter(Boolean).join(", ");
  updateMapPosition();
  if (currentTab === "camera") {
    const lat = v.latency_ms || {};
    const by = !a ? "" : a.mode === "active" ? ` oleh ${a.name}` : ` oleh vest${a.reason ? ` (${a.reason})` : ""}`;
    $("#cam-latency").textContent = `Deteksi${by} ${num(v.fps)} fps · ` + Object.entries(lat).map(([k, x]) => `${k} ${num(x)} ms`).join(" · ") +
      ` · preset: ${s.camera_preset}`;
    renderRecStatus(s.recorder);
  }
}

const locSource = (g) => g.src === "phone" ? "HP anak" + (g.acc_m != null ? ` ±${Math.round(g.acc_m)} m` : "")
  : "GPS vest" + (g.hdop != null ? `, HDOP ${g.hdop}` : "");
const CHILD_SEEN_S = 300;       // jauh dari vest, HP anak melapor tiap 2 menit
function renderChild(c) {
  c = c || { paired: false, unknown: true };
  const seen = online && c.seen_age_s != null && c.seen_age_s < CHILD_SEEN_S;
  const where = !online ? "vest offline" : !seen ? "tidak melapor" + (c.seen_age_s != null ? ` sejak ${fmtAge(c.seen_age_s)}` : "")
    : c.near ? "di dekat vest" : "tidak di dekat vest";
  $("#child-state").textContent = c.unknown ? "Belum ada data." : c.paired ? `${c.name} dipasangkan, ${where}.` : "Belum ada HP anak yang dipasangkan.";
  $("#child-remove").classList.toggle("hidden", !c.paired);
}
$("#child-remove").addEventListener("click", async () => {
  if (!confirm("Lepas HP anak? HP itu tidak bisa lagi mengirim lokasi dan tombol daruratnya tidak berfungsi.")) return;
  await act(() => api("/api/child", { method: "DELETE" }), "HP anak dilepas");
});

// ---------------- Alarm ----------------
let audioCtx = null;
function unlockAudio() { try { audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)(); audioCtx.resume(); } catch (e) {} }
document.addEventListener("click", unlockAudio, { once: true });
function beep(severity) {
  if (!audioCtx) return;
  const n = severity >= 3 ? 6 : severity === 2 ? 4 : 1;
  for (let i = 0; i < n; i++) {
    const o = audioCtx.createOscillator(), g = audioCtx.createGain();
    o.frequency.value = i % 2 ? 660 : 880;
    g.gain.value = 0.2;
    o.connect(g).connect(audioCtx.destination);
    const t = audioCtx.currentTime + i * 0.3;
    o.start(t); o.stop(t + 0.22);
  }
}
const isCall = (ev) => ["panic", "help_call", "distress"].includes(ev.type);   // sirenenya di call.js
let seenSeq = null;           // nomor urut kejadian terakhir yang sudah diketahui halaman ini (jam vest bisa mundur, nomor ini tidak)
function onEvent(ev) {
  if (ev.seq) seenSeq = Math.max(seenSeq || 0, ev.seq);
  if (!isCall(ev)) beep(ev.severity);
  if (ev.severity >= 2) { pushAlarm(ev); if (navigator.vibrate) navigator.vibrate([300, 100, 300]); }
  else toast(evLabel(ev) + (ev.data && ev.data.zone ? ": " + ev.data.zone : ""));
  if (currentTab === "history") loadHistory();
}
function evInfo(ev) {
  const d = ev.data || {}, out = [];
  if (d.label) out.push(`${d.label}${d.conf != null ? ` ${(d.conf * 100).toFixed(0)}%` : ""}`);
  if (d.with) out.push({ hr: "detak jantung tinggi", scream: "teriakan atau tangisan terdengar" }[d.with] || "benda tajam terlihat");
  if (d.source === "phone") out.push("dari HP anak" + (d.near === false ? ", tidak di dekat vest" : ""));
  if (d.via) out.push("lewat " + d.via);
  if (d.bpm) out.push(`${d.bpm} bpm`);
  if (d.zone) out.push(`Zona ${d.zone}`);
  if (d.pct != null) out.push(`Baterai ${d.pct}%`);
  if (d.reason) out.push(OFFLINE_LABEL[d.reason] || { lwt: "koneksi terputus", timeout: "tidak ada data" }[d.reason] || String(d.reason));
  if (d.what) out.push(d.what);
  if (d.unanswered) out.push("tidak dijawab, ada rekamannya");
  if (d.test || d.source === "web_test") out.push("uji");
  return out;
}
// Antrean pop-up: panggilan darurat dulu, lalu yang paling parah, lalu yang terbaru
let alarms = [], alarmShownAt = 0;
function pushAlarm(ev) {
  if (alarms.some((a) => a.id === ev.id)) return;
  alarms.push(ev);
  alarms.sort((a, b) => isCall(b) - isCall(a) || b.severity - a.severity || Date.parse(b.ts) - Date.parse(a.ts));
  renderAlarm();
}
// rekaman suara dan klip video kejadian selesai ±10 detik setelah alarm
function setClip(el, path) {
  el.classList.toggle("hidden", !path);
  if (path) { if (!el.src.endsWith("/" + path)) el.src = "/" + path; }
  else { el.pause(); el.removeAttribute("src"); }
}
function onClip({ id, audio, video }) {
  const ev = alarms.find((a) => a.id === id);
  if (!ev) return;
  if (audio) ev.audio = audio;
  if (video) ev.video = video;
  if (alarms[0] !== ev) return;
  // hanya yang baru datang: klip yang tadi gagal diputar jangan muncul lagi menutupi foto
  if (audio) setClip($("#alarm-audio"), audio);
  if (video) showVideo(ev);
}
const videoGone = () => online ? "Klip tidak bisa diputar. Mungkin sudah dihapus dari vest." : "Klip ada di vest. Bisa diputar setelah vest tersambung.";
function showClips(ev) {
  setClip($("#alarm-audio"), ev && ev.audio);
  showVideo(ev);
}
/** Klip menggantikan foto di pop-up; fotonya menjadi gambar sampul klip. */
function showVideo(ev) {
  const el = $("#alarm-video"), photo = ev && ev.snapshot;
  if (photo) el.poster = "/" + photo; else el.removeAttribute("poster");
  setClip(el, ev && ev.video);
  $("#alarm-photo").classList.toggle("hidden", !photo || !!ev.video);
  $("#alarm-video-msg").textContent = "";
}
$("#alarm-video").addEventListener("error", (e) => {
  if (!e.target.hasAttribute("src")) return;
  e.target.classList.add("hidden");
  $("#alarm-photo").classList.toggle("hidden", !$("#alarm-photo").hasAttribute("src"));
  $("#alarm-video-msg").textContent = videoGone();
});
function dropAlarm(id) { alarms = id === "*" ? [] : alarms.filter((a) => a.id !== id); renderAlarm(); }
function renderAlarm() {
  const ev = alarms[0], box = $("#alarm");
  box.classList.toggle("hidden", !ev);
  syncModal();
  if (!ev) { box.dataset.id = ""; showClips(null); return; }
  $("#alarm-more").classList.toggle("hidden", alarms.length < 2);
  $("#alarm-more").textContent = `${alarms.length - 1} kejadian lain menunggu`;
  if (box.dataset.id === ev.id) return;
  box.dataset.id = ev.id;
  alarmShownAt = performance.now();
  const hasLoc = ev.lat != null;
  $("#alarm-card").className = `alarm__card sev${ev.severity}`;
  $("#alarm-title").textContent = evLabel(ev);
  $("#alarm-time").textContent = new Date(ev.ts).toLocaleString("id-ID", { dateStyle: "medium", timeStyle: "medium" });
  const info = evInfo(ev);
  $("#alarm-detail").textContent = [info.join(" · "),
    hasLoc ? `Lokasi: ${ev.lat.toFixed(5)}, ${ev.lon.toFixed(5)}` : "Lokasi tidak tersedia"].filter(Boolean).join("\n");
  const img = $("#alarm-photo");
  if (ev.snapshot) img.src = "/" + ev.snapshot; else img.removeAttribute("src");
  showClips(ev);
  $("#alarm-maps").classList.toggle("hidden", !hasLoc);
  if (hasLoc) $("#alarm-maps").href = mapsUrl(ev.lat, ev.lon);
  $("#alarm-ack").focus({ preventScroll: true });
}
$("#alarm-photo").addEventListener("error", (e) => e.target.classList.add("hidden"));
// kartu baru saja berganti (alarm lain masuk): abaikan ketukan yang ditujukan ke kartu sebelumnya
const alarmTapOk = () => alarms.length && performance.now() - alarmShownAt > 500;
$("#alarm-ack").addEventListener("click", async () => {
  if (!alarmTapOk()) return;
  const id = alarms[0].id;
  if (!await once($("#alarm-ack"), () => act(() => api(`/api/events/${id}/ack`, { method: "POST" }), "Ditandai sudah ditangani"))) return;
  dropAlarm(id);
  if (currentTab === "history") loadHistory();
});
$("#alarm-close").addEventListener("click", () => { if (alarmTapOk()) dropAlarm(alarms[0].id); });
// Setelah tersambung: munculkan alarm yang terlewat, tutup yang sudah ditangani
async function syncAlarms() {
  const evs = await api("/api/events?limit=50").catch(() => null);
  if (!evs) return;
  remember({ events: evs });
  const newest = Math.max(0, ...evs.map((ev) => ev.seq));
  const since = seenSeq === null ? newest : seenSeq > newest ? 0 : seenSeq;      // halaman baru dibuka; database vest dibuat baru
  for (const ev of evs) {
    if (ev.acknowledged) dropAlarm(ev.id);
    else if (ev.severity >= 2 && ev.seq > since) pushAlarm(ev);
  }
  seenSeq = newest;
}

// ---------------- Peta ----------------
let map, posMarker, trackLine, zoneLayer, zoneMap, zoneMapLayer, zonePick;
let zones = [], zoneEditId = null;
const TILE = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_OPT = { maxZoom: 19, attribution: "© OpenStreetMap" };
/** [pusat, zoom]; tanpa lokasi = seluruh Indonesia. */
function mapStart(zoom) { const p = place(); return p ? [[p.lat, p.lon], zoom] : [[-2.5, 118], 4]; }
function initMap() {
  if (typeof L === "undefined") { toast("Peta gagal dimuat. Koordinat tetap tampil di bawah."); return; }
  if (!map) {
    map = L.map("map").setView(...mapStart(16));
    L.tileLayer(TILE, TILE_OPT).addTo(map);
    trackLine = L.polyline([], { color: "#08366a", weight: 4, opacity: .7 }).addTo(map);
    zoneLayer = L.layerGroup().addTo(map);
  }
  setTimeout(() => map.invalidateSize(), 50);
  loadTrack(); drawZones(zoneLayer);
  updateMapPosition(true);
}
function updateMapPosition(center) {
  const g = place(), badge = $("#map-badge"), c = (lastStatus || last || {}).child;
  setDot("#map-dot", !!g && g.live);
  badge.textContent = !g ? "Tanpa lokasi" : g.live ? "Live" : "Posisi terakhir";
  badge.className = "pill " + (g && g.live ? "pill--green" : "pill--grey");
  $("#map-src").textContent = [g ? "Sumber: " + locSource(g) : "", online && c && c.paired && !c.near ? "HP anak tidak di dekat vest" : ""].filter(Boolean).join(" · ");
  $("#map-info").textContent = g ? `${g.lat.toFixed(6)}, ${g.lon.toFixed(6)}` : "Posisi belum tersedia";
  $("#map-updated").textContent = !g ? "Menunggu lokasi" : g.live ? `Diperbarui ${fmtAge((Date.now() - g.at) / 1000)} yang lalu` : fmtWhen(g.at);
  $("#map-open").classList.toggle("hidden", !g);
  if (!g) { if (posMarker) { posMarker.remove(); posMarker = null; } return; }
  $("#map-open").href = mapsUrl(g.lat, g.lon);
  if (!map) return;
  const ll = [g.lat, g.lon];
  if (!posMarker) {
    posMarker = L.marker(ll, { icon: L.divIcon({ className: "child-pin", html: icon("pin"), iconSize: [30, 40], iconAnchor: [15, 40] }) }).addTo(map);
    center = true;
  }
  posMarker.setLatLng(ll);
  if (center) map.setView(ll);
}
async function loadTrack() {
  const pts = await api("/api/track?minutes=60").catch(() => []);
  if (trackLine) trackLine.setLatLngs(pts.map((p) => [p.lat, p.lon]));
}
async function drawZones(layer) {
  if (!layer) return [];
  zones = await api("/api/zones").catch(() => []);
  layer.clearLayers();
  zones.forEach((z) => L.circle([z.lat, z.lon], { radius: z.radius_m, color: z.active ? "#c92d2d" : "#888", weight: 2, fillOpacity: 0.12 })
    .bindTooltip(esc(z.name)).addTo(layer));
  return zones;
}

// ---------------- Zona ----------------
function initZoneMap() {
  if (typeof L !== "undefined" && !zoneMap) {
    zoneMap = L.map("zone-map").setView(...mapStart(15));
    L.tileLayer(TILE, TILE_OPT).addTo(zoneMap);
    zoneMapLayer = L.layerGroup().addTo(zoneMap);
    zoneMap.on("click", (e) => {
      $("#zone-lat").value = e.latlng.lat.toFixed(6);
      $("#zone-lon").value = e.latlng.lng.toFixed(6);
      previewZone();
    });
  }
  if (zoneMap) setTimeout(() => zoneMap.invalidateSize(), 50);
  loadZones();
}
function previewZone() {
  const lat = parseFloat($("#zone-lat").value), lon = parseFloat($("#zone-lon").value), r = parseFloat($("#zone-radius").value);
  if (zonePick) { zonePick.remove(); zonePick = null; }
  if (isNaN(lat) || isNaN(lon)) { $("#zone-center").textContent = "Belum dipilih"; return; }
  $("#zone-center").textContent = `${lat.toFixed(6)}, ${lon.toFixed(6)}`;
  if (zoneMap) zonePick = L.circle([lat, lon], { radius: r > 0 ? r : 100, color: "#08366a", dashArray: "4" }).addTo(zoneMap);
}
$("#zone-radius").addEventListener("input", previewZone);
function setZoneForm(z) {
  zoneEditId = z ? z.id : null;
  $("#zone-name").value = z ? z.name : "";
  $("#zone-radius").value = z ? z.radius_m : 200;
  $("#zone-lat").value = z ? z.lat : ""; $("#zone-lon").value = z ? z.lon : "";
  $("#zone-form-title").textContent = z ? "Ubah Zona Pemantauan" : "Tambah Zona Pemantauan";
  $("#zone-submit").textContent = z ? "Simpan Perubahan" : "Simpan Zona";
  $("#zone-cancel").classList.toggle("hidden", !z);
  previewZone();
  if (z) { $("#tab-zones").scrollTop = 0; if (zoneMap && zonePick) zoneMap.fitBounds(zonePick.getBounds(), { padding: [20, 20] }); }
}
$("#zone-cancel").addEventListener("click", () => setZoneForm(null));
async function loadZones() {
  if (zoneMapLayer) await drawZones(zoneMapLayer); else zones = await api("/api/zones").catch(() => []);
  $("#zone-list").innerHTML = zones.length ? zones.map((z) => `
    <article class="zone-card">
      <div class="zone-card__top"><div><p class="zone-card__name">${esc(z.name)}</p><p class="zone-card__radius">Radius ${esc(z.radius_m)} m</p></div>
        <button type="button" class="pill ${z.active ? "pill--green" : "pill--grey"}" data-zone="${z.id}" data-do="toggle" aria-pressed="${!!z.active}"${isMonitor() ? " disabled" : ""}>${z.active ? "Aktif" : "Nonaktif"}</button></div>
      <div class="zone-card__foot"><span>${z.lat.toFixed(5)}, ${z.lon.toFixed(5)}</span>
        <span class="admin-only"><button type="button" class="mini-btn" data-zone="${z.id}" data-do="edit">${icon("edit", "ic-13")}Edit</button>
          <button type="button" class="mini-btn mini-btn--danger" data-zone="${z.id}" data-do="delete">${icon("trash", "ic-13")}Hapus</button></span></div>
    </article>`).join("") : `<p class="empty">${online ? "Belum ada zona tersimpan." : "Zona tampil setelah vest tersambung."}</p>`;
}
$("#zone-list").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-zone]");
  const z = b && zones.find((x) => String(x.id) === b.dataset.zone);
  if (!z) return;
  if (b.dataset.do === "edit") { setZoneForm(z); return; }
  if (b.dataset.do === "delete") {
    if (!confirm(`Hapus zona "${z.name}"?`)) return;
    if (await act(() => api(`/api/zones/${z.id}`, { method: "DELETE" }), "Zona dihapus") && zoneEditId === z.id) setZoneForm(null);
  } else {
    await once(b, () => act(() => api(`/api/zones/${z.id}`, { method: "PUT", body: { active: !z.active } }), `Zona ${z.name} ${z.active ? "dinonaktifkan" : "diaktifkan"}`));
  }
  loadZones();
});
$("#zone-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = { name: $("#zone-name").value.trim(), radius_m: parseFloat($("#zone-radius").value),
    lat: parseFloat($("#zone-lat").value), lon: parseFloat($("#zone-lon").value) };
  if (!body.name) return toast("Isi nama zona dulu");
  if (!(body.radius_m >= 10 && body.radius_m <= 50000)) return toast("Radius harus 10 sampai 50000 m");
  if (isNaN(body.lat) || isNaN(body.lon)) return toast("Ketuk peta untuk memilih titik pusat");
  const id = zoneEditId;
  if (await once($("#zone-submit"), () => act(() => api(id == null ? "/api/zones" : `/api/zones/${id}`, { method: id == null ? "POST" : "PUT", body }), "Zona disimpan"))) {
    setZoneForm(null);
    loadZones();
  }
});

// ---------------- Riwayat ----------------
async function loadHistory() {
  const type = $("#hist-type").value;
  if (!online) drawHistory(type);                 // yang tersimpan dulu, supaya tidak kosong selama menunggu vest
  let evs;
  try { evs = await api(`/api/events?limit=100${type ? "&type=" + type : ""}`); }
  catch (e) {
    if (online) $("#hist-list").innerHTML = `<p class="empty">Riwayat gagal dimuat: ${esc(errText(e))}</p>`;
    else drawHistory(type);
    return;
  }
  if (type === $("#hist-type").value) drawHistory(type, evs);
}
/** Tanpa `evs` = kejadian terakhir yang tersimpan di HP ini. */
function drawHistory(type, evs) {
  const saved = !evs;
  if (saved) evs = ((last && last.events) || []).filter((ev) => !type || ev.type === type);
  $("#hist-saved").classList.toggle("hidden", !saved || !evs.length);
  if (saved && last) $("#hist-saved").textContent = `${evs.length} kejadian terakhir yang tersimpan di HP ini. Foto dan klip tampil setelah vest tersambung.`;
  $("#hist-list").innerHTML = evs.length ? evs.map((ev) => {
    const hasLoc = ev.lat != null;
    return `<article class="event sev${Number(ev.severity)}">
      <div class="event__strip"></div>
      <div class="event__body">
        <div class="event__main">
          ${ev.snapshot && !saved ? `<a class="event__thumb" href="/${esc(ev.snapshot)}" target="_blank" rel="noopener"><img loading="lazy" src="/${esc(ev.snapshot)}" alt="Foto kejadian"></a>` : ""}
          <div>
            <div class="event__head"><p class="event__title">${esc(evLabel(ev))}</p>
              <span class="pill ${ev.acknowledged ? "pill--green" : "pill--grey"}">${ev.acknowledged ? "Ditangani" : "Belum ditangani"}</span></div>
            <p class="event__date">${new Date(ev.ts).toLocaleString("id-ID", { dateStyle: "medium", timeStyle: "short" })}</p>
            <p class="event__key">${esc(evInfo(ev).join(" · "))}</p>
            ${ev.audio ? `<audio class="clip" controls preload="none" src="/${esc(ev.audio)}"></audio>` : ""}
            <p class="event__coord">${hasLoc ? `${ev.lat.toFixed(5)}, ${ev.lon.toFixed(5)} (${esc(ev.loc_src)})` : "lokasi tidak ada"}</p>
          </div>
        </div>
        ${ev.video && !saved ? `<video class="clip clip--video" controls preload="none" playsinline aria-label="Klip kejadian" src="/${esc(ev.video)}"${ev.snapshot ? ` poster="/${esc(ev.snapshot)}"` : ""}></video>` : ""}
        <div class="event__foot">
          ${ev.notified ? `<span class="pill pill--tele">Telegram ${icon("check", "ic-13")}</span>` : ""}
          ${ev.acknowledged ? "" : `<button type="button" class="btn btn--sm" data-ack="${esc(ev.id)}">Tandai ditangani</button>`}
          ${hasLoc ? `<a class="link-btn" href="${mapsUrl(ev.lat, ev.lon)}" target="_blank" rel="noopener">${icon("open", "ic-13")}Buka Maps</a>` : ""}
        </div>
      </div>
    </article>`;
  }).join("") : `<p class="empty">${saved && !last ? "Riwayat tampil setelah vest tersambung." : "Tidak ada aktivitas untuk filter ini."}</p>`;
}
$("#hist-type").addEventListener("change", loadHistory);
// rekaman yang tidak tersimpan di HP ini hanya bisa diputar saat vest tersambung
$("#hist-list").addEventListener("error", (e) => {
  const why = { AUDIO: online ? "Rekaman sudah dihapus dari vest." : "Rekaman ada di vest.", VIDEO: videoGone() }[e.target.tagName];
  if (why) e.target.replaceWith(Object.assign(document.createElement("p"), { className: "note", textContent: why }));
}, true);
$("#hist-refresh").addEventListener("click", async () => { await loadHistory(); toast("Riwayat dimuat ulang"); });
$("#hist-ackall").addEventListener("click", () => once($("#hist-ackall"), async () => {
  await act(async () => {
    const r = await api("/api/events/ack_all", { method: "POST" });
    if (!r.call_kept) dropAlarm("*");
    toast(r.call_kept ? "Ditandai, kecuali panggilan darurat yang masih berjalan" : "Semua kejadian ditandai ditangani");
  });
  await loadHistory();
}));
$("#hist-list").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-ack]");
  if (!b) return;
  if (await once(b, () => act(() => api(`/api/events/${b.dataset.ack}/ack`, { method: "POST" }), "Ditandai sudah ditangani"))) dropAlarm(b.dataset.ack);
  loadHistory();
});

// ---------------- Kamera ----------------
const STREAM_CTRL = [
  ["framesize", "select", ["QQVGA", "QVGA", "CIF", "VGA", "SVGA"], ["160×120", "320×240", "400×296", "640×480", "800×600"]],
  ["fps", "range", 1, 25, 1],
];
const SENSOR_CTRL = [
  ["quality", "range", 4, 63, 1], ["brightness", "range", -2, 2, 1], ["contrast", "range", -2, 2, 1],
  ["saturation", "range", -2, 2, 1], ["sharpness", "range", -2, 2, 1],
  ["awb", "check"], ["wb_mode", "select", [0, 1, 2, 3, 4], ["auto", "sunny", "cloudy", "office", "home"]],
  ["aec", "check"], ["aec_value", "range", 0, 1200, 10], ["ae_level", "range", -2, 2, 1],
  ["agc", "check"], ["agc_gain", "range", 0, 30, 1], ["gainceiling", "range", 0, 6, 1],
  ["hmirror", "check"], ["vflip", "check"], ["lenc", "check"], ["bpc", "check"], ["wpc", "check"],
  ["raw_gma", "check"], ["dcw", "check"],
];
const PRE_CTRL = [
  ["enabled", "check"], ["rotate", "select", [0, 90, 180, 270]], ["flip", "select", ["none", "h", "v"]],
  ["brightness", "range", -100, 100, 1], ["contrast", "range", 0.5, 2, 0.05], ["saturation", "range", 0, 2, 0.05],
  ["gamma", "range", 0.5, 2.5, 0.05], ["clahe", "check"], ["clahe_clip", "range", 0.5, 8, 0.1],
  ["sharpen", "range", 0, 1, 0.05], ["denoise", "check"], ["roi", "text"],
];

const CTRL_LABEL = {
  on: "Boleh membantu", speed: "Kinerja", when: "Kapan membantu", battery: "Berhenti bila baterai di bawah (%)", heat: "Berhenti bila suhu baterai (°C)",
  framesize: "Resolusi", fps: "Fps paling tinggi", quality: "Kompresi JPEG (kecil = bagus)", brightness: "Kecerahan", contrast: "Kontras", saturation: "Saturasi",
  sharpness: "Ketajaman", awb: "White balance otomatis", wb_mode: "Mode white balance", aec: "Eksposur otomatis", aec_value: "Nilai eksposur",
  ae_level: "Tingkat eksposur", agc: "Gain otomatis", agc_gain: "Nilai gain", gainceiling: "Batas gain", hmirror: "Cermin horizontal",
  vflip: "Balik vertikal", lenc: "Koreksi lensa", bpc: "Koreksi piksel hitam", wpc: "Koreksi piksel putih", raw_gma: "Gamma sensor", dcw: "Perkecil gambar (DCW)",
  enabled: "Aktifkan pra-pemrosesan", rotate: "Putar (derajat)", flip: "Balik gambar", gamma: "Gamma", clahe: "Kontras adaptif (CLAHE)",
  clahe_clip: "Batas CLAHE", sharpen: "Pertajam", denoise: "Kurangi derau", roi: "Area gambar: kiri, atas, lebar, tinggi (0 sampai 1)",
};

function buildControls(container, defs, values, onChange) {
  container.innerHTML = "";
  defs.forEach(([key, kind, a, b, c]) => {
    const row = document.createElement("div");
    row.className = "ctrl";
    const v = values[key];
    let input;
    if (kind === "range") {
      input = Object.assign(document.createElement("input"), { type: "range", min: a, max: b, step: c, value: v ?? 0 });
    } else if (kind === "check") {
      input = Object.assign(document.createElement("input"), { type: "checkbox", className: "switch", checked: !!v });
    } else if (kind === "select") {
      input = document.createElement("select");
      a.forEach((opt, i) => input.add(new Option(b ? b[i] : opt, opt)));
      input.value = v;
    } else {
      input = Object.assign(document.createElement("input"), { type: "text", placeholder: "0.1,0.1,0.8,0.8", value: Array.isArray(v) ? v.join(",") : "" });
    }
    const out = document.createElement("output");
    out.textContent = kind === "range" ? v ?? "–" : "";
    const label = Object.assign(document.createElement("span"), { className: "ctrl__label", textContent: CTRL_LABEL[key] || key, title: key });
    input.setAttribute("aria-label", CTRL_LABEL[key] || key);
    if (kind === "range") row.append(label, out, input); else row.append(label, input);
    const ev = kind === "text" ? "change" : "input";
    input.addEventListener(ev, () => {
      let val;
      if (kind === "range") { val = parseFloat(input.value); out.textContent = val; }
      else if (kind === "check") val = input.checked ? (container.id === "sensor-controls" ? 1 : true) : (container.id === "sensor-controls" ? 0 : false);
      else if (kind === "select") val = isNaN(Number(input.value)) ? input.value : Number(input.value);
      else val = input.value.trim() ? input.value.split(",").map(Number) : null;
      onChange(key, val);
    });
    container.append(row);
  });
}
function debounced(sender) {
  let pending = {}, timer = null;
  return (key, val) => {
    pending[key] = val;
    clearTimeout(timer);
    timer = setTimeout(() => { const p = pending; pending = {}; sender(p); }, 300);
  };
}
const names = (obj) => Object.keys(obj || {}).map((k) => CTRL_LABEL[k] || k).join(", ");
const sensorSender = (msg) => debounced(async (p) => {
  try {
    const r = await api("/api/camera/sensor", { method: "PUT", body: p });
    $(msg).textContent = names(r.errors) ? `Ditolak kamera: ${names(r.errors)}` : `Terkirim ke kamera: ${names(r.applied)}`;
  } catch (e) { $(msg).textContent = "Gagal: " + errText(e); }
});
const sendSensor = sensorSender("#sensor-msg"), sendStream = sensorSender("#stream-msg");
const sendPre = debounced(async (p) => {
  try { await api("/api/camera/preprocess", { method: "PUT", body: p }); $("#pre-msg").textContent = "Diterapkan"; }
  catch (e) { $("#pre-msg").textContent = "Gagal: " + errText(e); }
});
let oldCamera = false;      // firmware kamera belum mengenal "fps"
function renderStream(s) {
  $("#stream-now").textContent = !s ? "" : !s.camera.online ? "Kamera offline. Pengaturan dikirim saat kamera tersambung lagi."
    : oldCamera ? "Firmware kamera perlu diperbarui ke 3.2.0 supaya fps bisa diatur."
    : `Sekarang ${num(s.stream.fps)} fps` + (s.camera.dropped ? `, ${s.camera.dropped} frame dibuang. Bila terus bertambah, turunkan resolusi atau fps.` : ".");
}
async function loadCamera() {
  if (!online && !$("#sensor-controls").children.length) {      // tampil lengkap, nilainya masih kosong
    buildControls($("#stream-controls"), STREAM_CTRL, {}, sendStream);
    buildControls($("#sensor-controls"), SENSOR_CTRL, {}, sendSensor);
    buildControls($("#pre-controls"), PRE_CTRL, {}, sendPre);
    $("#sensor-msg").textContent = $("#pre-msg").textContent = "";
  }
  const [sensor, pre, presets] = await Promise.all([api("/api/camera/sensor"), api("/api/camera/preprocess"), api("/api/camera/presets")]);
  buildControls($("#stream-controls"), STREAM_CTRL, sensor.sensor, sendStream);
  oldCamera = !!sensor.esp_state && !("fps" in sensor.esp_state);
  renderStream(lastStatus);
  buildControls($("#sensor-controls"), SENSOR_CTRL, sensor.sensor, sendSensor);
  buildControls($("#pre-controls"), PRE_CTRL, pre, sendPre);
  $("#sensor-msg").textContent = sensor.esp_state ? "Parameter kamera diterima" : "Belum ada data parameter dari kamera";
  const sel = $("#preset-select");
  sel.innerHTML = "";
  presets.presets.forEach((p) => sel.add(new Option(p.name, p.name)));
  sel.value = presets.active;
  if (sel.selectedIndex < 0) sel.selectedIndex = 0;       // preset yang aktif sudah dihapus
  renderRecStatus(lastStatus?.recorder);
}
const presetPath = (name) => `/api/camera/presets/${encodeURIComponent(name)}`;
const presetAct = (fn, okMsg) => once(["apply", "reset", "delete", "save"].map((x) => $(`#preset-${x}`)), async () => { if (await act(fn, okMsg)) await act(loadCamera); });
$("#preset-apply").addEventListener("click", () => presetAct(() => api(`${presetPath($("#preset-select").value)}/apply`, { method: "POST" }), "Preset diterapkan"));
$("#preset-save").addEventListener("click", () => {
  const name = $("#preset-name").value.trim();
  if (!name) return toast("Isi nama preset dulu");
  presetAct(async () => { await api("/api/camera/presets", { method: "POST", body: { name } }); $("#preset-name").value = ""; }, "Preset disimpan");
});
$("#preset-delete").addEventListener("click", () => {
  const name = $("#preset-select").value;
  if (confirm(`Hapus preset ${name}?`)) presetAct(() => api(presetPath(name), { method: "DELETE" }), "Preset dihapus");
});
$("#preset-reset").addEventListener("click", () => {
  if (confirm("Kembalikan pengaturan kamera ke default?")) presetAct(() => api("/api/camera/reset", { method: "POST" }), "Kembali ke default");
});

// rekam dataset
function renderRecStatus(r) {
  if (!r) return;
  $("#rec-status").textContent = r.active ? `Merekam ${r.session}: ${r.frames} frame, ${num(r.fps)} fps` :
    (r.session ? `Terakhir: ${r.session}, ${r.frames} frame, ${num(r.fps)} fps` : "");
  $("#rec-start").disabled = r.active; $("#rec-stop").disabled = !r.active;
}
$("#rec-start").addEventListener("click", async () => {
  const f = new FormData($("#rec-form"));
  const body = Object.fromEntries(f.entries());
  body.pause_detector = $("#rec-form").pause_detector.checked;
  try { renderRecStatus(await api("/api/record/start", { method: "POST", body })); } catch (e) { toast("Gagal: " + errText(e)); }
});
$("#rec-stop").addEventListener("click", async () => {
  try { const r = await api("/api/record/stop", { method: "POST" }); renderRecStatus({ ...r, active: false }); toast(`Rekaman selesai: ${r.frames} frame, ${r.duration_s} s`); }
  catch (e) { toast("Gagal: " + errText(e)); }
});

// ---------------- Pengaturan ----------------
let settings = null;            // yang sedang berlaku di vest; null = belum pernah dibaca
const settingInputs = () => $$("#settings-form input, #settings-form select");
const unsaved = () => settingInputs().some((el) => el._touched);
const cooldownFields = (c) => Object.entries(c).map(([k, v]) =>
  `<div class="field"><label for="cd-${esc(k)}">${esc(TYPE_LABEL[k] || k)}</label><input id="cd-${esc(k)}" type="number" min="0" max="86400" data-cooldown="${esc(k)}" value="${esc(v)}"></div>`).join("");
function renderUnsaved() {
  const on = unsaved();
  $("#settings-dirty").classList.toggle("hidden", !on);
  $("#settings-sub").textContent = on ? "Belum disimpan" : "";
}
/** Isi formulir dari `settings`; kolom yang sedang diisi pengguna (mis. saat vest offline) tidak ditimpa. */
function fillSettings() {
  const s = settings || { alerts: { cooldown_s: { panic: "", weapon: "", hr_high: "", hr_low: "", zone_enter: "" } } };
  $$("#settings-form [name]").forEach((el) => {
    if (el._touched) return;
    const [sec, key] = el.name.split(".");
    const v = s[sec]?.[key];
    if (el.type === "checkbox") el.checked = !!v;
    else el.value = Array.isArray(v) ? v.join(",") : (v ?? "");
  });
  const typed = Object.fromEntries($$("[data-cooldown]").filter((el) => el._touched).map((el) => [el.dataset.cooldown, el.value]));
  $("#cooldowns").innerHTML = cooldownFields({ ...s.alerts.cooldown_s, ...typed });
  $$("[data-cooldown]").forEach((el) => { el._touched = el.dataset.cooldown in typed; });
}
async function loadSettings() {
  if (!settings) fillSettings();
  settings = await api("/api/settings");
  fillSettings();
}
function settled() {
  settingInputs().forEach((el) => { el._touched = false; el.removeAttribute("aria-invalid"); });
  renderUnsaved();
}
$("#settings-form").addEventListener("input", (e) => {
  e.target._touched = true;
  e.target.removeAttribute("aria-invalid");
  $("#settings-msg").textContent = "";
  renderUnsaved();
});
$("#settings-revert").addEventListener("click", () => { settled(); fillSettings(); $("#settings-msg").textContent = ""; toast("Perubahan dibatalkan"); });
$("#settings-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const body = {};
  $$("#settings-form [name]").forEach((el) => {
    const [sec, key] = el.name.split(".");
    body[sec] = body[sec] || {};
    body[sec][key] = el.type === "checkbox" ? el.checked : el.value;
  });
  body.alerts = { cooldown_s: {} };
  $$("[data-cooldown]").forEach((el) => body.alerts.cooldown_s[el.dataset.cooldown] = Number(el.value));
  once($$("#settings-form [type=submit]"), async () => {
    const msg = $("#settings-msg");
    try {
      if (!settings) throw new Error("Vest offline, belum tersimpan");    // kolom lain masih kosong
      await api("/api/settings", { method: "PUT", body });
      settled();
      await loadSettings().catch(() => {});
      msg.textContent = "Tersimpan di vest."; toast("Pengaturan disimpan ke vest");
    } catch (err) {
      msg.textContent = "Gagal: " + errText(err); toast("Gagal: " + errText(err));
      const wrong = rejected(err).map(settingField).filter(Boolean);
      wrong.forEach((el) => el.setAttribute("aria-invalid", "true"));
      if (wrong[0]) { wrong[0].focus({ preventScroll: true }); wrong[0].scrollIntoView({ block: "center" }); }     // jangan tertutup bilah "belum disimpan"
    }
  });
});
/** Nama kolom yang ditolak vest. */
function rejected(e) { try { return JSON.parse(e.message).fields || []; } catch (_) { return []; } }
async function test(path, body) {
  try { const r = await api(path, { method: "POST", body: body || {} }); $("#test-msg").textContent = "OK" + (r && r.type ? ": " + (TYPE_LABEL[r.type] || r.type) : ""); }
  catch (e) { $("#test-msg").textContent = "Gagal: " + errText(e); }
}
async function loadTestSounds() {
  try {
    const list = await api("/api/sounds");
    const sel = $("#test-sound"), cur = sel.value;
    sel.innerHTML = list.map((s) => `<option value="${esc(s.id)}">${esc(s.builtin ? s.label : s.label + " (buatan sendiri)")}</option>`).join("");
    if (list.some((s) => s.id === cur)) sel.value = cur;
  } catch (e) { /* biarkan opsi bawaan */ }
}
$("#test-speaker").addEventListener("click", () => once($("#test-speaker"), async () => {
  const msg = $("#test-msg");
  msg.textContent = "Memutar suara uji…";
  try {
    const r = await api("/api/test/speaker", { method: "POST", body: { sound: $("#test-sound").value } });
    const v = r.volume || {};
    const vol = v.volume_pct != null ? ` · volume ${v.volume_pct}% (${v.control})` : (v.error ? ` · volume gagal: ${v.error}` : "");
    msg.textContent = `Speaker OK: ${r.sound} diputar ${r.duration_s} s di ${r.card || r.device}${vol}. Pastikan suaranya terdengar.`;
  } catch (e) { msg.textContent = "Speaker gagal: " + errText(e); }
}));
$("#test-telegram").addEventListener("click", (e) => once(e.currentTarget, () => test("/api/test/telegram")));
$("#test-event-btn").addEventListener("click", (e) => once(e.currentTarget, () => test("/api/test/event", { type: $("#test-event").value })));

// ---------------- Notifikasi HP (Web Push) ----------------
// Vest mengirim notifikasi untuk setiap event yang memunculkan pop-up alarm (severity >= 2, lihat onEvent).
const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { /* mode privat */ } return null; };
function b64uBytes(s) {
  const b = atob((s + "===".slice((s.length + 3) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(b, (c) => c.charCodeAt(0));
}
function pushSupport() {
  if (IN_APK) return "Alarm diterima langsung oleh aplikasi GUIDEO. Atur di menu Perangkat → Pengaturan aplikasi. Bila dulu memakai GUIDEO di browser HP ini, matikan notifikasinya di sana supaya alarm tidak muncul dua kali.";
  if (!window.isSecureContext) return "Buka aplikasi lewat alamat https (Tailscale Funnel) agar notifikasi bisa diaktifkan.";
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    return /iPhone|iPad/.test(navigator.userAgent)
      ? "iPhone: pasang aplikasi ke layar utama (Bagikan → Tambah ke Layar Utama), lalu buka dari ikon itu."
      : "Browser ini tidak mendukung notifikasi push.";
  }
  return "";
}
async function pushSub() {
  const reg = await navigator.serviceWorker.ready;
  return { reg, sub: await reg.pushManager.getSubscription() };
}
function sameKey(sub, key) {
  const k = sub.options && sub.options.applicationServerKey;
  if (!k) return true;
  const a = new Uint8Array(k), b = b64uBytes(key);
  return a.length === b.length && a.every((x, i) => x === b[i]);
}
// langganan HP ini (dibuat bila belum ada / kunci vest berganti) lalu didaftarkan ke vest
async function pushRegister(info, create) {
  let { reg, sub } = await pushSub();
  if (sub && !sameKey(sub, info.public_key)) { await sub.unsubscribe(); sub = null; }
  if (!sub && create) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64uBytes(info.public_key) });
  if (sub) await api("/api/push/subscribe", { method: "POST", body: sub.toJSON() });
  return sub;
}
async function pushRefresh() {
  const st = $("#push-state"), on = $("#push-on"), off = $("#push-off");
  const why = pushSupport();
  if (why) { st.textContent = why; on.disabled = true; return; }
  try {
    const info = await api("/api/push");
    const { sub } = await pushSub();
    const active = !!sub && Notification.permission === "granted" && info.enabled;
    on.classList.toggle("hidden", active);
    off.classList.toggle("hidden", !active);
    on.disabled = !info.enabled;
    st.textContent = !info.enabled ? "Notifikasi HP nonaktif di vest."
      : Notification.permission === "denied" ? "Izin notifikasi diblokir. Buka pengaturan situs/aplikasi di HP, izinkan notifikasi, lalu tekan Aktifkan."
      : `${active ? "Aktif di HP ini" : "Belum aktif di HP ini"} · ${info.devices} HP terdaftar`
        + (info.pending ? ` · ${info.pending} notifikasi menunggu internet` : "");
  } catch (e) { st.textContent = "Gagal memeriksa: " + errText(e); }
}
async function pushEnable() {
  const why = pushSupport();
  if (why) throw new Error(why);
  if (await Notification.requestPermission() !== "granted") throw new Error("izin notifikasi tidak diberikan");
  const info = await api("/api/push");
  if (!info.enabled) throw new Error("notifikasi HP nonaktif di vest");
  await pushRegister(info, true);
  store("guideo_push", "1");
}
// tiap aplikasi dibuka: daftarkan ulang HP yang pernah mengaktifkan (mis. setelah DB/kunci vest berganti)
async function pushResync() {
  if (store("guideo_push") !== "1" || pushSupport() || Notification.permission !== "granted") return;
  try {
    const info = await api("/api/push");
    if (info.enabled) await pushRegister(info, true);
  } catch (_) { /* dicoba lagi saat aplikasi dibuka berikutnya */ }
}
$("#push-on").addEventListener("click", async () => { await act(pushEnable, "Notifikasi HP aktif"); pushRefresh(); });
$("#push-off").addEventListener("click", async () => {
  await act(async () => {
    const { sub } = await pushSub();
    if (sub) {
      await api("/api/push/unsubscribe", { method: "POST", body: { endpoint: sub.endpoint } });
      await sub.unsubscribe();
    }
    store("guideo_push", "0");
  }, "Notifikasi HP dimatikan di HP ini");
  pushRefresh();
});
// uji: ke HP ini bila sudah aktif, selain itu ke semua HP terdaftar
$("#push-test").addEventListener("click", async () => {
  await act(async () => {
    const sub = pushSupport() ? null : (await pushSub()).sub;
    const r = await api("/api/push/test", { method: "POST", body: { endpoint: sub ? sub.endpoint : null } });
    toast(`Uji terkirim ke ${r.sent} HP` + (r.failed ? `, gagal ${r.failed} (${r.errors[0] || ""})` : "")
      + (r.removed ? `, ${r.removed} langganan kedaluwarsa dihapus` : ""));
  });
  pushRefresh();
});
// notifikasi diketuk -> tampilkan pop-up alarm event itu (bila belum ditangani)
async function openAlarm(id) {
  if (!id) return;
  const evs = await api("/api/events?limit=50").catch(() => null);
  const ev = evs && evs.find((x) => x.id === id);
  if (!ev) return;
  showTab("live");
  if (!ev.acknowledged && ev.severity >= 2) pushAlarm(ev);
  else toast(`${evLabel(ev)}: sudah ditangani`);
}
let pendingAlarm = new URLSearchParams(location.search).get("alarm");
if (pendingAlarm) history.replaceState(null, "", location.pathname);
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.addEventListener("message", (m) => {
    if (!m.data || m.data.type !== "open_alarm") return;
    if (started) openAlarm(m.data.id); else pendingAlarm = m.data.id;
  });
}

// ---------------- Mulai ----------------
// Beranda langsung tampil walau vest mati; masuk baru diminta setelah vest terjangkau.
let started = false;
function start() {
  if (started) { refreshTab(); return; } // login ulang setelah sesi habis
  started = true;
  connectWs();
  if (pendingAlarm) { openAlarm(pendingAlarm); pendingAlarm = null; }
  pushResync();
}
async function boot() {
  for (;;) {
    try {
      if (await checkAuth()) start();
      return;
    } catch (e) {
      loseVest();
      setOnline(false);
      await sleep(3000);
    }
  }
}
document.addEventListener("DOMContentLoaded", () => {
  if ("serviceWorker" in navigator) {
    // APK menyimpan berkas dashboard sendiri
    if (IN_APK) navigator.serviceWorker.getRegistrations().then((all) => all.forEach((x) => x.unregister())).catch(() => {});
    else navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  setOnline(false);
  showTab(currentTab);
  renderDisconnected();
  boot();
});
