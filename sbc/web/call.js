/* GUIDEO: panggilan darurat. Sirene sampai dijawab, suara dua arah lewat /ws/call (µ-law 16 kHz).
 * Keadaannya dari vest (pesan "call" di /ws, guardian/emergency.py); kartunya menumpang pop-up alarm kejadian itu. */
"use strict";

(() => {
  const box = $("#call"), text = $("#call-text"), level = $("#call-level"), bar = $("#call-bar");
  const answerBtn = $("#call-answer"), talkBtn = $("#call-talk");
  let call = null, L = null;            // L = sambungan suara HP ini
  let quiet = null, siren = null;       // quiet = id panggilan yang sirenenya didiamkan di HP ini
  let note = "", lastOn = null;

  const mine = () => call && alarms[0] && alarms[0].id === call.id;
  document.addEventListener("call", (e) => {
    call = e.detail && e.detail.phase !== "ended" ? e.detail : null;
    if (!call) { leave(); quiet = null; note = ""; }
    else if (quiet !== call.id && !alarms.some((a) => a.id === call.id)) show();
    if (call && quiet === call.id && call.phase === "ringing" && call.on && lastOn === false) { quiet = null; show(); }   // ditekan lagi
    lastOn = call ? call.on : null;
    render();
    autoAnswer();
  });

  /** Munculkan kartunya, juga bila halaman baru dibuka setelah kejadian. */
  async function show() {
    const id = call.id;
    if (!alarms.some((a) => a.id === id)) {
      const evs = await api("/api/events?limit=50").catch(() => []);
      const ev = evs.find((x) => x.id === id);
      if (!ev || !call || call.id !== id) return;
      pushAlarm(ev);
    }
    render();
  }

  function render() {
    const on = mine();
    box.classList.toggle("hidden", !on);
    bar.classList.toggle("hidden", !call || !!on);
    $("#alarm-ack").textContent = on ? "Tandai aman" : "Tandai ditangani";
    $("#alarm-close").textContent = !on ? "Tutup" : L ? "Tutup telepon" : call.phase === "ringing" ? "Diamkan" : "Tutup";
    setSiren(!!call && call.phase === "ringing" && quiet !== call.id && !L);
    if (!on) return;
    const talker = L && L.me === "talker", phone = call.audio === "phone";
    answerBtn.classList.toggle("hidden", !!L);
    answerBtn.lastChild.textContent = call.phase === "ringing" ? "Jawab" : "Ikut mendengar";
    talkBtn.classList.toggle("hidden", !talker || !L.mic || !call.audio);
    talkBtn.textContent = phone ? (L && L.muted ? "Nyalakan mikrofon" : "Bisukan mikrofon") : L && L.speaking ? "Bicara…" : "Tahan untuk bicara";
    level.parentElement.classList.toggle("hidden", !L);
    const who = call.origin === "phone" ? "HP anak" : "vest";
    const state = !call.on ? `Tombol darurat sudah dimatikan di ${who}. Tandai aman bila sudah dipastikan.`
      : !L ? (call.phase === "ringing" ? "Suara anak sedang direkam. Tekan Jawab untuk mendengar dan berbicara." : `Dijawab ${call.answered_by}.`)
      : !call.audio ? "Menunggu suara dari HP anak…"
      : !talker ? `Anda ikut mendengar. Yang berbicara: ${call.talker || "belum ada"}.`
      : phone ? "Tersambung dua arah dengan HP anak." : "Suara dari mikrofon vest. Saat Anda bicara, suara dari sana berhenti sebentar.";
    text.textContent = [state, note].filter(Boolean).join("\n");
  }
  // tombol Jawab di notifikasi APK: langsung tersambung begitu panggilannya diketahui
  function autoAnswer() { if (call && !L && App.state.answer === call.id) { quiet = null; show(); join(); } }
  document.addEventListener("appstate", autoAnswer);
  new MutationObserver(render).observe($("#alarm"), { attributes: true, attributeFilter: ["data-id", "class"] });

  // ---- sambungan suara ----
  function join() {
    if (L || !call) return;
    if (!online) { note = "Vest offline. Menunggu tersambung lagi."; render(); return; }
    note = "";
    const s = L = { ws: null, out: Voice.player("ulaw", 16000), me: null, mic: null, stream: null, muted: false, speaking: false, asked: false };
    s.ws = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/call`);
    s.ws.binaryType = "arraybuffer";
    s.ws.onopen = () => s.ws.send(JSON.stringify({ do: "answer" }));
    s.ws.onmessage = (e) => {
      if (L !== s) return;
      if (typeof e.data !== "string") { level.style.width = Math.min(100, Math.round(s.out.push(e.data) * 500)) + "%"; return; }
      const d = JSON.parse(e.data);
      if (d.type === "state") {
        call = d; s.me = d.me;
        if (s.me === "talker" && !s.asked) { s.asked = true; openMic(s); }
      } else if (d.type === "speaking") s.speaking = d.on;
      else if (d.type === "error") { s.speaking = false; note = d.text; }
      else if (d.type === "ended") { leave(); return; }
      render();
    };
    s.ws.onclose = (e) => {
      if (L !== s) return;
      leave();
      note = e.code === 4401 ? "Login diperlukan, muat ulang aplikasi." : "Sambungan suara terputus. Tekan tombol untuk menyambung lagi.";
      render();
    };
    if (navigator.vibrate) navigator.vibrate(0);
    App.send("call", { live: true });       // APK: jangan pindah jalur di tengah panggilan
    render();
  }

  async function openMic(s) {
    if (!Voice.secure()) { note = "Anda bisa mendengar, tetapi berbicara butuh alamat HTTPS."; render(); return; }
    try {
      s.stream = await Voice.openMic();
      if (L !== s) { closeMic(s); return; }
      const mic = await Voice.capture(s.stream, (pcm) => {
        const send = call && (call.audio === "phone" ? !s.muted : s.speaking);
        if (L === s && s.mic && send && s.ws.readyState === 1 && s.ws.bufferedAmount < 16000) s.ws.send(Voice.encode(Voice.to16k(pcm, s.mic.rate)));
      });
      s.mic = mic;
      if (L !== s) closeMic(s);
    } catch (e) { note = "Mikrofon tidak bisa dipakai: " + e.message; }
    render();
  }
  function closeMic(s) {
    if (s.mic) s.mic.stop();
    if (s.stream) s.stream.getTracks().forEach((t) => t.stop());
    s.mic = s.stream = null;
  }
  function leave() {
    const s = L;
    if (!s) return;
    L = null;
    closeMic(s);
    s.out.close();
    if (s.ws.readyState < 2) s.ws.close();
    level.style.width = "0";
    App.send("call", { live: false });
    render();
  }

  // ---- tombol ----
  answerBtn.addEventListener("click", join);
  const hold = (on) => {
    if (!L || !call || call.audio !== "vest" || L.ws.readyState !== 1) return;
    L.ws.send(JSON.stringify({ do: "talk", on }));
    if (!on) L.speaking = false;
  };
  talkBtn.addEventListener("pointerdown", (e) => { if (call && call.audio === "vest") { e.preventDefault(); talkBtn.setPointerCapture(e.pointerId); hold(true); } });
  for (const ev of ["pointerup", "pointercancel"]) talkBtn.addEventListener(ev, () => hold(false));
  talkBtn.addEventListener("contextmenu", (e) => e.preventDefault());
  talkBtn.addEventListener("click", () => { if (L && call && call.audio === "phone") { L.muted = !L.muted; render(); } });
  bar.addEventListener("click", () => { quiet = call && call.id; show(); });
  $("#alarm-close").addEventListener("click", () => {          // sebelum pendengar di app.js menutup kartunya
    if (!mine() || !alarmTapOk()) return;
    quiet = call.id;
    App.send("silence", { id: call.id });
    leave();
  }, { capture: true });

  // ---- sirene: di APK dibunyikan aplikasinya (volume alarm, juga saat layar mati) ----
  function setSiren(on) {
    if (on === !!siren) return;
    if (!on) { clearInterval(siren.timer); siren.osc.stop(); if (navigator.vibrate) navigator.vibrate(0); siren = null; return; }
    if (App.ready || !audioCtx) return;
    const osc = audioCtx.createOscillator(), g = audioCtx.createGain(), t = audioCtx.currentTime;
    osc.type = "square";
    g.gain.value = 0.25;
    for (let i = 0; i < 600; i++) {                            // naik turun tiap detik, paling lama 10 menit
      osc.frequency.linearRampToValueAtTime(700, t + i);
      osc.frequency.linearRampToValueAtTime(1500, t + i + 0.5);
    }
    osc.connect(g).connect(audioCtx.destination);
    osc.start(t);
    siren = { osc, timer: setInterval(() => { if (navigator.vibrate) navigator.vibrate([400, 200, 400]); }, 1200) };
  }
})();
