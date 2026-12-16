/* SERVER TIRUAN untuk demo desain. Bukan bagian aplikasi asli; tidak perlu diedit saat mendesain ulang.
 * Menggantikan fetch("/api/...") dan WebSocket dengan data simulasi + panel "DEMO" untuk memicu keadaan. */
"use strict";
(() => {
  const D = window.DEMO_DATA;
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const now = () => Date.now();
  const iso = (msAgo = 0) => new Date(now() - msAgo).toISOString();
  const MIN = 60000, POS = [-6.17540, 106.82715]; // lokasi contoh: Monas, Jakarta
  const ALARM = new Set(["panic", "weapon", "hr_high", "hr_low"]);
  const SEV = D.severity;
  const t0 = now();

  // ---------- gambar kamera simulasi ----------
  const cv = document.createElement("canvas"); cv.width = 320; cv.height = 240;
  const g = cv.getContext("2d");
  function person(x, y, h, c) {
    g.fillStyle = "rgba(0,0,0,.25)"; g.beginPath(); g.ellipse(x, y, h * .2, h * .05, 0, 0, 7); g.fill();
    g.fillStyle = "#26303d"; g.fillRect(x - h * .09, y - h * .48, h * .08, h * .48); g.fillRect(x + h * .01, y - h * .48, h * .08, h * .48);
    g.fillStyle = c; g.beginPath(); g.roundRect(x - h * .14, y - h * .84, h * .28, h * .42, h * .06); g.fill();
    g.fillStyle = "#b98a68"; g.beginPath(); g.arc(x, y - h * .92, h * .085, 0, 7); g.fill();
  }
  function knifeBox(t) { const x = 178 + Math.sin(t) * 5; return [x, 128, x + 46, 158]; }
  function scene(t, weapon, annotate) {
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.fillStyle = "#9fb6c9"; g.fillRect(0, 0, 320, 240);
    g.setTransform(1.06, 0, 0, 1.06, -10 + Math.sin(t * 1.3) * 5, -8 + Math.abs(Math.sin(t * 2.6)) * 4);
    g.fillStyle = "#7d8794"; g.fillRect(-10, 50, 110, 80); g.fillStyle = "#8f8477"; g.fillRect(225, 30, 120, 100);
    g.fillStyle = "#59636f";
    for (let i = 0; i < 4; i++) for (let j = 0; j < 2; j++) { g.fillRect(6 + i * 23, 62 + j * 27, 13, 16); g.fillRect(236 + i * 23, 45 + j * 32, 13, 19); }
    g.fillStyle = "#4e7a51"; for (const x of [112, 135, 205]) { g.beginPath(); g.arc(x, 100, 19, 0, 7); g.fill(); g.fillRect(x - 2, 110, 4, 22); }
    g.fillStyle = "#71757c"; g.fillRect(-20, 126, 370, 130);
    g.fillStyle = "#a5a29b"; g.beginPath(); g.moveTo(145, 126); g.lineTo(178, 126); g.lineTo(285, 250); g.lineTo(25, 250); g.fill();
    g.strokeStyle = "#8d8a84"; g.lineWidth = 1;
    for (let i = 0; i < 6; i++) { const p = ((i + t * .8) % 6) / 6, y = 126 + p * p * 120, w = 16 + p * p * 115; g.beginPath(); g.moveTo(160 - w, y); g.lineTo(160 + w, y); g.stroke(); }
    person(128 + Math.sin(t * .3) * 14, 150, 42, "#c7704e");
    if (weapon) {
      person(190, 218, 124, "#3d3f46");
      const [x1, y1, x2, y2] = knifeBox(t);
      g.fillStyle = "#e4e8ec"; g.beginPath(); g.moveTo(x1 + 16, y1 + 14); g.lineTo(x2 - 2, y1 + 3); g.lineTo(x1 + 20, y1 + 22); g.fill();
      g.fillStyle = "#3a2a20"; g.fillRect(x1 + 4, y1 + 16, 15, 8);
    } else person(216, 168, 62, "#4b7fa8");
    g.setTransform(1, 0, 0, 1, 0, 0);
    if (weapon && annotate) {
      const [x1, y1, x2, y2] = knifeBox(t);
      g.strokeStyle = "#ff3b30"; g.lineWidth = 2; g.strokeRect(x1, y1, x2 - x1, y2 - y1);
      g.fillStyle = "#ff3b30"; g.font = "11px sans-serif"; g.fillText("pisau 0.87", x1, y1 - 3);
    }
    g.fillStyle = "rgba(0,0,0,.5)"; g.fillRect(0, 226, 96, 14);
    g.fillStyle = "#fff"; g.font = "9px sans-serif"; g.fillText("VIDEO SIMULASI", 5, 236);
  }
  const frameBlob = () => new Promise((r) => cv.toBlob(r, "image/jpeg", .8));
  function snapUrl(weapon) {
    scene(3, weapon, weapon);
    const b = atob(cv.toDataURL("image/jpeg", .85).split(",")[1]);
    return URL.createObjectURL(new Blob([Uint8Array.from(b, (c) => c.charCodeAt(0))], { type: "image/jpeg" }));
  }
  const SNAP = { weapon: snapUrl(true), plain: snapUrl(false) };

  // ---------- data ----------
  let nid = 1;
  const mkEvent = (type, ago, data = {}, x = {}) => ({ id: "demo" + nid++, ts: iso(ago), type, severity: SEV[type] ?? 1, data,
    lat: POS[0] + nid * .00012, lon: POS[1] - nid * .0001, loc_src: "gps",
    snapshot: type === "weapon" ? "snapshots/weapon" : type === "panic" ? "snapshots/plain" : null,
    notified: !["gps_lost"].includes(type), acknowledged: true, ...x });
  const DATA = { panic: {}, weapon: { label: "pisau", conf: .87 }, hr_high: { bpm: 138 }, hr_low: { bpm: 41 },
    zone_enter: { zone: "Gang belakang pasar" }, glasses_offline: { reason: "timeout" }, gps_lost: {},
    battery_low: { pct: 18 }, battery_critical: { pct: 7 } };
  let events = [
    mkEvent("zone_enter", 24 * MIN, DATA.zone_enter, { acknowledged: false }),
    mkEvent("hr_high", 41 * MIN, DATA.hr_high),
    mkEvent("glasses_offline", 95 * MIN, DATA.glasses_offline),
    mkEvent("weapon", 187 * MIN, DATA.weapon),
    mkEvent("battery_low", 320 * MIN, DATA.battery_low),
    mkEvent("panic", 1460 * MIN, DATA.panic),
    mkEvent("gps_lost", 1515 * MIN, DATA.gps_lost, { lat: null, lon: null }),
    mkEvent("hr_low", 1720 * MIN, DATA.hr_low),
    mkEvent("custom", 2900 * MIN, { title: "Sampai di sekolah" }),
    mkEvent("battery_critical", 3100 * MIN, DATA.battery_critical),
  ];
  let zones = [
    { id: 1, name: "Gang belakang pasar", lat: POS[0] + .0042, lon: POS[1] + .0035, radius_m: 200, active: true },
    { id: 2, name: "Perlintasan kereta", lat: POS[0] - .0020, lon: POS[1] + .0040, radius_m: 120, active: true },
    { id: 3, name: "Lahan kosong", lat: POS[0] - .0048, lon: POS[1] - .0042, radius_m: 250, active: false },
  ];
  const track = Array.from({ length: 50 }, (_, i) => { const k = (49 - i) / 49;
    return { ts: iso((49 - i) * MIN), lat: POS[0] + k * .0031 + Math.sin(k * 9) * .0003, lon: POS[1] - k * .0040 + Math.cos(k * 7) * .0003 - .0003, sats: 9, hdop: 1.1 }; });
  let sounds = clone(D.sounds).concat([{ id: "custom:lari_ke_keramaian", label: "lari_ke_keramaian", builtin: false, duration_s: 2.4, size: 1 }]);
  const settings = clone(D.settings);
  let sensor = clone(D.sensor), pre = clone(D.preprocess);
  let presets = ["default", "malam", "luar_ruangan"], preset = "default";
  const au = { enabled: false, ws: clone(D.workspace), isDefault: true };
  const SC = { weapon: false, offline: false, lowbatt: false, hr: 0, nogps: false, nodata: false };
  let alarm = false, rec = { active: false, session: null, frames: 0, fps: 0 }, recT = 0, talkT = 0;
  const speed = { running: false, down_mbps: 11.8, up_mbps: 5.2, error: null, t: now() - 14 * MIN };
  window.__demoTalk = (on) => { talkT = on ? now() : 0; };

  function status() {
    const t = (now() - t0) / 1000, off = SC.offline, j = (a) => Math.sin(t / 5) * a;
    if (rec.active) { rec.frames = Math.round((now() - recT) / 1000 * 14.6); rec.fps = 14.6; }
    const bpm = SC.hr || Math.round(84 + j(5)), pct = SC.lowbatt ? 7 : 76;
    return {
      time: iso(),
      glasses: { online: !off, offline_reason: off ? "timeout" : null, lwt_online: !off, batt_mv: 3920, rssi: Math.round(-58 + j(3)), uptime: 5400, heap: 142000, cam_ok: true, status_age_s: off ? 42 : 1.2 },
      stream: { connected: !off, fps: off ? 0 : 14.8, frame_age_s: .1 },
      hr: { bpm: off ? 0 : bpm, finger: !off, age_s: off ? 42 : .8 },
      gps: { enabled: true, fix: !SC.nogps, lat: POS[0], lon: POS[1], sats: SC.nogps ? 0 : 9, hdop: 1.1, fix_age_s: SC.nogps ? 180 : 1 },
      power: { enabled: true, voltage: SC.lowbatt ? 3.46 : 3.98, current_a: .62 + j(.03), power_w: 2.5 + j(.1), pct, level: SC.lowbatt ? "critical" : "ok", remaining_h: SC.lowbatt ? .3 : 4.2, fake: false },
      vision: { enabled: true, model_ok: true, fps: off ? 0 : 3, latency_ms: { preprocess: 3.1, infer: 182, post: 1.4 }, detections: SC.weapon && !off ? [{ label: "pisau", conf: .87 }] : [], paused: rec.active, error: null, thermal_throttled: false },
      panic: { enabled: true, ok: true, pressed: false, type: "no", noise_count: 0, press_count: 1, last_press_age_s: null, error: null },
      led: alarm ? { color: "red", pattern: "fast" } : off ? { color: "yellow", pattern: "slow" } : { color: "green", pattern: "heartbeat" },
      internet: true, mqtt: true, alarm: { active: alarm, last_event: null }, recorder: { ...rec },
      net: { latency_ms: 46 + j(6), modem: { configured: true, ok: true, error: null, signal_dbm: Math.round(-87 + j(2)), bars: 3, carrier: "Operator Contoh", lte_online: true, sim_ok: true },
        speed: { running: speed.running, down_mbps: speed.down_mbps, up_mbps: speed.up_mbps, error: null, age_s: (now() - speed.t) / 1000 } },
      talk: { active: !!talkT, seconds: talkT ? (now() - talkT) / 1000 : null },
      host: { cpu_temp_c: +(61.4 + j(1.5)).toFixed(1), load1: 1.42, cpus: 4, mem_used_pct: 47 },
      camera_preset: preset,
    };
  }

  // ---------- WebSocket tiruan ----------
  const socks = new Set();
  const push = (type, data) => socks.forEach((s) => s.onmessage && s.onmessage({ data: JSON.stringify({ type, data }) }));
  window.WebSocket = class {
    constructor() { this.readyState = 0; setTimeout(() => { this.readyState = 1; socks.add(this); this.onopen && this.onopen({}); push("status", status()); }, 150); }
    send() {} close() { socks.delete(this); this.readyState = 3; this.onclose && this.onclose({ code: 1000 }); }
  };
  setInterval(() => push("status", status()), 1000);
  setInterval(() => { if (SC.weapon && !SC.offline) push("dets", { w: 320, h: 240, dets: [{ label: "pisau", conf: .87, hot: true, box: knifeBox((now() - t0) / 1000) }] }); }, 150);
  function emit(type, data) {
    if (type === "weapon") { SC.weapon = true; setTimeout(() => { SC.weapon = false; }, 12000); }
    if (type === "hr_high" || type === "hr_low") { SC.hr = DATA[type].bpm; setTimeout(() => { SC.hr = 0; }, 12000); }
    const ev = mkEvent(type, 0, data || DATA[type] || {}, { lat: POS[0], lon: POS[1], acknowledged: false });
    events.unshift(ev);
    if (ALARM.has(type)) alarm = true;
    push("status", status()); push("event", ev);
    return ev;
  }
  const ackAll = () => { const n = events.filter((e) => !e.acknowledged).length; events.forEach((e) => { e.acknowledged = true; }); alarm = false; push("status", status()); return n; };

  // ---------- REST tiruan ----------
  const ls = { get: () => { try { return sessionStorage.getItem("demo_out"); } catch (_) { return null; } },
    set: (v) => { try { v ? sessionStorage.setItem("demo_out", "1") : sessionStorage.removeItem("demo_out"); } catch (_) {} } };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const merge = (a, b) => { for (const k in b) b[k] && typeof b[k] === "object" && !Array.isArray(b[k]) && a[k] ? merge(a[k], b[k]) : (a[k] = b[k]); return a; };
  const auView = () => ({ enabled: au.enabled, active: au.enabled, rules: au.ws.blocks?.blocks?.length || 0, warnings: [], errors: [], last_error: null,
    workspace: au.ws, is_default: au.isDefault, catalog: { ...D.catalog, sounds, zones: zones.map((z) => ({ id: String(z.id), name: z.name })) } });
  const fail = (code, detail) => { throw { code, detail }; };
  const idx = (id) => { const i = sounds.findIndex((s) => s.id === id); return i < 0 ? fail(404, "suara tidak ditemukan") : i; };
  let seq = 0;
  async function route(m, path, q, body) {
    const p = path.split("/").slice(2).map(decodeURIComponent), k = `${m} ${p.join("/")}`, b = body && typeof body === "object" && !(body instanceof Blob) ? body : {};
    switch (k) {
      case "GET auth": return { auth_required: true, logged_in: !ls.get() };
      case "POST login": await wait(300); ls.set(false); return { ok: true };
      case "POST logout": ls.set(true); return { ok: true };
      case "GET status": return status();
      case "GET debug/sensors": { const s = status(); return { raw: { ina219: { bus_v: s.power.voltage, shunt_mv: 62.1, age_s: .4 }, panic_gpio: { level: 1, age_s: 2 }, gps_nmea: { last: "$GNGGA (contoh)", age_s: .9 }, mqtt_hr: { bpm: s.hr.bpm, ir: 98211, age_s: .8 } }, stream: s.stream, power: s.power, gps: s.gps, hr: s.hr, mqtt: { connected: true }, net: s.net, speaker: { enabled: true, present: true, volume_pct: 100 } }; }
      case "GET power": case "GET hr": return [];
      case "GET track": return SC.nodata ? [] : track;
      case "GET events": return SC.nodata ? [] : events.filter((e) => !q.get("type") || e.type === q.get("type"));
      case "POST events/ack_all": return { acknowledged: ackAll() };
      case "GET zones": return SC.nodata ? [] : zones;
      case "POST zones": zones.push({ id: now(), active: true, ...b }); return { id: now() };
      case "GET settings": return settings;
      case "PUT settings": await wait(250); return merge(settings, b);
      case "GET camera/sensor": return { sensor, esp_state: sensor };
      case "PUT camera/sensor": Object.assign(sensor, b); return { applied: b, errors: {}, sensor };
      case "GET camera/preprocess": return pre;
      case "PUT camera/preprocess": return Object.assign(pre, b);
      case "GET camera/presets": return { active: preset, presets: presets.map((name) => ({ name })) };
      case "POST camera/presets": if (!presets.includes(b.name)) presets.push(b.name); preset = b.name; return { name: b.name };
      case "POST camera/reset": sensor = clone(D.sensor); pre = clone(D.preprocess); preset = "default"; return { ok: true };
      case "POST test/speaker": await wait(900); return { ok: true, sound: b.sound, duration_s: 1.2, card: "speaker contoh", volume: { volume_pct: 100, control: "Master" } };
      case "POST test/telegram": case "POST test/led": await wait(400); return { ok: true };
      case "POST test/event": return emit(b.type);
      case "POST net/speedtest": speed.running = true; push("status", status()); await wait(3500);
        Object.assign(speed, { running: false, down_mbps: +(9 + Math.random() * 8).toFixed(1), up_mbps: +(4 + Math.random() * 3).toFixed(1), t: now() }); push("status", status()); return { ok: true };
      case "POST record/start": recT = now(); rec = { active: true, session: b.nama || "sesi_contoh", frames: 0, fps: 0 }; return rec;
      case "POST record/stop": { const d = (now() - recT) / 1000; rec = { ...rec, active: false, frames: Math.round(d * 14.6), fps: 14.6 }; return { ...rec, duration_s: +d.toFixed(1) }; }
      case "GET sounds": return sounds;
      case "POST sounds": { await wait(700); const name = q.get("name"), s = { id: "custom:" + name, label: name, builtin: false, duration_s: 2.1, size: 1 };
        sounds = sounds.filter((x) => x.id !== s.id).concat(s); return { ...s, lufs_before: -21, lufs_after: -10, gain_db: 12 }; }
      case "GET automation": return auView();
      case "PUT automation": await wait(300); au.enabled = !!b.enabled; if (b.workspace) { au.ws = b.workspace; au.isDefault = false; } return auView();
      case "POST automation/reset": au.ws = clone(D.workspace); au.isDefault = true; return auView();
      case "GET automation/log": return SC.nodata ? [] : [{ ts: "2026-01-01T14:22:07", rule: "KETIKA Masuk zona rawan", event: "zone_enter", actions: ["putar zona.wav", "kirim notifikasi"] }, { ts: "2026-01-01T14:05:31", rule: "KETIKA Detak jantung tinggi", event: "hr_high", actions: ["nyalakan alarm", "kirim notifikasi"], error: "contoh pesan error" }];
    }
    if (p[0] === "events" && p[2] === "ack") { const e = events.find((x) => x.id === p[1]); if (e) e.acknowledged = true; if (!events.some((x) => !x.acknowledged && ALARM.has(x.type))) alarm = false; push("status", status()); return { ok: true }; }
    if (p[0] === "zones") { if (m === "DELETE") zones = zones.filter((z) => z.id != p[1]); else Object.assign(zones.find((z) => z.id == p[1]) || {}, b); return { ok: true }; }
    if (p[0] === "camera" && p[1] === "presets") { if (p[3] === "apply") preset = p[2]; else if (p[2] === "default") fail(400, "preset default tidak boleh dihapus"); else { presets = presets.filter((x) => x !== p[2]); preset = "default"; } return { ok: true }; }
    if (p[0] === "sounds") { const i = idx(p[1]); if (m === "DELETE") { sounds.splice(i, 1); return { ok: true }; } await wait(500); return { ok: true, duration_s: sounds[i].duration_s, lufs_before: -14, lufs_after: -10, gain_db: 3 }; }
    return fail(404, "tidak ada di demo: " + k);
  }
  const realFetch = window.fetch.bind(window);
  const json = (d, s = 200) => new Response(JSON.stringify(d), { status: s, headers: { "Content-Type": "application/json" } });
  window.fetch = async (url, o = {}) => {
    if (typeof url !== "string" || !url.startsWith("/api/")) return realFetch(url, o);
    const u = new URL(url, "http://demo.invalid");
    if (u.pathname === "/api/frame") {
      if (SC.offline) return json({ detail: "belum ada frame" }, 503);
      scene((now() - t0) / 1000, SC.weapon, u.searchParams.get("view") === "processed");
      const blob = await frameBlob();
      return new Response(blob, { headers: { "Content-Type": "image/jpeg", "X-Seq": String(++seq), "X-Max-Fps": "12" } });
    }
    let body = o.body;
    if (typeof body === "string") { try { body = JSON.parse(body); } catch (_) {} }
    try { return json(await route(o.method || "GET", u.pathname, u.searchParams, body)); }
    catch (e) { if (!e.code) console.error("demo:", e); return json({ detail: e.detail || String(e) }, e.code || 500); }
  };

  // ---------- penyesuaian agar jalan dari file biasa ----------
  // Ubin OSM menolak halaman file:// (tanpa referer) -> pakai Esri
  if (window.L) { const tl = L.tileLayer; L.tileLayer = (u, o) => tl("https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}", { ...o, attribution: "© Esri" }); }
  // Foto riwayat: /snapshots/... -> gambar simulasi
  new MutationObserver(() => {
    document.querySelectorAll('img[src^="/snapshots/"]').forEach((i) => { i.src = SNAP[i.getAttribute("src").split("/").pop()]; });
    document.querySelectorAll('a[href^="/snapshots/"]').forEach((a) => { a.href = SNAP[a.getAttribute("href").split("/").pop()]; });
  }).observe(document.body, { childList: true, subtree: true });
  // Pratinjau suara -> nada contoh
  const setSrc = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, "src");
  let tone = null;
  function toneUrl() {
    if (tone) return tone;
    const R = 8000, n = R, v = new DataView(new ArrayBuffer(44 + n)), str = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
    str(0, "RIFF"); v.setUint32(4, 36 + n, true); str(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, R, true); v.setUint32(28, R, true); v.setUint16(32, 1, true); v.setUint16(34, 8, true); str(36, "data"); v.setUint32(40, n, true);
    for (let i = 0; i < n; i++) v.setUint8(44 + i, 128 + 60 * Math.sin(i / R * 6.283 * (i < n / 2 ? 660 : 880)));
    return (tone = URL.createObjectURL(new Blob([v.buffer], { type: "audio/wav" })));
  }
  Object.defineProperty(HTMLMediaElement.prototype, "src", { ...setSrc, set(u) { setSrc.set.call(this, String(u).startsWith("/api/") ? toneUrl() : u); } });

  // ---------- panel DEMO (Shadow DOM: tidak terpengaruh CSS halaman) ----------
  const host = document.createElement("div"); host.id = "demo-panel"; document.body.append(host);
  const sh = host.attachShadow({ mode: "open" });
  const btn = (id, t) => `<button data-do="${id}">${t}</button>`, tog = (id, t) => `<label><input type="checkbox" data-sc="${id}"> ${t}</label>`;
  sh.innerHTML = `<style>:host{all:initial}details{position:fixed;left:8px;bottom:8px;z-index:99999;font:13px/1.4 system-ui,sans-serif;color:#111;background:#fff;border:1px solid #999;border-radius:8px;max-width:270px;box-shadow:0 2px 10px #0006}
    summary{cursor:pointer;padding:6px 12px;font-weight:600}div{padding:0 12px 10px;max-height:65vh;overflow:auto}p{margin:8px 0 4px;color:#555}button{font:inherit;margin:2px 2px 2px 0;padding:4px 8px;border:1px solid #bbb;border-radius:5px;background:#f2f2f2;color:#111;cursor:pointer}label{display:block;padding:2px 0}</style>
    <details><summary>DEMO</summary><div><p>Picu kejadian</p>${[["panic", "Panic"], ["weapon", "Senjata"], ["hr_high", "HR tinggi"], ["hr_low", "HR rendah"], ["zone_enter", "Zona rawan"], ["battery_low", "Baterai rendah"]].map(([a, t]) => btn(a, t)).join("")}
    <p>Keadaan</p>${tog("offline", "Kacamata terputus")}${tog("lowbatt", "Baterai kritis")}${tog("nogps", "GPS tanpa sinyal")}${tog("nodata", "Daftar kosong")}
    <p>Layar lain</p>${btn("login", "Layar login")}<p>Semua data di sini simulasi. Panel ini bukan bagian aplikasi.</p></div></details>`;
  sh.addEventListener("click", (e) => { const a = e.target.dataset && e.target.dataset.do; if (!a) return; if (a === "login") showLogin(); else emit(a); });
  sh.addEventListener("change", (e) => { const k = e.target.dataset.sc; if (!k) return; SC[k] = e.target.checked; push("status", status()); if (k === "nodata") showTab(currentTab); });
})();
