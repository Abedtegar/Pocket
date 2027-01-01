/* GUIDEO — layar Otomasi: editor aturan Blockly + pustaka suara (upload / rekam).
 * Nama tipe blok, field, dan input HARUS sama dengan guardian/automation/blocks.py (server yang menjalankan). */
"use strict";

(() => {
  const BLOCKLY = "/vendor/blockly-11.2.1";
  const AU = { ws: null, catalog: null, enabled: false, dirty: false, sounds: [], loading: null, logTimer: null,
               refSounds: new Set() };
  const C_TRIGGER = 20, C_COND = 210, C_SENSOR = 160, C_ACTION = 290, C_TG = 230;

  const pairs = (obj) => Object.entries(obj || {}).map(([k, v]) => [v, k]);
  const loadScript = (src) => new Promise((res, rej) => {
    const s = document.createElement("script");
    s.src = src; s.onload = res; s.onerror = () => rej(new Error("gagal memuat " + src));
    document.head.appendChild(s);
  });
  const apiErr = (e) => {
    try { const d = JSON.parse(e.message); return d; } catch (_) { return { errors: [e.message] }; }
  };

  const ownSound = (s) => s.id.startsWith("custom:");        // katalog aturan hanya membawa id dan label

  // ---------------- definisi blok ----------------
  function soundOptions() {
    const opts = AU.sounds.map((s) => [s.label + (ownSound(s) ? " (buatan sendiri)" : ""), s.id]);
    for (const id of AU.refSounds) if (!AU.sounds.some((s) => s.id === id)) opts.push([`(hilang) ${id}`, id]);
    return opts.length ? opts : [["(belum ada suara)", "test.wav"]];
  }
  function zoneOptions() {
    return [["zona mana pun", "*"], ...(AU.catalog.zones || []).map((z) => [z.name, String(z.id)])];
  }
  const timeValidator = (v) => (/^([01]?\d|2[0-3]):[0-5]\d$/.test(v) ? v : null);

  function defineBlocks() {
    const cat = AU.catalog, B = Blockly.Blocks, F = Blockly;
    const hat = (self, colour, tooltip) => {
      self.appendStatementInput("DO").appendField("lakukan");
      self.setColour(colour); self.setTooltip(tooltip);
    };
    const stmt = (self, colour, tooltip) => {
      self.setPreviousStatement(true); self.setNextStatement(true); self.setColour(colour); self.setTooltip(tooltip);
    };
    const tplHelp = "Bisa pakai: " + cat.template_keys.map((k) => `{${k}}`).join(" ");

    B.guardian_when_event = { init() {
      this.appendDummyInput().appendField("KETIKA").appendField(new F.FieldDropdown(pairs(cat.events)), "EVENT");
      hat(this, C_TRIGGER, "Dijalankan setiap event ini terdeteksi (cooldown event tetap berlaku).");
    } };
    B.guardian_when_condition = { init() {
      this.appendValueInput("COND").setCheck("Boolean").appendField("KETIKA");
      this.appendDummyInput().appendField("selama").appendField(new F.FieldNumber(5, 0, 3600), "SUSTAIN")
        .appendField("detik, ulang paling cepat").appendField(new F.FieldNumber(60, 0, 86400), "COOLDOWN")
        .appendField("detik");
      hat(this, C_TRIGGER, "Dicek tiap detik. Terpicu sekali saat kondisi benar terus selama N detik; aktif lagi setelah kondisi sempat salah.");
    } };
    B.guardian_when_start = { init() {
      this.appendDummyInput().appendField("KETIKA sistem menyala");
      hat(this, C_TRIGGER, "Dijalankan sekali setiap Guardian start.");
    } };

    B.guardian_sensor_number = { init() {
      this.appendDummyInput().appendField(new F.FieldDropdown(pairs(cat.sensor_numbers)), "SENSOR");
      this.setOutput(true, "Number"); this.setColour(C_SENSOR); this.setTooltip("Nilai sensor saat ini.");
    } };
    B.guardian_sensor_bool = { init() {
      this.appendDummyInput().appendField(new F.FieldDropdown(pairs(cat.sensor_bools)), "SENSOR");
      this.setOutput(true, "Boolean"); this.setColour(C_SENSOR); this.setTooltip("Kondisi sensor saat ini.");
    } };
    B.guardian_in_zone = { init() {
      this.appendDummyInput().appendField("berada di").appendField(new F.FieldDropdown(zoneOptions), "ZONE");
      this.setOutput(true, "Boolean"); this.setColour(C_SENSOR); this.setTooltip("Lokasi GPS di dalam zona rawan (layar Zona).");
    } };
    B.guardian_time_between = { init() {
      this.appendDummyInput().appendField("jam antara")
        .appendField(new F.FieldTextInput("18:00", timeValidator), "FROM").appendField("–")
        .appendField(new F.FieldTextInput("05:00", timeValidator), "TO");
      this.setOutput(true, "Boolean"); this.setColour(C_COND);
      this.setTooltip("Format HH:MM. Boleh melewati tengah malam (mis. 18:00–05:00).");
    } };
    B.guardian_event_number = { init() {
      this.appendDummyInput().appendField("event:").appendField(new F.FieldDropdown(pairs(cat.event_numbers)), "KEY");
      this.setOutput(true, "Number"); this.setColour(C_SENSOR); this.setTooltip("Data dari event pemicu (KETIKA event).");
    } };
    B.guardian_event_text = { init() {
      this.appendDummyInput().appendField("event:").appendField(new F.FieldDropdown(pairs(cat.event_texts)), "KEY");
      this.setOutput(true, "String"); this.setColour(C_SENSOR); this.setTooltip("Teks dari event pemicu, bandingkan dengan blok teks.");
    } };

    B.guardian_play_sound = { init() {
      this.appendDummyInput().appendField("putar suara").appendField(new F.FieldDropdown(soundOptions), "SOUND")
        .appendField("prioritas").appendField(new F.FieldDropdown(pairs(cat.priorities)), "PRIORITY");
      stmt(this, C_ACTION, "Prioritas lebih tinggi menyela suara yang sedang diputar. Tambah suara di Pustaka suara.");
    } };
    B.guardian_stop_sound = { init() {
      this.appendDummyInput().appendField("hentikan suara");
      stmt(this, C_ACTION, "Hentikan suara yang sedang diputar dan kosongkan antrean.");
    } };
    B.guardian_set_alarm = { init() {
      this.appendDummyInput().appendField("nyalakan alarm (sampai ditangani)");
      stmt(this, C_ACTION, "Sama seperti alarm default: pop-up alarm di aplikasi sampai ditandai ditangani.");
    } };
    B.guardian_wait = { init() {
      this.appendDummyInput().appendField("tunggu").appendField(new F.FieldNumber(2, 0, 300), "SECONDS").appendField("detik");
      stmt(this, C_ACTION, "Jeda sebelum aksi berikutnya (total maks 300 detik per aturan).");
    } };
    B.guardian_record_event = { init() {
      this.appendDummyInput().appendField("catat kejadian").appendField(new F.FieldTextInput("Judul event"), "TITLE")
        .appendField("tingkat").appendField(new F.FieldDropdown([["1 info", "1"], ["2 penting", "2"], ["3 darurat", "3"]]), "LEVEL");
      stmt(this, C_ACTION, "Simpan ke Riwayat + muncul di aplikasi. Setelah ini 'kirim notifikasi event' memakai event ini. " + tplHelp);
    } };
    B.guardian_notify_event = { init() {
      this.appendDummyInput().appendField("kirim notifikasi event (teks + foto + lokasi)");
      stmt(this, C_TG, "Notifikasi Telegram standar seperti sistem default.");
    } };
    B.guardian_telegram_text = { init() {
      this.appendDummyInput().appendField("Telegram teks").appendField(new F.FieldTextInput("{event} pukul {jam}, lokasi {maps}"), "TEXT");
      stmt(this, C_TG, tplHelp);
    } };
    B.guardian_telegram_photo = { init() {
      this.appendDummyInput().appendField("Telegram foto kamera, keterangan").appendField(new F.FieldTextInput("{event} {waktu}"), "TEXT");
      stmt(this, C_TG, "Foto dari kamera vest saat ini. " + tplHelp);
    } };
    B.guardian_send_location = { init() {
      this.appendDummyInput().appendField("Telegram lokasi GPS");
      stmt(this, C_TG, "Kirim titik lokasi terakhir.");
    } };
  }

  function toolbox() {
    const blk = (type, extra = {}) => ({ kind: "block", type, ...extra });
    const num = (n) => ({ shadow: { type: "math_number", fields: { NUM: n } } });
    const cmp = (sensor, op, n) => blk("logic_compare", { fields: { OP: op }, inputs: {
      A: { block: { type: "guardian_sensor_number", fields: { SENSOR: sensor } } }, B: num(n) } });
    return { kind: "categoryToolbox", contents: [
      { kind: "category", name: "Pemicu", colour: C_TRIGGER, contents: [
        blk("guardian_when_event"),
        blk("guardian_when_condition", { inputs: { COND: { block: {
          type: "logic_compare", fields: { OP: "GT" }, inputs: {
            A: { block: { type: "guardian_sensor_number", fields: { SENSOR: "bpm" } } }, B: num(120) } } } } }),
        blk("guardian_when_start")] },
      { kind: "category", name: "Kondisi", colour: C_COND, contents: [
        blk("controls_if"), blk("controls_if", { extraState: { hasElse: true } }),
        blk("logic_compare"), blk("logic_operation"), blk("logic_negate"), blk("logic_boolean"),
        blk("guardian_time_between"), cmp("battery_pct", "LT", 20), cmp("detect_conf", "GTE", 80)] },
      { kind: "category", name: "Sensor", colour: C_SENSOR, contents: [
        blk("guardian_sensor_number"), blk("guardian_sensor_bool"), blk("guardian_in_zone"),
        blk("guardian_event_number"), blk("guardian_event_text")] },
      { kind: "category", name: "Aksi", colour: C_ACTION, contents: [
        blk("guardian_play_sound"), blk("guardian_stop_sound"), blk("guardian_set_alarm"),
        blk("guardian_wait"), blk("guardian_record_event"),
        blk("controls_repeat_ext", { inputs: { TIMES: num(3) } })] },
      { kind: "category", name: "Telegram", colour: C_TG, contents: [
        blk("guardian_notify_event"), blk("guardian_telegram_text"), blk("guardian_telegram_photo"),
        blk("guardian_send_location")] },
      { kind: "category", name: "Angka & Teks", colour: 230, contents: [
        blk("math_number", { fields: { NUM: 0 } }), blk("text")] },
    ] };
  }

  // ---------------- editor ----------------
  function collectSounds(ws) {
    const out = new Set();
    const walk = (b) => {
      while (b) {
        if (b.type === "guardian_play_sound" && b.fields) out.add(String(b.fields.SOUND));
        for (const inp of Object.values(b.inputs || {})) walk(inp.block);
        b = b.next && b.next.block;
      }
    };
    for (const top of ((ws || {}).blocks || {}).blocks || []) walk(top);
    return out;
  }

  async function ensureBlockly() {
    if (window.Blockly && AU.ws) return;
    if (!AU.loading) {
      AU.loading = (async () => {
        if (!window.Blockly) {
          await loadScript(`${BLOCKLY}/blockly.min.js`);
          try { await loadScript(`${BLOCKLY}/msg/id.js`); } catch (_) { /* tetap bahasa Inggris */ }
        }
      })();
    }
    await AU.loading;
  }

  function showWarnings(warnings, errors) {
    $("#au-warn").innerHTML = (errors || []).map((e) => `<div class="err-box">Salah: ${esc(e)}</div>`).join("")
      + (warnings || []).map((w) => `<div class="warn-box">Perhatian: ${esc(w)}</div>`).join("");
  }

  function setMsg(t) { $("#au-msg").textContent = t; }

  async function loadFromServer() {
    let d;
    try {
      if (!online) throw new Error("Vest offline");       // jangan menunggu: aturan di vest dimuat begitu tersambung
      d = await api("/api/automation");
      AU.saved = true;
    } catch (e) {
      if (online || AU.ws) throw e;
      // vest offline: editor tetap bisa dicoba dengan template bawaan
      d = await (await fetch("/automation-default.json")).json();
      AU.saved = false;
    }
    AU.catalog = d.catalog;
    AU.sounds = d.catalog.sounds;
    AU.enabled = d.enabled;
    AU.refSounds = collectSounds(d.workspace);
    $("#au-enabled").checked = d.enabled;
    if (!AU.ws) {
      defineBlocks();
      $("#blockly-loading").remove();
      const small = window.innerWidth < 700;
      const theme = Blockly.Theme.defineTheme("guideo", { base: Blockly.Themes.Classic,
        fontStyle: { family: "Inter, system-ui, sans-serif" }, componentStyles: {
        workspaceBackgroundColour: "#ffffff", toolboxBackgroundColour: "#e0f3ff", toolboxForegroundColour: "#0c396e",
        flyoutBackgroundColour: "#f2f2f2", flyoutForegroundColour: "#292929", flyoutOpacity: 0.97,
        scrollbarColour: "#a3a3a3", scrollbarOpacity: 0.6, insertionMarkerColour: "#08366a",
        insertionMarkerOpacity: 0.3, cursorColour: "#08366a" } });
      AU.ws = Blockly.inject("blockly", {
        toolbox: toolbox(), renderer: "zelos", theme, media: `${BLOCKLY}/media/`,
        trashcan: true, sounds: false, comments: false, disable: false,
        zoom: { controls: true, wheel: true, pinch: true, startScale: small ? 0.6 : 0.75, maxScale: 2, minScale: 0.3 },
        move: { scrollbars: true, drag: true, wheel: false },
      });
      // editor berada di dalam layar yang bisa digulir: beri tahu Blockly agar posisi sentuh tetap tepat
      $("#tab-automation").addEventListener("scroll", () => { Blockly.hideChaff(); AU.ws.updateInverseScreenCTM(); }, { passive: true });
      AU.ws.addChangeListener((e) => { if (!e.isUiEvent && !AU.loadingWs) { AU.dirty = true; setMsg("Ada perubahan yang belum disimpan."); } });
    }
    AU.loadingWs = true;
    Blockly.Events.disable(); // event Blockly tiba belakangan: tanpa ini langsung dianggap "belum disimpan"
    try {
      AU.ws.clear();
      Blockly.serialization.workspaces.load(d.workspace, AU.ws);
    } finally { Blockly.Events.enable(); }
    AU.loadingWs = false;
    AU.dirty = false;
    showWarnings(d.warnings, d.errors);
    setMsg(!AU.saved ? "Vest offline. Ini template bawaan, bukan aturan yang tersimpan di vest." : d.is_default ? "Template bawaan, belum pernah diubah." : "Tersimpan di vest.");
    if (!d.active && d.enabled && d.errors && d.errors.length) setMsg("Aturan yang tersimpan rusak, jadi sistem bawaan yang dipakai.");
  }

  async function save(enabledOverride) {
    const enabled = enabledOverride ?? $("#au-enabled").checked;
    // susunan dari template bawaan tidak boleh menimpa aturan di vest yang belum pernah dilihat
    if (!online || !AU.saved) {
      $("#au-enabled").checked = AU.enabled;
      setMsg(online ? "Belum tersimpan. Tekan Batalkan dulu untuk memuat aturan yang ada di vest." : "Vest offline, belum tersimpan. Susunan blok tetap ada selama aplikasi tidak ditutup.");
      return;
    }
    setMsg("Menyimpan…");
    await once(["#au-save", "#au-revert", "#au-reset"].map($), async () => {
      try {
        const body = { enabled, workspace: Blockly.serialization.workspaces.save(AU.ws) };
        const d = await api("/api/automation", { method: "PUT", body });
        AU.enabled = d.enabled; AU.dirty = false;
        $("#au-enabled").checked = d.enabled;
        showWarnings(d.warnings, []);
        setMsg(`Tersimpan. ${d.enabled ? `${d.rules} aturan di bawah yang dijalankan.` : "Aturan di bawah tidak aktif, sistem bawaan yang dijalankan."}`);
      } catch (e) {
        const d = apiErr(e), wrong = e.message.startsWith("{");      // vest menolak isinya; selain itu soal sambungan
        $("#au-enabled").checked = AU.enabled;
        showWarnings(d.warnings, wrong ? d.errors || [errText(e)] : []);
        setMsg(wrong ? "Belum tersimpan. Perbaiki yang salah di bawah ini dulu." : `Gagal menyimpan: ${errText(e)}.`);
      }
    });
  }

  // ---------------- log ----------------
  async function loadLog() {
    if (currentTab !== "automation") { clearInterval(AU.logTimer); AU.logTimer = null; return; }
    try {
      const rows = await api("/api/automation/log");
      $("#au-log").innerHTML = rows.length ? rows.map((r) => `<div class="log-row">
        <b>${esc(r.ts.slice(11, 19))}</b> ${esc(r.rule)}${r.event ? ` <span class="muted">(${esc(r.event)})</span>` : ""}<br>
        ${esc((r.actions || []).join(" → ") || "-")}${r.error ? `<div class="err">Gagal: ${esc(r.error)}</div>` : ""}</div>`).join("")
        : "Belum ada aturan yang dijalankan";
    } catch (_) { /* abaikan */ }
  }

  // ---------------- pustaka suara ----------------
  async function loadSounds() {
    try {
      AU.sounds = await api("/api/sounds");
      const fmt = (s) => (s.duration_s != null ? `${num(s.duration_s)} s` : "");
      const btn = (act, s, title, ic) => `<button type="button" class="icon-btn" data-act="${act}" data-id="${esc(s.id)}" aria-label="${title}" title="${title}">${icon(ic)}</button>`;
      $("#snd-list").innerHTML = AU.sounds.map((s) => `<div class="sound">
        <div><p class="sound__name">${esc(s.label)}</p><p class="sound__dur">${[fmt(s), ownSound(s) ? "buatan sendiri" : ""].filter(Boolean).join(" · ")}</p></div>
        <div class="sound__actions">${btn("preview", s, "Dengar di HP ini", "play")}${btn("device", s, "Putar di speaker vest", "speaker")}${
          s.builtin ? "" : btn("loud", s, "Keraskan", "loud") + btn("del", s, "Hapus", "trash")}</div>
      </div>`).join("") || `<p class="empty">Belum ada suara.</p>`;
    } catch (e) { $("#snd-list").innerHTML = `<p class="empty">${online ? "Gagal dimuat: " + esc(errText(e)) : "Daftar suara tampil setelah vest tersambung."}</p>`; }
  }

  $("#snd-list").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const id = b.dataset.id, msg = $("#snd-msg");
    if (b.dataset.act === "preview") {
      const p = $("#snd-player");
      p.src = `/api/sounds/${encodeURIComponent(id)}/file`;
      p.play().catch((err) => { msg.textContent = "Tidak bisa diputar: " + err.message; });
    } else if (b.dataset.act === "device") {
      msg.textContent = "Memutar di vest…";
      try { const r = await api(`/api/sounds/${encodeURIComponent(id)}/play`, { method: "POST" }); msg.textContent = `Diputar di vest, ${num(r.duration_s)} s.`; }
      catch (err) { msg.textContent = "Gagal: " + errText(err); }
    } else if (b.dataset.act === "loud") {
      msg.textContent = "Mengeraskan…";
      try { const r = await api(`/api/sounds/${encodeURIComponent(id)}/enhance`, { method: "POST" }); msg.textContent = "Dikeraskan: " + loudTxt(r); await loadSounds(); }
      catch (err) { msg.textContent = "Gagal: " + errText(err); }
    } else if (b.dataset.act === "del") {
      if (!confirm(`Hapus suara "${id.replace("custom:", "")}"?`)) return;
      try { await api(`/api/sounds/${encodeURIComponent(id)}`, { method: "DELETE" }); msg.textContent = "Dihapus."; await loadSounds(); }
      catch (err) { msg.textContent = "Gagal: " + (apiErr(err).errors || [errText(err)])[0]; }
    }
  });

  function loudTxt(r) {
    if (r.lufs_after == null) return "";
    const g = r.gain_db ? ` (+${r.gain_db} dB)` : " (sudah keras)";
    return `${r.lufs_before ?? "?"} → ${r.lufs_after} LUFS${g}`;
  }

  async function uploadSound(name, blob) {
    const msg = $("#snd-msg");
    if (!name) { msg.textContent = "Isi nama suara dulu"; return false; }
    msg.textContent = "Mengunggah dan mengonversi…";
    const r = await fetch(`/api/sounds?name=${encodeURIComponent(name)}`, { method: "POST", body: blob,
      credentials: "same-origin", headers: { "Content-Type": blob.type || "application/octet-stream" } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { msg.textContent = "Gagal: " + (d.detail || r.status); return false; }
    msg.textContent = `Tersimpan sebagai "${d.label}" (${num(d.duration_s)} s, ${loudTxt(d) || "tanpa penguatan"}). Pilih di blok "putar suara".`;
    await loadSounds();
    return true;
  }

  $("#snd-file").addEventListener("change", () => {
    const f = $("#snd-file").files[0];
    if (f && !$("#snd-name").value) $("#snd-name").value = f.name.replace(/\.[^.]+$/, "").toLowerCase().replace(/[^a-z0-9_-]+/g, "_").slice(0, 40);
  });
  $("#snd-upload").addEventListener("click", async () => {
    const f = $("#snd-file").files[0];
    if (!f) { $("#snd-msg").textContent = "Pilih file audio dulu"; return; }
    if (await uploadSound($("#snd-name").value.trim(), f)) { $("#snd-file").value = ""; $("#snd-name").value = ""; }
  });

  // rekam dari mikrofon HP
  const REC = { rec: null, chunks: [], blob: null, t0: 0, timer: null };
  $("#snd-rec").addEventListener("click", async () => {
    const msg = $("#snd-msg");
    if (REC.rec && REC.rec.state === "recording") { REC.rec.stop(); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) { msg.textContent = "Browser ini tidak bisa merekam. Buka lewat alamat https."; return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      REC.chunks = []; REC.blob = null;
      REC.rec = new MediaRecorder(stream);
      REC.rec.ondataavailable = (e) => { if (e.data.size) REC.chunks.push(e.data); };
      REC.rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        clearInterval(REC.timer);
        REC.blob = new Blob(REC.chunks, { type: REC.rec.mimeType || "audio/webm" });
        const pv = $("#snd-rec-preview");
        pv.src = URL.createObjectURL(REC.blob); pv.classList.remove("hidden");
        $("#snd-rec-save").classList.remove("hidden");
        setBtn($("#snd-rec"), "rec", "Rekam ulang");
        msg.textContent = "Dengarkan hasilnya, isi nama, lalu tekan Simpan rekaman.";
      };
      REC.rec.start();
      REC.t0 = Date.now();
      setBtn($("#snd-rec"), "stop", "Stop");
      REC.timer = setInterval(() => {
        const s = (Date.now() - REC.t0) / 1000;
        $("#snd-rec-time").textContent = s.toFixed(0) + " s";
        if (s >= 60) REC.rec.stop();
      }, 250);
      msg.textContent = "Merekam, paling lama 60 detik…";
    } catch (e) { msg.textContent = "Mikrofon tidak bisa dibuka: " + e.message; }
  });
  $("#snd-rec-save").addEventListener("click", async () => {
    if (!REC.blob) return;
    if (await uploadSound($("#snd-name").value.trim() || "rekaman_" + Date.now() % 100000, REC.blob)) {
      $("#snd-rec-save").classList.add("hidden"); $("#snd-rec-preview").classList.add("hidden");
      $("#snd-rec-time").textContent = ""; setBtn($("#snd-rec"), "rec", "Rekam"); $("#snd-name").value = ""; REC.blob = null;
    }
  });

  // ---------------- tombol ----------------
  $("#au-save").addEventListener("click", () => save());
  $("#au-tidy").addEventListener("click", () => { if (AU.ws) { AU.ws.cleanUp(); AU.ws.scrollCenter(); } });
  const setFull = (on) => {
    $("#blockly-wrap").classList.toggle("full", on);
    setBtn($("#au-full"), on ? "close" : "full", on ? "Tutup layar penuh" : "Layar penuh");
    if (AU.ws) setTimeout(() => Blockly.svgResize(AU.ws), 50);
  };
  $("#au-full").addEventListener("click", () => setFull(!$("#blockly-wrap").classList.contains("full")));
  $("#au-enabled").addEventListener("change", () => {
    const on = $("#au-enabled").checked;
    if (!AU.ws) return;
    if (on && !confirm("Aktifkan aturan kustom? Aksi default diganti oleh blok di editor (yang sekarang ada di editor akan disimpan).")) {
      $("#au-enabled").checked = false; return;
    }
    save(on);
  });
  $("#au-revert").addEventListener("click", async () => {
    if (AU.dirty && !confirm("Buang perubahan yang belum disimpan?")) return;
    await loadFromServer().catch((e) => setMsg(`Gagal memuat: ${errText(e)}.`));
  });
  $("#au-reset").addEventListener("click", async () => {
    if (!confirm("Ganti semua blok dengan template default? Aturan kustom Anda akan hilang.")) return;
    try { await api("/api/automation/reset", { method: "POST" }); await loadFromServer(); setMsg("Kembali ke template bawaan."); }
    catch (e) { setMsg(`Gagal: ${errText(e)}.`); }
  });
  window.addEventListener("beforeunload", (e) => { if (AU.dirty) { e.preventDefault(); e.returnValue = ""; } });

  window.__guardianAutomation = { AU, defineBlocks, toolbox };  // untuk uji headless (tests/blockly_harness.js)

  // dipanggil app.js saat tab Otomasi dibuka
  window.openAutomation = async () => {
    loadSounds();
    if (!AU.logTimer) { loadLog(); AU.logTimer = setInterval(loadLog, 3000); }
    try {
      await ensureBlockly();
      if (!AU.ws || (online && !AU.saved && !AU.dirty)) await loadFromServer();
      else Blockly.svgResize(AU.ws);
    } catch (e) {
      const l = $("#blockly-loading");
      if (l) l.textContent = "Editor blok gagal dimuat: " + errText(e);
    }
  };
})();
