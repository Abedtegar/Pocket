/* GUIDEO: menu Perangkat (HP yang memantau, undangan, perangkat vest) dan lembar sambungan (titik di atas, Jaringan). */
"use strict";

(() => {
  // ---------------- sambungan ----------------
  const MODE = { AUTO: "Otomatis", LOCAL: "Lokal", INTERNET: "Internet" }, ROUTE = { LOCAL: "Lokal", INTERNET: "Internet" };
  const sheet = $("#net");
  window.renderNetSheet = () => {
    const a = App.state, route = ROUTE[a.route];
    $("#open-net").classList.toggle("hidden", !a.mode);
    $("#net-sub").textContent = a.mode ? MODE[a.mode] + (online && route && a.mode === "AUTO" ? ` · ${route}` : "") : "";
    setDot("#net-dot", online);
    $("#net-state").textContent = online ? "Vest tersambung" : "Vest offline";
    $("#net-why").textContent = online
      ? (route ? `Lewat ${a.route === "LOCAL" ? "hotspot GUIDEO" : "internet"}.` + (a.plain ? "\nTanpa HTTPS, jadi bicara langsung dan panggilan tidak bisa dipakai." : "") : "Data yang tampil berasal dari vest saat ini.")
      : a.reason || "HP ini belum bisa menjangkau vest. Kemungkinan vest mati, atau HP dan vest tidak berada di jaringan yang sama maupun internet.";
    $("#net-modes").classList.toggle("hidden", !a.mode);
    $$("#net-modes [data-mode]").forEach((b) => b.setAttribute("aria-checked", b.dataset.mode === a.mode));
  };
  const openSheet = () => { App.send("hello"); renderNetSheet(); setDrawer(false); sheet.classList.remove("hidden"); $("#net-close").focus(); };
  const closeSheet = () => sheet.classList.add("hidden");
  $("#conn").addEventListener("click", openSheet);
  $("#open-net").addEventListener("click", openSheet);
  $("#login-net").addEventListener("click", openSheet);
  $("#net-close").addEventListener("click", closeSheet);
  sheet.addEventListener("click", (e) => { if (e.target === sheet) closeSheet(); });
  $$("#net-modes [data-mode]").forEach((b) => b.addEventListener("click", () => { App.send("mode", { mode: b.dataset.mode }); closeSheet(); }));

  // ---------------- aplikasi Android ----------------
  document.addEventListener("appstate", () => {
    const a = App.state;
    $("#app-card").classList.remove("hidden");
    $("#login-links").classList.remove("hidden");
    $("#child-here").classList.remove("hidden");
    $("#app-ver").textContent = `GUIDEO ${a.version || ""}`;
    if (!$("#login-name").value) $("#login-name").value = a.device || "";
    renderNetSheet();
  });
  $("#app-settings").addEventListener("click", () => App.send("settings"));
  const asChild = () => App.send("child");       // konfirmasinya dialog Android
  $("#child-here").addEventListener("click", asChild);
  $("#login-child").addEventListener("click", asChild);
  App.send("hello");

  // ---------------- HP yang memantau ----------------
  const ROLE = { admin: "Pengelola", monitor: "Pemantau" };
  const dev = (on, name, sub, actions = "") => `<div class="dev"><span class="dot ${on ? "on" : "off"}"></span>
    <div class="dev__text"><p class="dev__name">${esc(name)}</p><p class="dev__sub">${esc(sub)}</p></div><div class="dev__act">${actions}</div></div>`;
  const mini = (act, id, text, cls = "") => `<button type="button" class="mini-btn admin-only ${cls}" data-dev="${esc(id)}" data-act="${act}">${text}</button>`;
  let phones = [], oldPush = 0;

  window.loadDevices = async () => {
    renderVestParts(online ? lastStatus : null);
    loadYolo();
    try {
      const d = await api("/api/devices");
      phones = d.phones; oldPush = d.old_push;
    } catch (_) {
      $("#dev-list").innerHTML = `<p class="empty">Daftar HP tampil setelah vest tersambung.</p>`;
      return;
    }
    $("#dev-list").innerHTML = (phones.map((p) => {
      const where = p.online ? `tersambung lewat ${p.via}${p.viewing ? ", sedang membuka dashboard" : ""}` : `terakhir terlihat ${fmtAge(p.seen_age_s)} lalu`;
      return dev(p.online, p.name + (p.me ? " (HP ini)" : ""), `${ROLE[p.role]} · ${p.kind} · ${where}`,
        mini("name", p.id, "Ganti nama") + (p.me ? "" : mini("role", p.id, p.role === "admin" ? "Jadikan pemantau" : "Jadikan pengelola") + mini("remove", p.id, "Cabut", "mini-btn--danger")));
    }).join("") || `<p class="empty">Vest ini tanpa password, jadi HP tidak tercatat.</p>`)
      + (oldPush ? dev(false, `${oldPush} notifikasi browser lama`, "didaftarkan sebelum ada login per HP", mini("remove", "old", "Hapus", "mini-btn--danger")) : "");
    if (!isMonitor()) {
      const s = await api("/api/settings").catch(() => null);
      if (s && document.activeElement !== $("#parent-phone")) $("#parent-phone").value = s.child.parent_phone || "";
    }
  };

  // ---------------- bantuan YOLO dari HP ----------------
  const YOLO_CTRL = [
    ["on", "check"],
    ["speed", "select", ["hemat", "seimbang", "cepat"], ["Hemat, 2 fps", "Seimbang, 3 fps", "Cepat, 5 fps"]],
    ["when", "select", ["open", "always", "charging"], ["Aplikasi terbuka", "Juga layar mati", "Hanya saat dicas"]],
    ["battery", "range", 20, 80, 5], ["heat", "range", 35, 45, 1],
  ];
  const yoloState = (p) => !p.settings.on ? "dimatikan" : p.state === "active" ? "sedang mendeteksi untuk vest" : p.state === "trial" ? "sedang diuji vest"
    : p.state === "ready" ? "siap, menunggu giliran" : p.note ? `tidak membantu: ${p.note}` : "belum siap. HP harus di hotspot dan memenuhi pengaturannya";
  const yoloKey = (d) => JSON.stringify([d.prefer, isMonitor(), d.phones.map((p) => [p.id, p.name, p.settings])]);
  const editing = new Set();                  // HP yang pengaturannya sedang digeser atau dikirim
  let drawn = "";

  async function loadYolo() {
    let d;
    try { d = await api("/api/assist"); } catch (_) {
      drawn = "";
      $("#yolo-list").innerHTML = `<p class="empty">Daftar HP tampil setelah vest tersambung.</p>`;
      return;
    }
    if (editing.size) return;
    $("#yolo-problem").classList.toggle("hidden", !d.problem);
    $("#yolo-problem").textContent = d.problem ? `Sekarang tidak bisa dipakai: ${d.problem}.` : "";
    if (yoloKey(d) !== drawn) drawYolo(d);
    d.phones.forEach((p, i) => {
      const el = $("#yolo-list").children[i];
      el.querySelector(".dot").className = `dot ${p.settings.on && p.state !== "off" ? "on" : "off"}`;
      el.querySelector(".dev__sub").textContent = yoloState(p);
    });
  }
  function drawYolo(d) {
    const sel = $("#yolo-prefer"), list = $("#yolo-list"), opened = $$("#yolo-list details[open]").map((x) => x.dataset.id);
    drawn = yoloKey(d);
    sel.replaceChildren(new Option("Otomatis, HP anak didahulukan", ""), ...d.phones.map((p) => new Option(p.name, p.id)));
    sel.value = d.prefer || "";
    sel.disabled = isMonitor();
    list.innerHTML = d.phones.length ? "" : `<p class="empty">Belum ada HP yang masuk lewat aplikasi GUIDEO.</p>`;
    d.phones.forEach((p) => {
      const el = document.createElement("details");
      el.className = "yolo";
      el.dataset.id = p.id;
      el.open = opened.includes(p.id);
      el.innerHTML = `<summary class="dev"><span class="dot off"></span><span class="dev__text"><span class="dev__name">${esc(p.name)}</span><span class="dev__sub"></span></span>
        <span class="mini-btn">${isMonitor() ? "Lihat" : "Atur"}</span></summary><div role="group" aria-label="Pengaturan YOLO ${esc(p.name)}"></div>`;
      const send = debounced(async (change) => {
        const ok = await act(() => api(`/api/assist/${encodeURIComponent(p.id)}`, { method: "PUT", body: change }), "Tersimpan");
        editing.delete(p.id);
        if (!ok) drawn = "";                  // kembalikan ke nilai yang tersimpan di vest
        loadYolo();
      });
      buildControls(el.lastElementChild, YOLO_CTRL, p.settings, (key, val) => { editing.add(p.id); send(key, val); });
      el.querySelectorAll("input, select").forEach((x) => { x.disabled = isMonitor(); });
      list.append(el);
    });
  }
  $("#yolo-prefer").addEventListener("change", async (e) => {
    await act(() => api("/api/assist", { method: "PUT", body: { prefer: e.target.value || null } }), "Tersimpan");
    drawn = "";
    loadYolo();
  });

  setInterval(() => { if (online && currentTab === "devices" && !document.hidden) loadDevices(); }, 5000);

  $("#dev-list").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-dev]");
    if (!b) return;
    const id = b.dataset.dev, p = phones.find((x) => x.id === id), url = `/api/devices/${encodeURIComponent(id)}`;
    if (b.dataset.act === "name") {
      const name = (prompt("Nama HP:", p.name) || "").trim();
      if (name) await act(() => api(url, { method: "PATCH", body: { name } }), "Nama diganti");
    } else if (b.dataset.act === "role") {
      const role = p.role === "admin" ? "monitor" : "admin";
      if (!confirm(role === "admin" ? `Jadikan ${p.name} pengelola? HP itu bisa mengubah semua pengaturan dan mencabut HP lain.` : `Jadikan ${p.name} pemantau?`)) return;
      await act(() => api(url, { method: "PATCH", body: { role } }), "Peran diganti");
    } else {
      if (!confirm(p ? `Cabut ${p.name}? HP itu langsung keluar dan tidak menerima alarm lagi.` : "Hapus notifikasi browser lama? HP yang masih memakainya perlu mengaktifkan notifikasi lagi.")) return;
      await act(() => api(url, { method: "DELETE" }), "Dicabut");
      // pencabutan tidak mengubah password: HP pengelola yang hilang bisa masuk lagi bila passwordnya diketahui
      if (p && p.role === "admin") alert("HP itu dulu masuk dengan hak pengelola. Bila HP itu hilang atau dipegang orang lain, ganti juga password dashboard di vest.");
    }
    loadDevices();
  });

  $("#parent-form").addEventListener("submit", (e) => {
    e.preventDefault();
    act(() => api("/api/settings", { method: "PUT", body: { child: { parent_phone: $("#parent-phone").value.trim() } } }), "Nomor disimpan");
  });

  // ---------------- undangan ----------------
  const HOW = {
    monitor: ["Kode untuk pemantau", "Di HP yang baru: pasang aplikasi GUIDEO atau buka alamat dashboard, lalu ketik kode ini di kolom password."],
    admin: ["Kode untuk pengelola", "Di HP yang baru: pasang aplikasi GUIDEO atau buka alamat dashboard, lalu ketik kode ini di kolom password."],
    child: ["Kode untuk HP anak", "Di HP anak: pasang aplikasi GUIDEO, pilih \"HP anak\", lalu ketik kode ini. HP anak sebelumnya otomatis dilepas."],
  };
  $$("[data-invite]").forEach((b) => b.addEventListener("click", () => act(async () => {
    const r = await api("/api/devices/invite", { method: "POST", body: { role: b.dataset.invite } });
    const [title, how] = HOW[r.role];
    $("#invite-title").textContent = title;
    $("#invite-code").textContent = `${r.code.slice(0, 4)} ${r.code.slice(4)}`;
    $("#invite-how").textContent = `${how} Berlaku ${r.expires_s / 60} menit dan hanya sekali pakai.`;
    $("#invite").classList.remove("hidden");
    $("#invite").scrollIntoView({ behavior: "smooth", block: "center" });
  })));
  $("#invite-close").addEventListener("click", () => { $("#invite").classList.add("hidden"); $("#invite-code").textContent = ""; loadDevices(); });

  // ---------------- band: dicari dan dipasangkan oleh vest, bukan oleh HP ----------------
  const bandMsg = (t) => { $("#band-msg").textContent = t; };
  const bandBusy = (on) => $$("#band-card button").forEach((b) => { b.disabled = on; });
  async function bandWork(text, fn) {
    bandMsg(text);
    bandBusy(true);
    try { await fn(); } catch (e) { bandMsg(errText(e)); } finally { bandBusy(false); }
  }
  $("#band-search").addEventListener("click", () => bandWork("Vest sedang mencari band, ±10 detik…", async () => {
    $("#band-found").innerHTML = "";
    const r = await api("/api/band/search", { method: "POST", signal: AbortSignal.timeout(40000) });
    bandMsg(r.bands.length ? "Pilih band Anda. Sinyal paling kuat biasanya yang paling dekat."
      : "Band tidak ditemukan. Nyalakan band dan dekatkan ke vest. Bila band sudah punya pasangan, tahan tombol BOOT di band 5 detik.");
    $("#band-found").innerHTML = r.bands.map((b) => `<div class="dev"><span class="dot on"></span><div class="dev__main"><b>GUIDEO-Band</b>
      <small>${esc(b.address)} · sinyal ${esc(b.rssi)} dBm</small></div><button class="btn btn--sm" data-band="${esc(b.address)}" type="button">Pasangkan</button></div>`).join("");
  }));
  $("#band-found").addEventListener("click", (e) => {
    const address = e.target.dataset.band;
    if (!address) return;
    bandWork("Memasangkan, lalu menunggu detak pertama. Pakai band di pergelangan tangan…", async () => {
      const r = await api("/api/band/pair", { method: "POST", body: { address }, signal: AbortSignal.timeout(130000) });
      $("#band-found").innerHTML = "";
      bandMsg(r.contact ? `Berhasil. Detak jantung terbaca: ${r.bpm} bpm.` : "Berhasil. Band tersambung, tetapi sensornya belum menempel di kulit.");
    });
  });
  $("#band-remove").addEventListener("click", () => {
    if (!confirm("Lepas band? Detak jantung tidak dipantau lagi sampai band dipasangkan kembali.")) return;
    bandWork("Melepas…", async () => {
      await api("/api/band", { method: "DELETE" });
      bandMsg("Band dilepas. Untuk memasangkannya lagi, tahan tombol BOOT di band 5 detik supaya band melupakan vest ini.");
    });
  });

  // ---------------- perangkat vest ----------------
  window.renderVestParts = (s) => {
    if (currentTab !== "devices") return;
    const why = (d) => OFFLINE_LABEL[d.offline_reason] || d.offline_reason || "offline";
    const rows = !s ? ["Kamera", "Mikrofon", "Band detak jantung", "GPS", "Tombol darurat", "Baterai", "Modem 4G"].map((n) => [false, n, "vest offline"]) : [
      [s.camera.online, "Kamera", s.camera.online ? `${s.stream.fps} fps` : why(s.camera)],
      [s.mic.live, "Mikrofon", !s.mic.enabled ? "nonaktif di Pengaturan" : s.mic.live ? "aktif" : s.mic.error || "tidak ada suara"],
      [s.band.online, "Band detak jantung", !s.band.enabled ? "belum dipasangkan" : s.band.online ? ["tersambung", s.band.batt_pct != null ? `baterai ${s.band.batt_pct}%` : ""].filter(Boolean).join(" · ") : why(s.band)],
      [s.gps.fix, "GPS", s.gps.fix ? locSource(s.gps) : "menunggu lokasi"],
      [s.panic.ok === true, "Tombol darurat", !s.panic.enabled ? "nonaktif" : s.panic.ok ? "siap" : s.panic.error || "belum siap"],
      [s.power.pct != null, "Baterai", s.power.pct != null ? `${s.power.pct}%` : "tidak terbaca"],
      [s.internet, "Modem 4G", s.internet ? [s.net.modem.carrier, "internet tersedia"].filter(Boolean).join(" · ") : "internet putus"],
    ];
    $("#band-remove").classList.toggle("hidden", !s || !s.band.enabled);
    $("#band-search").textContent = s && s.band.enabled ? "Ganti band" : "Cari band";
    $("#dev-vest").innerHTML = rows.map((r) => dev(...r)).join("");
  };
})();
