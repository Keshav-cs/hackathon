"use client";

import * as React from "react";
import { MicHandle, startMic } from "./mic";

export interface AgentMicState {
  active: boolean;
  /** The browser is holding audio until the agent clicks or presses a key on the page. */
  needsClick: boolean;
  error: string | null;
}

/**
 * Streams the agent's microphone to the gateway while `enabled` (a live call is connected).
 * Frames are dropped, not sent, while `muted` or while `skip()` is true (a full replay already supplies
 * the agent channel from the WAV).
 */
export function useAgentMic(opts: {
  enabled: boolean;
  muted: boolean;
  skip: () => boolean;
  send: (pcm: ArrayBuffer) => void;
}): AgentMicState {
  const { enabled } = opts;
  const latest = React.useRef(opts);
  latest.current = opts;
  const [state, setState] = React.useState<AgentMicState>({ active: false, needsClick: false, error: null });

  React.useEffect(() => {
    if (!enabled) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      setState({ active: false, needsClick: false, error: "Microphone is not available in this browser context." });
      return;
    }
    let handle: MicHandle | null = null;
    let cancelled = false;
    let poll: number | undefined;
    startMic(null, {
      onFrame: (pcm) => {
        const o = latest.current;
        if (!o.muted && !o.skip()) o.send(pcm);
      },
    })
      .then((h) => {
        if (cancelled) {
          h.stop().catch(() => {});
          return;
        }
        handle = h;
        setState({ active: true, needsClick: h.suspended, error: null });
        if (h.suspended) {
          poll = window.setInterval(() => {
            if (!h.suspended) {
              window.clearInterval(poll);
              setState((s) => ({ ...s, needsClick: false }));
            }
          }, 300);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setState({
            active: false,
            needsClick: false,
            error: err instanceof Error ? `Microphone unavailable: ${err.message}` : "Could not access microphone.",
          });
        }
      });
    return () => {
      cancelled = true;
      if (poll !== undefined) window.clearInterval(poll);
      handle?.stop().catch(() => {});
      setState({ active: false, needsClick: false, error: null });
    };
  }, [enabled]);

  return state;
}
