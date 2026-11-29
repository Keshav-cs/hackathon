import { ClientCommand, ServerEvent, parseServerEvent } from "./contracts";

export interface LoggedCommand {
  command: ClientCommand;
  sentAtIso: string;
  t_ms: number;
}

declare global {
  interface Window {
    __RTA_COMMANDS__?: LoggedCommand[];
  }
}

export function recordSentCommand(command: ClientCommand, t_ms: number): LoggedCommand {
  const entry: LoggedCommand = {
    command,
    sentAtIso: new Date().toISOString(),
    t_ms,
  };
  if (typeof window !== "undefined") {
    if (!Array.isArray(window.__RTA_COMMANDS__)) {
      window.__RTA_COMMANDS__ = [];
    }
    window.__RTA_COMMANDS__.push(entry);
  }
  return entry;
}

export function parseEventsJsonl(text: string): ServerEvent[] {
  const events: ServerEvent[] = [];
  const lines = text.split(/\r?\n/);
  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const parsed = JSON.parse(trimmed);
      const ev = parseServerEvent(parsed);
      if (ev) events.push(ev);
    } catch {
      // Ignore malformed lines
    }
  }
  return events;
}

export interface FakePlayerCallbacks {
  onEvent: (event: ServerEvent) => void;
  /** Called before the stream is replayed from the start (a backward seek): clear whatever the events built up. */
  onReset?: () => void;
  onTick?: (elapsedMs: number) => void;
  onComplete?: () => void;
  onError?: (err: string) => void;
}

/**
 * Plays fixtures/events.jsonl at the recorded t_ms timestamps.
 * Supports real-time (1x default) as well as pause/resume, speed adjustment, and restart.
 */
export class FakeEventPlayer {
  private events: ServerEvent[] = [];
  private cursor = 0;
  private elapsedMs = 0;
  private speed = 1;
  private playing = false;
  private lastPerfMs = 0;
  private timerId: number | null = null;
  private tickId: number | null = null;
  private callbacks: FakePlayerCallbacks;
  private disposed = false;

  constructor(callbacks: FakePlayerCallbacks, initialSpeed = 1) {
    this.callbacks = callbacks;
    this.speed = Math.max(0.25, Math.min(20, initialSpeed));
  }

