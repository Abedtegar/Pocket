/* GUIDEO: dengar langsung suara di sekitar anak. /ws/listen -> PCM 16 kHz (hotspot) atau µ-law 8 kHz (internet). */
"use strict";

(() => {
  const btn = $("#listen-btn"), msg = $("#listen-msg"), level = $("#listen-level");
  const DELAY_S = 0.25, MAX_DELAY_S = 1.2;   // cadangan untuk jaringan yang tidak rata; lebih dari batas = dibuang
  const IDLE = "Vest berbunyi pendek saat Anda mulai mendengarkan.";
  let S = null;

  const ULAW = new Float32Array(256).map((_, i) => {
    const u = ~i & 0xff, s = (((u & 0x0f) << 3) + 132 << (u >> 4 & 7)) - 132;
    return (u & 0x80 ? -s : s) / 32768;
  });
  function decode(buf, codec) {
    if (codec === "ulaw") return Float32Array.from(new Uint8Array(buf), (b) => ULAW[b]);
    return Float32Array.from(new Int16Array(buf), (v) => v / 32768);
  }

  function play(s, buf) {
    const x = decode(buf, s.codec), now = s.ctx.currentTime;
    let sum = 0;
    for (const v of x) sum += v * v;
    level.style.width = Math.min(100, Math.round(Math.sqrt(sum / x.length) * 500)) + "%";
    if (s.at < now) s.at = now + DELAY_S;              // baru mulai, atau sempat kehabisan suara
    if (s.at > now + MAX_DELAY_S) return;              // kiriman menumpuk: buang supaya tetap langsung
    const b = s.ctx.createBuffer(1, x.length, s.rate), n = s.ctx.createBufferSource();
    b.copyToChannel(x, 0);
    n.buffer = b;
    n.connect(s.out);
    n.start(s.at);
    s.at += x.length / s.rate;
  }

  function start() {
    const s = S = { ctx: new AudioContext(), ws: null, at: 0, rate: 16000, codec: "pcm", t0: 0, timer: null, ready: false };
    s.out = s.ctx.createGain();
    s.out.gain.value = 2;
    s.out.connect(s.ctx.destination);
    s.ctx.resume();
    btn.classList.add("wait");
    btn.textContent = "Berhenti";
    msg.textContent = "Menyambung…";
    s.ws = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/listen`);
    s.ws.binaryType = "arraybuffer";
    s.ws.onmessage = (e) => {
      if (S !== s) return;
      if (typeof e.data !== "string") { play(s, e.data); return; }
      const d = JSON.parse(e.data);
      if (d.type === "ready") {
        Object.assign(s, { ready: true, rate: d.rate, codec: d.codec, t0: Date.now() });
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
    s.ctx.close().catch(() => {});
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
