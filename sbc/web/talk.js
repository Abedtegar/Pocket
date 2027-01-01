/* Guardian — bicara langsung (tahan-untuk-bicara) dari HP orang tua ke speaker anak.
 * mic → kompresor + penguat → AudioWorklet (PCM16, 20 ms) → WebSocket /ws/talk → aplay di Orange Pi. */
"use strict";

(() => {
  const btn = $("#talk-btn"), msgEl = $("#talk-msg"), level = $("#talk-level"), label = $("#talk-label");
  const MAX_S = 120;
  const T = { stream: null, releaseTimer: null, pressed: false, session: null };
  const say = (t) => { msgEl.textContent = t; };
  const idleText = "Tahan tombol lalu bicara: suara Anda keluar di speaker anak (jeda ±0,5 detik).";

  async function getMic() {
    clearTimeout(T.releaseTimer);
    if (T.stream && T.stream.getTracks().some((t) => t.readyState === "live")) return { stream: T.stream, prompted: false };
    const t0 = performance.now();
    T.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    // izin baru diberikan lewat dialog -> jari kemungkinan sudah dilepas
    return { stream: T.stream, prompted: performance.now() - t0 > 600 };
  }

  function releaseMicLater() {
    clearTimeout(T.releaseTimer);
    T.releaseTimer = setTimeout(() => {
      if (T.stream && !T.session) { T.stream.getTracks().forEach((t) => t.stop()); T.stream = null; }
    }, 30000);
  }

  function makeContext() {
    try { return new AudioContext({ sampleRate: 16000, latencyHint: "interactive" }); }
    catch (_) { return new AudioContext({ latencyHint: "interactive" }); }
  }

  async function start() {
    if (!window.isSecureContext || !navigator.mediaDevices) {
      say("Bicara langsung butuh HTTPS: buka lewat https://guardian.tail872fdf.ts.net"); return;
    }
    if (T.session) return;
    if (!online) { say("Vest offline. Bicara langsung bisa dipakai setelah vest tersambung."); return; }
    T.pressed = true;
    btn.classList.add("wait");
    label.textContent = "menyambung…";
    let mic;
    try { mic = await getMic(); }
    catch (e) { reset(); say("Mikrofon ditolak/tidak tersedia: " + e.message); return; }
    if (mic.prompted || !T.pressed) { reset(); say("Mikrofon diizinkan. Sekarang tahan tombol untuk bicara."); return; }

    const s = { ws: null, ctx: null, node: null, ready: false, queue: [], t0: 0, timer: null, sentBytes: 0 };
    T.session = s;
    try {
      s.ctx = makeContext();
      await s.ctx.resume();
      let src;
      try { src = s.ctx.createMediaStreamSource(mic.stream); }
      catch (_) { s.ctx.close(); s.ctx = new AudioContext({ latencyHint: "interactive" }); src = s.ctx.createMediaStreamSource(mic.stream); }
      const comp = s.ctx.createDynamicsCompressor();
      comp.threshold.value = -35; comp.knee.value = 10; comp.ratio.value = 6; comp.attack.value = 0.003; comp.release.value = 0.15;
      const gain = s.ctx.createGain();
      gain.gain.value = 2.0;
      src.connect(comp).connect(gain);
      const onChunk = (pcm, lvl) => {
        level.style.width = Math.min(100, Math.round(lvl * 400)) + "%";
        if (!s.ws) return;
        if (s.ready && s.ws.readyState === 1) {
          if (s.ws.bufferedAmount < 64000) { s.ws.send(pcm); s.sentBytes += pcm.byteLength; } // jaringan macet: buang
        } else if (s.queue.length < 50) s.queue.push(pcm);
      };
      if (s.ctx.audioWorklet) {
        await s.ctx.audioWorklet.addModule("/talk-worklet.js");
        s.node = new AudioWorkletNode(s.ctx, "talk-processor");
        s.node.port.onmessage = (e) => onChunk(e.data.pcm, e.data.level);
        gain.connect(s.node);
      } else {
        s.node = s.ctx.createScriptProcessor(1024, 1, 1);
        s.node.onaudioprocess = (e) => {
          const f = e.inputBuffer.getChannelData(0), out = new Int16Array(f.length);
          let sum = 0;
          for (let i = 0; i < f.length; i++) { const v = Math.max(-1, Math.min(1, f[i])); out[i] = v < 0 ? v * 0x8000 : v * 0x7fff; sum += v * v; }
          onChunk(out.buffer, Math.sqrt(sum / f.length));
        };
        gain.connect(s.node);
        s.node.connect(s.ctx.destination);  // ScriptProcessor hanya jalan bila tersambung ke output (outputnya diam)
      }

      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      s.ws = new WebSocket(`${proto}//${location.host}/ws/talk`);
      s.ws.binaryType = "arraybuffer";
      s.ws.onopen = () => s.ws.send(JSON.stringify({ rate: s.ctx.sampleRate }));
      s.ws.onmessage = (e) => {
        let d; try { d = JSON.parse(e.data); } catch (_) { return; }
        if (d.type === "ready") {
          s.ready = true;
          for (const pcm of s.queue.splice(0)) s.ws.send(pcm);
          if (!T.pressed) { stop(); return; }
          btn.classList.remove("wait"); btn.classList.add("live");
          s.t0 = Date.now();
          s.timer = setInterval(() => {
            const sec = (Date.now() - s.t0) / 1000;
            label.textContent = `bicara… ${Math.floor(sec)} s`;
            say(`Lepas untuk berhenti (maks ${MAX_S} s).`);
            if (sec >= MAX_S) stop();
          }, 250);
        } else if (d.type === "done") {
          say(`Terkirim ${d.audio_s} s suara.` + (d.error ? " Peringatan: " + d.error : ""));
        }
      };
      s.ws.onclose = (e) => {
        const reasons = { 4401: "Login diperlukan, muat ulang aplikasi.", 4403: "Hanya untuk pengelola.", 4409: "Sedang dipakai orang lain, coba lagi nanti.",
                          4503: "Speaker tidak siap: " + (e.reason || "cek kartu suara") };
        if (reasons[e.code]) say(reasons[e.code]);
        else if (!s.ready) say("Tidak bisa menyambung ke vest.");
        cleanup(s);
      };
      s.ws.onerror = () => {};
    } catch (e) {
      say("Gagal memulai: " + e.message);
      cleanup(s);
    }
  }

  function stop() {
    T.pressed = false;
    const s = T.session;
    if (!s) { reset(); return; }
    if (s.node && s.node.port) s.node.port.postMessage("flush");
    // beri waktu blok terakhir terkirim, lalu minta server menutup sesi
    setTimeout(() => {
      if (s.ws && s.ws.readyState === 1) s.ws.send("stop");
      else if (s.ws && s.ws.readyState === 0) s.ws.close();
      stopAudio(s);
      btn.classList.remove("live", "wait");
      label.textContent = "Tahan untuk bicara";
      level.style.width = "0";
    }, 60);
  }

  function stopAudio(s) {
    clearInterval(s.timer);
    try { if (s.node) s.node.disconnect(); } catch (_) { /* abaikan */ }
    if (s.ctx && s.ctx.state !== "closed") s.ctx.close().catch(() => {});
  }

  function cleanup(s) {
    stopAudio(s);
    if (T.session === s) T.session = null;
    reset();
    releaseMicLater();
  }

  function reset() {
    btn.classList.remove("live", "wait");
    label.textContent = "Tahan untuk bicara";
    level.style.width = "0";
    if (!T.session) T.pressed = false;
  }

  btn.addEventListener("pointerdown", (e) => { e.preventDefault(); btn.setPointerCapture?.(e.pointerId); start(); });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) btn.addEventListener(ev, () => { if (T.pressed || T.session) stop(); });
  btn.addEventListener("contextmenu", (e) => e.preventDefault());
  // keyboard (laptop): tahan spasi/enter saat tombol fokus
  btn.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); start(); } });
  btn.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") stop(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden && T.session) stop(); });
  document.addEventListener("vestlink", () => { if (!T.session) say(idleText); });
  say(idleText);
})();
