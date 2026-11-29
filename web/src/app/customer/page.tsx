"use client";

import React, { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Clock,
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  ShieldCheck,
  Volume2,
} from "lucide-react";
import { createPcmPlayer, PcmPlayer } from "@/lib/player";
import { CallStatus } from "@/lib/contracts";
import { LiveWsClient, buildGatewayWsUrl } from "@/lib/eventSource";
import { useRoomToken } from "@/lib/roomToken";
import { MicHandle, startMic } from "@/lib/mic";

function CustomerPhoneView() {
  const searchParams = useSearchParams();
  const room = searchParams.get("room");
  const token = useRoomToken(room);
  const gateway = searchParams.get("gateway");
  const isFake = searchParams.get("fake") === "1";

  const [callStatus, setCallStatus] = React.useState<CallStatus>("waiting");
  const [wsState, setWsState] = React.useState<
    "idle" | "connecting" | "open" | "closed" | "error"
  >("idle");
  const [micActive, setMicActive] = React.useState(false);
  const [micError, setMicError] = React.useState<string | null>(null);
  const [audioLevel, setAudioLevel] = React.useState(0);

  const wsClientRef = React.useRef<LiveWsClient | null>(null);
  const micHandleRef = React.useRef<MicHandle | null>(null);
  const demoTimerRef = React.useRef<number | null>(null);

  const playerRef = React.useRef<PcmPlayer | null>(null);
  const [listening, setListening] = React.useState(false);
  const callStatusRef = React.useRef<CallStatus>("waiting");
  callStatusRef.current = callStatus;

  const closePlayer = React.useCallback(() => {
    const p = playerRef.current;
    playerRef.current = null;
    setListening(false);
    p?.close().catch(() => {});
  }, []);

  const stopMic = React.useCallback(() => {
    if (demoTimerRef.current !== null) {
      window.clearInterval(demoTimerRef.current);
      demoTimerRef.current = null;
    }
    if (micHandleRef.current) {
      const handle = micHandleRef.current;
      micHandleRef.current = null;
      handle.stop().catch(() => {});
    }
    setMicActive(false);
    setAudioLevel(0);
  }, []);

  // Connect to gateway WebSocket as role=customer (receives call_status events only)
  React.useEffect(() => {
    if (isFake) {
      setCallStatus("waiting");
      const t1 = window.setTimeout(() => setCallStatus("connected"), 2500);
      return () => window.clearTimeout(t1);
    }

    const wsUrl = buildGatewayWsUrl({ gateway, room, role: "customer" });
    if (!wsUrl || !token) {
      setWsState("idle");
      return;
    }

    const client = new LiveWsClient({
      url: wsUrl,
      authToken: token,
      onEvent: (event) => {
        if (event.type === "call_status") {
          setCallStatus(event.status);
          if (event.status === "ended") {
            stopMic();
          }
        }
      },
      onStateChange: (next) => setWsState(next),
      // The customer hears the agent only; their own voice (tag 1, e.g. in a replay) is never played back.
      onAudio: (channel, pcm) => {
        if (channel === 0) playerRef.current?.push(channel, pcm);
      },
    });
    wsClientRef.current = client;
    client.connect();

    return () => {
      client.close();
      wsClientRef.current = null;
      stopMic();
    };
  }, [gateway, room, token, isFake, stopMic]);

  // Cleanup mic and player on unmount
  React.useEffect(() => {
    return () => {
      stopMic();
      closePlayer();
    };
  }, [stopMic, closePlayer]);

  React.useEffect(() => {
    if (callStatus === "ended") closePlayer();
  }, [callStatus, closePlayer]);

  // Playback is created from a tap (mic button or "Tap to listen") so iOS unlocks audio.
  const ensurePlayer = React.useCallback(async () => {
    if (isFake || playerRef.current || callStatusRef.current === "ended") return;
    try {
      const p = await createPcmPlayer();
      if (playerRef.current) {
        p.close().catch(() => {});
        return;
      }
      playerRef.current = p;
      setListening(true);
    } catch {
      setMicError("Could not start audio playback in this browser.");
    }
  }, [isFake]);

  const handleToggleMic = async () => {
    setMicError(null);
    void ensurePlayer();

    if (micActive) {
      stopMic();
      return;
    }

    if (callStatus === "ended") return;

    // In ?fake=1 demo mode, simulate live mic activation so testing works without a physical microphone.
    if (isFake) {
      setMicActive(true);
      setAudioLevel(36);
      demoTimerRef.current = window.setInterval(() => {
        setAudioLevel((prev) => {
          const next = 22 + Math.round(Math.random() * 52);
          return Math.round((prev + next) / 2);
        });
      }, 180);
      return;
    }

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setMicError("Microphone access is not available in this browser context.");
      return;
    }

    try {
      const handle = await startMic(null, {
        onFrame: (pcm) => {
          wsClientRef.current?.sendBinary(pcm);
        },
        onLevel: (rms) => {
          setAudioLevel(Math.min(100, Math.round(rms * 350)));
        },
      });
      micHandleRef.current = handle;
      setMicActive(true);
    } catch (err) {
      setMicError(
        err instanceof Error
          ? `Microphone unavailable: ${err.message}`
          : "Could not access microphone."
      );
      stopMic();
    }
  };

  const statusText =
    callStatus === "waiting"
      ? "Waiting for agent to connect"
      : callStatus === "connected"
        ? "Connected — Call in progress"
        : "Call ended";

  return (
    <main className="customer-shell">
      <section className="customer-card" aria-label="Customer Call Line">
        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6 }}>
          <div style={{ display: "inline-flex", alignItems: "center", gap: 6, color: "var(--accent-text)", fontWeight: 700, fontSize: 13 }}>
            <ShieldCheck size={16} aria-hidden="true" />
            <span>Suraksha Health · Customer Line</span>
          </div>
          <h1 style={{ margin: 0, fontSize: 20, fontWeight: 800 }}>Voice Call</h1>
        </div>

        <div
          className={`status-pill status-pill--${callStatus}`}
          role="status"
          aria-live="polite"
          style={{ fontSize: 13, padding: "5px 14px" }}
          data-testid="customer-call-status"
        >
          {callStatus === "waiting" && <Clock size={15} aria-hidden="true" />}
          {callStatus === "connected" && <PhoneCall size={15} aria-hidden="true" />}
          {callStatus === "ended" && <PhoneOff size={15} aria-hidden="true" />}
          <span>{statusText}</span>
        </div>

        {!room && !isFake ? (
          <div className="customer-link-error" role="alert" data-testid="customer-no-room">
            <strong>This call link is incomplete</strong>
            <span>Ask the agent to send the link again.</span>
          </div>
        ) : (
          <>
        <button
          type="button"
          className={`customer-mic-btn ${
            micActive ? "customer-mic-btn--live" : "customer-mic-btn--muted"
          }`}
          onClick={handleToggleMic}
          disabled={callStatus === "ended"}
          aria-pressed={micActive}
          aria-label={micActive ? "Microphone live, tap to mute" : "Microphone muted, tap to unmute"}
          data-testid="customer-mic-btn"
        >
          {micActive ? (
            <Mic size={40} aria-hidden="true" />
          ) : (
            <MicOff size={40} aria-hidden="true" />
          )}
          <span>{micActive ? "Mic Live" : "Tap to Speak"}</span>
        </button>
          </>
        )}

        {room && !isFake && callStatus !== "ended" && (
          <button
            type="button"
            className="dialer-btn"
            onClick={() => void ensurePlayer()}
            disabled={listening}
            data-testid="customer-listen-btn"
          >
            <Volume2 size={14} aria-hidden="true" />
            <span>{listening ? "Listening to the agent" : "Tap to listen"}</span>
          </button>
        )}
        <div style={{ fontSize: 12, color: "var(--text-muted)" }} data-testid="customer-earphones-hint">
          Use earphones so the agent's voice isn't picked up by your microphone.
        </div>

        <div style={{ width: "100%", display: "flex", flexDirection: "column", gap: 6 }}>
          <div
            className="level-meter"
            role="meter"
            aria-label="Microphone input level"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={audioLevel}
          >
            <div className="level-meter-fill" style={{ width: `${audioLevel}%` }} />
          </div>
          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
            {micActive
              ? "Microphone is active — tap button to mute"
              : callStatus === "ended"
                ? "This call has ended"
                : "Microphone is muted"}
          </span>
        </div>

        {micError && (
          <div
            role="alert"
            style={{
              width: "100%",
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid var(--danger-border)",
              background: "var(--danger-bg)",
              color: "var(--danger-text)",
              fontSize: 12,
              display: "flex",
              alignItems: "center",
              gap: 6,
              textAlign: "left",
            }}
            data-testid="customer-mic-error"
          >
            <AlertCircle size={15} aria-hidden="true" style={{ flexShrink: 0 }} />
            <span>{micError}</span>
          </div>
        )}

        <div style={{ fontSize: "var(--fs-xs)", color: "var(--text-muted)" }}>
          {room ? `Room: ${room} · Connection: ${wsState}` : isFake ? "Demo mode (?fake=1)" : "No room specified"}
        </div>
      </section>
    </main>
  );
}

export default function CustomerPage() {
  return (
    <Suspense
      fallback={
        <div className="customer-shell">
          <span>Loading customer line…</span>
        </div>
      }
    >
      <CustomerPhoneView />
    </Suspense>
  );
}