  async loadAndStart(url = "/events.jsonl"): Promise<void> {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (!res.ok) {
        throw new Error(`Failed to fetch ${url}: HTTP ${res.status}`);
      }
      const text = await res.text();
      if (this.disposed) return;
      this.events = parseEventsJsonl(text);
      this.cursor = 0;
      this.elapsedMs = 0;
      this.play();
    } catch (err) {
      this.callbacks.onError?.(err instanceof Error ? err.message : String(err));
    }
  }

  getTotalMs(): number {
    if (this.events.length === 0) return 0;
    return this.events[this.events.length - 1].t_ms;
  }

  getSpeed(): number {
    return this.speed;
  }

  /** Current position in the recording, including the part of a tick that has not been reported yet. */
  getElapsedMs(): number {
    if (!this.playing) return this.elapsedMs;
    return Math.min(this.getTotalMs(), this.elapsedMs + (performance.now() - this.lastPerfMs) * this.speed);
  }

  /**
   * Jump to `targetMs` (clamped to the recording). Forward: the events in between are applied at once. Backward: the
   * screen is reset and the stream replayed up to the target, because events can't be undone. Keeps playing if it was.
   */
  seekTo(targetMs: number): void {
    if (this.disposed || this.events.length === 0) return;
    const target = Math.max(0, Math.min(this.getTotalMs(), targetMs));
    const wasPlaying = this.playing;
    const now = this.getElapsedMs();
    this.clearTimers();
    this.playing = false;
    if (target < now) {
      this.callbacks.onReset?.();
      this.cursor = 0;
    }
    while (this.cursor < this.events.length && this.events[this.cursor].t_ms <= target) {
      this.callbacks.onEvent(this.events[this.cursor++]);
    }
    this.elapsedMs = target;
    this.callbacks.onTick?.(target);
    if (this.cursor >= this.events.length) {
      this.callbacks.onComplete?.();
    } else if (wasPlaying) {
      this.play();
    }
  }

  isPlaying(): boolean {
    return this.playing;
  }

  setSpeed(nextSpeed: number): void {
    const clamped = Math.max(0.25, Math.min(20, nextSpeed));
    if (this.playing) {
      this.syncElapsed();
    }
    this.speed = clamped;
    if (this.playing) {
      this.scheduleNext();
    }
  }

  play(): void {
    if (this.disposed || this.playing) return;
    if (this.cursor >= this.events.length) return;
    this.playing = true;
    this.lastPerfMs = performance.now();
    this.startClockTick();
    this.drainDueAndSchedule();
  }

  pause(): void {
    if (!this.playing) return;
    this.syncElapsed();
    this.playing = false;
    this.clearTimers();
  }

  restart(): void {
    this.clearTimers();
    this.playing = false;
    this.cursor = 0;
    this.elapsedMs = 0;
    this.callbacks.onTick?.(0);
    this.play();
  }

  /** Fast-forward synchronously to the end of the fixture stream (for quick post-call testing). */
  skipToEnd(): void {
    this.clearTimers();
    this.playing = false;
    while (this.cursor < this.events.length) {
      const ev = this.events[this.cursor++];
      this.elapsedMs = ev.t_ms;
      this.callbacks.onEvent(ev);
    }
    this.callbacks.onTick?.(this.elapsedMs);
    this.callbacks.onComplete?.();
  }

  dispose(): void {
    this.disposed = true;
    this.playing = false;
    this.clearTimers();
  }

  private syncElapsed(): void {
    const now = performance.now();
    const delta = (now - this.lastPerfMs) * this.speed;
    this.elapsedMs += delta;
    this.lastPerfMs = now;
  }

  private startClockTick(): void {
    if (this.tickId !== null) window.clearInterval(this.tickId);
    this.tickId = window.setInterval(() => {
      if (!this.playing) return;
      const now = performance.now();
      const approx = this.elapsedMs + (now - this.lastPerfMs) * this.speed;
      this.callbacks.onTick?.(Math.min(approx, this.getTotalMs()));
    }, 250);
  }

  private drainDueAndSchedule(): void {
    if (!this.playing || this.disposed) return;
    this.syncElapsed();

    while (this.cursor < this.events.length && this.events[this.cursor].t_ms <= this.elapsedMs + 2) {
      const ev = this.events[this.cursor++];
      this.callbacks.onEvent(ev);
    }

    if (this.cursor >= this.events.length) {
      this.playing = false;
      this.clearTimers();
      this.callbacks.onTick?.(this.getTotalMs());
      this.callbacks.onComplete?.();
      return;
    }

    this.scheduleNext();
  }

  private scheduleNext(): void {
    if (this.timerId !== null) {
      window.clearTimeout(this.timerId);
      this.timerId = null;
    }
    if (!this.playing || this.cursor >= this.events.length) return;
    const nextEvent = this.events[this.cursor];
    const remainingVirtualMs = Math.max(0, nextEvent.t_ms - this.elapsedMs);
    const delayRealMs = Math.max(0, Math.round(remainingVirtualMs / this.speed));
    this.timerId = window.setTimeout(() => {
      this.timerId = null;
      this.drainDueAndSchedule();
    }, delayRealMs);
  }

  private clearTimers(): void {
    if (this.timerId !== null) {
      window.clearTimeout(this.timerId);
      this.timerId = null;
    }
    if (this.tickId !== null) {
      window.clearInterval(this.tickId);
      this.tickId = null;
    }
  }
}

