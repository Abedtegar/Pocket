/* GUIDEO: suara di browser, dipakai bicara langsung, dengar langsung, dan panggilan darurat. */
"use strict";

const Voice = {
  // G.711 µ-law: byte -> sampel -1..1
  ULAW: new Float32Array(256).map((_, i) => {
    const u = ~i & 0xff, s = (((u & 0x0f) << 3) + 132 << (u >> 4 & 7)) - 132;
    return (u & 0x80 ? -s : s) / 32768;
  }),
  encode(pcm) {
    return Uint8Array.from(new Int16Array(pcm), (v) => {
      const sign = v < 0 ? 0x80 : 0;
      v = Math.min(Math.abs(v), 32635) + 132;
      const exp = 24 - Math.clz32(v);          // bit tertinggi 7..14 -> 0..7
      return ~(sign | exp << 4 | v >> exp + 3 & 0x0f) & 0xff;
    });
  },

  /** Pemutar suara yang datang sepotong-sepotong. `push(buffer)` mengembalikan kekerasannya (RMS). */
  player(codec, rate, gain = 2) {
    const DELAY_S = 0.25, MAX_DELAY_S = 1.2;   // cadangan untuk jaringan yang tidak rata; lebih dari batas = dibuang
    const ctx = new AudioContext(), out = ctx.createGain();
    out.gain.value = gain;
    out.connect(ctx.destination);
    ctx.resume();
    let at = 0;
    return {
      ctx,
      push(buf) {
        const x = codec === "ulaw" ? Float32Array.from(new Uint8Array(buf), (b) => Voice.ULAW[b])
          : Float32Array.from(new Int16Array(buf), (v) => v / 32768);
        let sum = 0;
        for (const v of x) sum += v * v;
        const now = ctx.currentTime;
        if (at < now) at = now + DELAY_S;              // baru mulai, atau sempat kehabisan suara
        if (at <= now + MAX_DELAY_S) {                 // kiriman menumpuk: buang supaya tetap langsung
          const b = ctx.createBuffer(1, x.length, rate), n = ctx.createBufferSource();
          b.copyToChannel(x, 0);
          n.buffer = b;
          n.connect(out);
          n.start(at);
          at += x.length / rate;
        }
        return Math.sqrt(sum / (x.length || 1));
      },
      close() { ctx.close().catch(() => {}); },
    };
  },

  secure: () => window.isSecureContext && !!navigator.mediaDevices,
  openMic: () => navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }),

  /** Mikrofon -> kompresor + penguat -> onChunk(PCM16 20 ms, kekerasan). `rate` = laju sampelnya (biasanya 16000). */
  async capture(stream, onChunk) {
    const make = (o) => new AudioContext({ latencyHint: "interactive", ...o });
    let ctx, src;
    try { ctx = make({ sampleRate: 16000 }); await ctx.resume(); src = ctx.createMediaStreamSource(stream); }
    catch (_) { if (ctx) ctx.close(); ctx = make(); await ctx.resume(); src = ctx.createMediaStreamSource(stream); }
    const comp = ctx.createDynamicsCompressor(), gain = ctx.createGain();
    comp.threshold.value = -35; comp.knee.value = 10; comp.ratio.value = 6; comp.attack.value = 0.003; comp.release.value = 0.15;
    gain.gain.value = 2.0;
    src.connect(comp).connect(gain);
    let node;
    if (ctx.audioWorklet) {
      await ctx.audioWorklet.addModule("/talk-worklet.js");
      node = new AudioWorkletNode(ctx, "talk-processor");
      node.port.onmessage = (e) => onChunk(e.data.pcm, e.data.level);
      gain.connect(node);
    } else {
      node = ctx.createScriptProcessor(1024, 1, 1);
      node.onaudioprocess = (e) => {
        const f = e.inputBuffer.getChannelData(0), out = new Int16Array(f.length);
        let sum = 0;
        for (let i = 0; i < f.length; i++) { const v = Math.max(-1, Math.min(1, f[i])); out[i] = v < 0 ? v * 0x8000 : v * 0x7fff; sum += v * v; }
        onChunk(out.buffer, Math.sqrt(sum / f.length));
      };
      gain.connect(node);
      node.connect(ctx.destination);  // ScriptProcessor hanya jalan bila tersambung ke output (outputnya diam)
    }
    return {
      rate: ctx.sampleRate,
      flush() { if (node.port) node.port.postMessage("flush"); },
      stop() { try { node.disconnect(); } catch (_) { /* abaikan */ } if (ctx.state !== "closed") ctx.close().catch(() => {}); },
    };
  },

  /** PCM16 dari laju lain -> 16 kHz (HP yang menolak AudioContext 16 kHz). */
  to16k(pcm, rate) {
    if (rate === 16000) return pcm;
    const x = new Int16Array(pcm), n = Math.floor(x.length * 16000 / rate), out = new Int16Array(n), step = rate / 16000;
    for (let i = 0; i < n; i++) {                       // rata-rata selebar satu sampel keluaran
      const a = Math.floor(i * step), b = Math.max(a + 1, Math.min(x.length, Math.floor((i + 1) * step)));
      let s = 0;
      for (let k = a; k < b; k++) s += x[k];
      out[i] = s / (b - a);
    }
    return out.buffer;
  },
};
