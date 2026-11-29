// PCM player for relayed call audio. Plays 16 kHz mono int16 frames from two channels (agent, customer)
// through one AudioWorklet with a small jitter buffer per channel. See docs/plans/2026-11-20-two-way-audio-plan.md.

export const PLAY_RATE = 16000;
const PRIME_MS = 120; // start playing once this much is buffered; trim back to this on overflow
const MAX_MS = 400;

export interface PlayerStats {
  bufferedMs: number;
  underruns: number;
  droppedMs: number;
}

export interface PcmPlayer {
  push(channel: 0 | 1, pcm: ArrayBuffer): void;
  setMuted(muted: boolean): void;
  readonly suspended: boolean;
  stats(): PlayerStats;
  close(): Promise<void>;
}

// Runs on the audio thread. One ring buffer per channel, mixed into the output.
const WORKLET_SOURCE = `
const PRIME = ${(PLAY_RATE * PRIME_MS) / 1000};
const MAX = ${(PLAY_RATE * MAX_MS) / 1000};
class PcmPlayer extends AudioWorkletProcessor {
  constructor() {
    super();
    this.q = [[], []];          // arrays of Float32Array chunks
    this.len = [0, 0];
    this.off = [0, 0];          // read offset into the first chunk
    this.playing = [false, false];
    this.underruns = 0;
    this.dropped = 0;           // samples
    this.muted = false;
    this.tick = 0;
    this.port.onmessage = (e) => {
      const m = e.data;
      if (m.type === "pcm") {
        const i16 = new Int16Array(m.buf);
        const f = new Float32Array(i16.length);
        for (let i = 0; i < i16.length; i++) f[i] = i16[i] / 32768;
        const c = m.ch;
        this.q[c].push(f);
        this.len[c] += f.length;
        if (this.len[c] > MAX) this.trim(c);
      } else if (m.type === "mute") this.muted = m.value;
    };
  }
  trim(c) {
    let drop = this.len[c] - PRIME;
    this.dropped += drop;
    this.len[c] -= drop;
    while (drop > 0) {
      const head = this.q[c][0];
      const avail = head.length - this.off[c];
      if (avail <= drop) { this.q[c].shift(); this.off[c] = 0; drop -= avail; }
      else { this.off[c] += drop; drop = 0; }
    }
  }
  process(inputs, outputs) {
    const out = outputs[0][0];
    const n = out.length;
    for (let c = 0; c < 2; c++) {
      if (!this.playing[c]) {
        if (this.len[c] >= PRIME) this.playing[c] = true; else continue;
      }
      let w = 0;
      while (w < n) {
        const head = this.q[c][0];
        if (!head) { this.playing[c] = false; this.underruns++; break; }
        const take = Math.min(n - w, head.length - this.off[c]);
        if (!this.muted) for (let i = 0; i < take; i++) out[w + i] += head[this.off[c] + i];
        w += take;
        this.off[c] += take;
        this.len[c] -= take;
        if (this.off[c] >= head.length) { this.q[c].shift(); this.off[c] = 0; }
      }
    }
    for (let i = 0; i < n; i++) { const s = out[i]; out[i] = s > 1 ? 1 : s < -1 ? -1 : s; }
    if (++this.tick % 25 === 0) {
      this.port.postMessage({ buffered: Math.max(this.len[0], this.len[1]), underruns: this.underruns, dropped: this.dropped });
    }
    return true;
  }
}
registerProcessor("pcm-player", PcmPlayer);
`;

declare global {
  interface Window {
    __RTA_AUDIO__?: PlayerStats;
  }
}

export async function createPcmPlayer(): Promise<PcmPlayer> {
  const ctx = new AudioContext({ sampleRate: PLAY_RATE });
  const url = URL.createObjectURL(new Blob([WORKLET_SOURCE], { type: "application/javascript" }));
  try {
    await ctx.audioWorklet.addModule(url);
  } finally {
    URL.revokeObjectURL(url);
  }
  const node = new AudioWorkletNode(ctx, "pcm-player", { numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [1] });
  node.connect(ctx.destination);
  let last: PlayerStats = { bufferedMs: 0, underruns: 0, droppedMs: 0 };
  node.port.onmessage = (e: MessageEvent<{ buffered: number; underruns: number; dropped: number }>) => {
    last = {
      bufferedMs: Math.round((e.data.buffered / PLAY_RATE) * 1000),
      underruns: e.data.underruns,
      droppedMs: Math.round((e.data.dropped / PLAY_RATE) * 1000),
    };
    window.__RTA_AUDIO__ = last;
  };
  window.__RTA_AUDIO__ = last;

  const resume = () => {
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
  };
  resume();
  window.addEventListener("pointerdown", resume);
  window.addEventListener("keydown", resume);

  return {
    push(channel, pcm) {
      if (pcm.byteLength < 2) return;
      const buf = pcm.byteLength % 2 ? pcm.slice(0, pcm.byteLength - 1) : pcm;
      node.port.postMessage({ type: "pcm", ch: channel, buf }, [buf]);
    },
    setMuted(muted) {
      node.port.postMessage({ type: "mute", value: muted });
    },
    get suspended() {
      return ctx.state === "suspended";
    },
    stats: () => last,
    async close() {
      window.removeEventListener("pointerdown", resume);
      window.removeEventListener("keydown", resume);
      node.port.onmessage = null;
      node.disconnect();
      await ctx.close().catch(() => {});
      if (window.__RTA_AUDIO__ === last) delete window.__RTA_AUDIO__;
    },
  };
}
