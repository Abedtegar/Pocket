/* GUIDEO: dengar langsung suara di sekitar anak. /ws/listen -> PCM 16 kHz (hotspot) atau µ-law 8 kHz (internet). */
"use strict";

(() => {
  const btn = $("#listen-btn"), msg = $("#listen-msg"), level = $("#listen-level");
  const IDLE = "Vest berbunyi pendek saat Anda mulai mendengarkan.";
  let S = null;

  function start() {
    const s = S = { out: null, ws: null, t0: 0, timer: null, ready: false };
    btn.classList.add("wait");
    btn.textContent = "Berhenti";
    msg.textContent = "Menyambung…";
    s.ws = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/listen`);
    s.ws.binaryType = "arraybuffer";
    s.ws.onmessage = (e) => {
      if (S !== s) return;
      if (typeof e.data !== "string") { level.style.width = Math.min(100, Math.round(s.out.push(e.data) * 500)) + "%"; return; }
      const d = JSON.parse(e.data);
      if (d.type === "ready") {
        Object.assign(s, { ready: true, out: Voice.player(d.codec, d.rate), t0: Date.now() });
        btn.classList.replace("wait", "live");
        s.timer = setInterval(() => {
          msg.textContent = `Mendengarkan… ${Math.floor((Date.now() - s.t0) / 1000)} s (maks ${Math.round(d.max_s / 60)} menit). Hening saat speaker vest berbunyi.`;
        }, 500);
      } else if (d.type === "done") stop(s, `Selesai, ${d.seconds} s.`);
    };
    s.ws.onclose = (e) => {
      const why = { 4401: "Login diperlukan, muat ulang aplikasi.", 4403: "Hanya untuk pengelola.", 4409: "Sedang didengarkan HP lain, coba lagi nanti.",
                    4503: "Tidak bisa: " + (e.reason || "mikrofon tidak siap") };
      stop(s, why[e.code] || (s.ready ? "Sambungan terputus." : "Tidak bisa menyambung ke vest."));
    };
  }

  function stop(s, text) {
    if (!s || S !== s) return;
    S = null;
    clearInterval(s.timer);
    if (s.ws.readyState === 1) s.ws.send("stop");
    s.ws.close();
    if (s.out) s.out.close();
    btn.classList.remove("wait", "live");
    btn.textContent = "Dengarkan";
    level.style.width = "0";
    msg.textContent = text || IDLE;
  }

  btn.addEventListener("click", () => { if (S) stop(S); else if (online) start(); else msg.textContent = "Vest offline. Dengar langsung bisa dipakai setelah vest tersambung."; });
  // layar mati atau pindah aplikasi: jangan terus memakai kuota dan jangan mendengar tanpa sadar
  document.addEventListener("visibilitychange", () => { if (document.hidden && S) stop(S, "Berhenti karena aplikasi ditutup."); });
  document.addEventListener("vestlink", () => { if (!S) msg.textContent = IDLE; });
  msg.textContent = IDLE;
})();
