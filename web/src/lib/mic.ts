// Mic capture for RTA (owned by Lane A). Captures one mic with an AudioWorklet, downsamples to
// 16 kHz mono 16-bit little-endian PCM, and emits 100 ms frames (3,200 bytes), per docs/contracts.md §2.
//
//   const mic = await startMic(ws);            // sends binary frames on an open gateway WebSocket
//   const mic = await startMic(ws, { deviceId, onLevel: (rms) => ... });
//   await mic.stop();

export const TARGET_RATE = 16000;
export const FRAME_SAMPLES = 1600; // 100 ms at 16 kHz
export const FRAME_BYTES = FRAME_SAMPLES * 2;

export interface MicOptions {
  deviceId?: string;
  /** Called about 10 times a second with the frame's RMS level (0..1). */
  onLevel?: (rms: number) => void;
  /** Called for every 100 ms frame, instead of / as well as sending on the socket. */
  onFrame?: (pcm: ArrayBuffer) => void;
}

export interface MicHandle {
  stop(): Promise<void>;
  readonly sampleRate: number;
  /** True while the browser holds audio until the next click or key press on the page. */
  readonly suspended: boolean;
}

// Runs on the audio thread. Downsamples with box-filter averaging (anti-aliasing for integer ratios
// like 48k -> 16k) and linear interpolation otherwise, then packs 1,600-sample Int16 frames.
const WORKLET_SOURCE = `
class Pcm16Downsampler extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.ratio = sampleRate / ${TARGET_RATE};
    this.pos = 0;            // fractional read position into the input stream
    this.carry = new Float32Array(0);
    this.frame = new Int16Array(${FRAME_SAMPLES});
    this.n = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    const buf = new Float32Array(this.carry.length + ch.length);
    buf.set(this.carry); buf.set(ch, this.carry.length);
    const r = this.ratio;
    let p = this.pos;
    while (p + r <= buf.length) {
      let s;
      if (r >= 1) {
        const a = Math.floor(p), b = Math.floor(p + r);
        let sum = 0; for (let i = a; i < b; i++) sum += buf[i];
        s = sum / Math.max(1, b - a);
      } else {
        const i = Math.floor(p), f = p - i;
        s = buf[i] * (1 - f) + (buf[i + 1] ?? buf[i]) * f;
      }
      s = Math.max(-1, Math.min(1, s));
      this.frame[this.n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this.n === ${FRAME_SAMPLES}) {
        const out = this.frame.buffer.slice(0);
        this.port.postMessage(out, [out]);
        this.n = 0;
      }
      p += r;
    }
    const keep = Math.floor(p);
    this.carry = buf.slice(keep);
    this.pos = p - keep;
    return true;
  }
}
registerProcessor("pcm16-downsampler", Pcm16Downsampler);
`;

function frameRms(pcm: ArrayBuffer): number {
  const v = new Int16Array(pcm);
  let sum = 0;
  for (let i = 0; i < v.length; i++) sum += v[i] * v[i];
  return Math.sqrt(sum / Math.max(1, v.length)) / 32768;
}

/** Start capturing. If `ws` is given, each frame is sent on it as a binary message while it is open. */
export async function startMic(ws: WebSocket | null, opts: MicOptions = {}): Promise<MicHandle> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      deviceId: opts.deviceId ? { exact: opts.deviceId } : undefined,
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });
  const ctx = new AudioContext();
  const url = URL.createObjectURL(new Blob([WORKLET_SOURCE], { type: "application/javascript" }));
  try {
    await ctx.audioWorklet.addModule(url);
  } finally {
    URL.revokeObjectURL(url);
  }
  const src = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, "pcm16-downsampler", { numberOfInputs: 1, numberOfOutputs: 0 });
  node.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
    const pcm = e.data;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(pcm);
    opts.onFrame?.(pcm);
    opts.onLevel?.(frameRms(pcm));
  };
  src.connect(node);
  if (ctx.state === "suspended") await ctx.resume().catch(() => {});
  // Browsers keep an AudioContext suspended until the page has had a click or key press. When the mic is
  // started from an effect (no gesture), resume on the first one instead of silently sending nothing.
  const resumeOnGesture = () => {
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
  };
  if (ctx.state === "suspended") {
    window.addEventListener("pointerdown", resumeOnGesture, { once: true });
    window.addEventListener("keydown", resumeOnGesture, { once: true });
  }

  return {
    sampleRate: ctx.sampleRate,
    get suspended() {
      return ctx.state === "suspended";
    },
    async stop() {
      window.removeEventListener("pointerdown", resumeOnGesture);
      window.removeEventListener("keydown", resumeOnGesture);
      node.port.onmessage = null;
      src.disconnect();
      node.disconnect();
      stream.getTracks().forEach((t) => t.stop());
      await ctx.close();
    },
  };
}

/** Audio input devices, for picking one headset per role. Labels appear after mic permission is granted. */
export async function listMics(): Promise<MediaDeviceInfo[]> {
  const all = await navigator.mediaDevices.enumerateDevices();
  return all.filter((d) => d.kind === "audioinput");
}
