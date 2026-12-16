/* Tiruan tombol "Tahan untuk bicara" untuk demo: tampilannya sama (kelas wait -> live), mikrofon tidak dipakai. */
"use strict";
(() => {
  const btn = $("#talk-btn"), msg = $("#talk-msg"), level = $("#talk-level"), label = $("#talk-label");
  let t = null, w = null, t0 = 0;
  function start() {
    if (t || w) return;
    btn.classList.add("wait"); label.textContent = "menyambung…";
    w = setTimeout(() => {
      w = null; t0 = Date.now(); window.__demoTalk(true);
      btn.classList.remove("wait"); btn.classList.add("live");
      t = setInterval(() => { label.textContent = `bicara… ${Math.floor((Date.now() - t0) / 1000)} s`;
        msg.textContent = "Lepas untuk berhenti (maks 120 s)."; level.style.width = 20 + Math.random() * 70 + "%"; }, 120);
    }, 400);
  }
  function stop() {
    if (!t && !w) return;
    if (t) msg.textContent = `Terkirim ${((Date.now() - t0) / 1000).toFixed(1)} s suara.`;
    clearTimeout(w); clearInterval(t); t = w = null; window.__demoTalk(false);
    btn.classList.remove("wait", "live"); label.textContent = "Tahan untuk bicara"; level.style.width = "0";
  }
  btn.addEventListener("pointerdown", (e) => { e.preventDefault(); btn.setPointerCapture?.(e.pointerId); start(); });
  for (const ev of ["pointerup", "pointercancel"]) btn.addEventListener(ev, stop);
  btn.addEventListener("contextmenu", (e) => e.preventDefault());
  btn.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); start(); } });
  btn.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") stop(); });
})();
