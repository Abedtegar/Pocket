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
  const openSheet = () => { App.send("hello"); renderNetSheet(); setDrawer(false); sheet.classList.remove("hidden"); syncModal(); $("#net-close").focus(); };
  const closeSheet = () => { sheet.classList.add("hidden"); syncModal(); };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !sheet.inert) closeSheet(); });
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
  // HP yang tidak tersambung bukan gangguan, jadi titiknya abu-abu
  const dev = (on, name, sub, actions = "") => devRow([name, on ? "on" : "", sub], actions);
  const mini = (act, id, text, cls = "") => `<button type="button" class="mini-btn admin-only ${cls}" data-dev="${esc(id)}" data-act="${act}">${text}</button>`;
  let phones = [], oldPush = 0, phoneTyped = false;        // phoneTyped: nomor sedang diisi, jangan ditimpa pembaruan berkala

  window.loadDevices = async () => {
    renderVestParts(online ? lastStatus : null);
    loadYolo();
    loadFight();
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
      if (s && !phoneTyped) $("#parent-phone").value = s.child.parent_phone || "";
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
      el.querySelector(".dot").className = `dot ${p.settings.on && ["active", "trial", "ready"].includes(p.state) ? "on" : ""}`;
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
      el.innerHTML = `<summary class="dev"><span class="dot"></span><span class="dev__text"><span class="dev__name">${esc(p.name)}</span><span class="dev__sub"></span></span>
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

  // ---------------- deteksi perkelahian ----------------
  const FIGHT = {
    mati: ["Mati", "Tidak ada yang dideteksi"],
    vest: ["Vest", "Dihitung di vest. Berhenti sementara bila vest panas"],
    hp: ["HP", "Dihitung di HP yang tersambung ke hotspot GUIDEO"],
    gabungan: ["Gabungan", "HP dulu, vest menggantikan bila HP tidak siap"],
  };
  const fightBtns = () => $$("#fight-modes button");
  let fight = null, fightSaves = 0;           // jawaban terakhir vest; nomor penyimpanan, supaya jawaban GET yang lebih lama dibuang

  // vest dengan program lama belum mengenal fitur ini; dashboard di APK bisa lebih baru daripada vest
  const oldVest = (s) => !!s && !s.fight;
  async function loadFight() {
    if (oldVest(lastStatus)) return;
    const n = fightSaves, d = await api("/api/fight").catch(() => null);
    if (n === fightSaves) drawFight(d);
  }
  function drawFight(d) {
    const box = $("#fight-modes");
    if (!d || !fight || JSON.stringify(d.modes) !== JSON.stringify(fight.modes))
      box.innerHTML = d ? d.modes.map(({ id, ok, why }) => {
        const [name, text] = FIGHT[id] || [id, ""];
        return `<button type="button" role="radio" data-fight="${esc(id)}" class="${ok ? "" : "is-off"}"><b>${esc(name)}</b><span>${esc(ok ? text : why || "Belum bisa dipilih")}</span></button>`;
      }).join("") : `<p class="empty">Pilihan tampil setelah vest tersambung.</p>`;
    fight = d;
    $("#fight-note").textContent = d && isMonitor() ? "Hanya pengelola yang bisa mengubahnya." : "";
    if (d) fightBtns().forEach((b, i) => {
      b.setAttribute("aria-checked", b.dataset.fight === d.mode);
      b.disabled = isMonitor() || !d.modes[i].ok;
    });
    renderFight(online ? lastStatus : null);
  }
  function renderFight(s) {
    if (s) $("#fight-card").classList.toggle("hidden", oldVest(s));
    const f = s && s.fight, el = $("#fight-problem");
    const text = f && f.why && !f.active && f.mode !== "mati" && fight && fight.mode === f.mode ? f.why : "";
    if (el.textContent !== text) el.textContent = text;       // hanya saat berubah, supaya pembaca layar tidak mengulang tiap detik
  }
  $("#fight-modes").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-fight]");
    if (!b || b.disabled || b.dataset.fight === fight.mode) return;
    const before = fight, n = ++fightSaves;
    fightBtns().forEach((x) => { x.disabled = true; x.setAttribute("aria-checked", x === b); });
    let now = null;
    await act(async () => { now = await api("/api/fight", { method: "PUT", body: { mode: b.dataset.fight } }); }, "Tersimpan");
    if (n !== fightSaves) return;
    fightSaves++;                             // GET yang dikirim selama menyimpan bisa membawa nilai lama
    drawFight(now || before);
    const again = $(`#fight-modes [data-fight="${CSS.escape(fight.mode)}"]`);
    if (again) again.focus({ preventScroll: true });
    if (!now && online) loadFight();          // tidak dijawab: bisa saja sudah tersimpan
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

  $("#parent-phone").addEventListener("input", () => { phoneTyped = true; });
  $("#parent-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const phone = $("#parent-phone").value.trim();
    once($("#parent-form [type=submit]"), async () => {
      try { await api("/api/settings", { method: "PUT", body: { child: { parent_phone: phone } } }); }
      catch (err) {
        const wrong = rejected(err).length;
        if (wrong) $("#parent-phone").setAttribute("aria-invalid", "true");
        return toast(wrong ? "Nomor telepon tidak benar. Contoh: 0812 3456 7890" : "Gagal: " + errText(err));
      }
      phoneTyped = false;
      $("#parent-phone").removeAttribute("aria-invalid");
      toast(phone ? "Nomor disimpan" : "Nomor dihapus");
    });
  });

  // ---------------- undangan ----------------
  const HOW = {
    monitor: ["Kode untuk pemantau", "Di HP yang baru: pasang aplikasi GUIDEO atau buka alamat dashboard, lalu ketik kode ini di kolom password."],
    admin: ["Kode untuk pengelola", "Di HP yang baru: pasang aplikasi GUIDEO atau buka alamat dashboard, lalu ketik kode ini di kolom password."],
    child: ["Kode untuk HP anak", "Di HP anak: pasang aplikasi GUIDEO, pilih \"HP anak\", lalu ketik kode ini. HP anak sebelumnya otomatis dilepas."],
  };
  $$("[data-invite]").forEach((b) => b.addEventListener("click", () => once(b, () => act(async () => {
    const r = await api("/api/devices/invite", { method: "POST", body: { role: b.dataset.invite } });
    const [title, how] = HOW[r.role];
    $("#invite-title").textContent = title;
    $("#invite-code").textContent = `${r.code.slice(0, 4)} ${r.code.slice(4)}`;
    $("#invite-how").textContent = `${how} Berlaku ${r.expires_s / 60} menit dan hanya sekali pakai.`;
    $("#invite").classList.remove("hidden");
    $("#invite").scrollIntoView({ behavior: "smooth", block: "center" });
  }))));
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
    $("#band-found").innerHTML = r.bands.map((b) => dev(true, "GUIDEO-Band", `${b.address} · sinyal ${b.rssi} dBm`,
      `<button class="btn btn--sm" data-band="${esc(b.address)}" type="button">Pasangkan</button>`)).join("");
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
    renderFight(s);
    const rows = s ? vestParts(s) : PARTS.map((n) => [n, "", "vest offline"]);
    $("#band-remove").classList.toggle("hidden", !s || !s.band.enabled);
    $("#band-search").textContent = s && s.band.enabled ? "Ganti band" : "Cari band";
    $("#dev-vest").innerHTML = rows.map((r) => devRow(r)).join("");
  };
})();