export interface WsConnectionOptions {
  url: string;
  /** Room token, sent as the first frame ({type: "auth"}) so it never appears in a URL. */
  authToken: string;
  onEvent: (event: ServerEvent) => void;
  onStateChange: (state: "connecting" | "open" | "closed" | "error") => void;
  /** Relayed call audio: channel 0 = agent, 1 = customer; pcm is 16 kHz mono int16. */
  onAudio?: (channel: 0 | 1, pcm: ArrayBuffer) => void;
}

export class LiveWsClient {
  private ws: WebSocket | null = null;
  private options: WsConnectionOptions;

  constructor(options: WsConnectionOptions) {
    this.options = options;
  }

  connect(): void {
    this.options.onStateChange("connecting");
    try {
      const ws = new WebSocket(this.options.url);
      this.ws = ws;
      ws.binaryType = "arraybuffer";
      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token: this.options.authToken }));
        this.options.onStateChange("open");
      };
      ws.onclose = () => this.options.onStateChange("closed");
      ws.onerror = () => this.options.onStateChange("error");
      ws.onmessage = (msg) => {
        if (typeof msg.data !== "string") {
          if (msg.data instanceof ArrayBuffer && msg.data.byteLength > 1) {
            const tag = new Uint8Array(msg.data, 0, 1)[0];
            if (tag === 0 || tag === 1) this.options.onAudio?.(tag, msg.data.slice(1));
          }
          return;
        }
        try {
          const raw = JSON.parse(msg.data);
          const ev = parseServerEvent(raw);
          if (ev) this.options.onEvent(ev);
        } catch {
          // Ignore invalid JSON frames
        }
      };
    } catch {
      this.options.onStateChange("error");
    }
  }

  send(cmd: ClientCommand): boolean {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
    this.ws.send(JSON.stringify(cmd));
    return true;
  }

  sendBinary(data: ArrayBuffer | Uint8Array): boolean {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
    this.ws.send(data);
    return true;
  }

  close(): void {
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }
}

/**
 * The gateway origin. Production builds use only the build-time NEXT_PUBLIC_GATEWAY_URL: honouring a
 * ?gateway= link there would let a crafted link send the presenter passcode, room tokens and the agent's
 * mic audio to someone else's server. The query override works in development only.
 */
export function resolveGateway(param?: string | null): string {
  const baked = process.env.NEXT_PUBLIC_GATEWAY_URL || "";
  if (process.env.NODE_ENV !== "production" && param) return param;
  return baked;
}

/** True when the gateway is fixed at build time (the UI should not offer to change it). */
export function gatewayIsLocked(): boolean {
  return process.env.NODE_ENV === "production" || Boolean(process.env.NEXT_PUBLIC_GATEWAY_URL);
}

export function buildGatewayHttpUrl(gateway?: string | null): string | null {
  const base = resolveGateway(gateway);
  const trimmed = base.trim().replace(/\/+$/, "");
  if (!trimmed) return null;
  if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
    return trimmed;
  }
  if (trimmed.startsWith("ws://")) {
    return trimmed.replace(/^ws:\/\//, "http://");
  }
  if (trimmed.startsWith("wss://")) {
    return trimmed.replace(/^wss:\/\//, "https://");
  }
  return `https://${trimmed}`;
}

export function buildGatewayWsUrl(params: {
  gateway?: string | null;
  room?: string | null;
  role: "agent" | "customer";
}): string | null {
  const base = resolveGateway(params.gateway);
  if (!base || !params.room) return null;
  const trimmed = base.replace(/\/+$/, "");
  const wsBase = trimmed.startsWith("ws://") || trimmed.startsWith("wss://")
    ? trimmed
    : trimmed.startsWith("http://")
      ? trimmed.replace(/^http:\/\//, "ws://")
      : trimmed.startsWith("https://")
        ? trimmed.replace(/^https:\/\//, "wss://")
        : `wss://${trimmed}`;

  const q = new URLSearchParams({ role: params.role });
  return `${wsBase}/call/${encodeURIComponent(params.room)}?${q.toString()}`;
}
