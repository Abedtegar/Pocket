/* AudioWorklet: Float32 dari mikrofon → PCM Int16 blok 20 ms + level RMS, dikirim ke talk.js. */
class TalkProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = Math.round(sampleRate / 50);  // 20 ms
    this.buf = new Int16Array(this.block);
    this.n = 0;
    this.sum = 0;
    this.port.onmessage = (e) => { if (e.data === "flush") this.flush(); };
  }

  flush() {
    if (this.n === 0) return;
    const out = this.buf.slice(0, this.n);
    this.port.postMessage({ pcm: out.buffer, level: Math.sqrt(this.sum / this.n) }, [out.buffer]);
    this.n = 0;
    this.sum = 0;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      const v = Math.max(-1, Math.min(1, ch[i]));
      this.buf[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      this.sum += v * v;
      if (this.n === this.block) this.flush();
    }
    return true;
  }
}

registerProcessor("talk-processor", TalkProcessor);
