"use client";

import React from "react";
import {
  ArrowLeft,
  ArrowLeftRight,
  ChevronLeft,
  ChevronRight,
  FastForward,
  Mic,
  MicOff,
  Pause,
  Phone,
  PhoneOff,
  Play,
  Radio,
  Rewind,
  RotateCcw,
  SkipForward,
  Volume2,
  VolumeX,
} from "lucide-react";
import { CallStatus, Lead } from "@/lib/contracts";
import { ShareCustomerLink } from "./ShareCustomerLink";

interface MockDialerBarProps {
  callStatus: CallStatus;
  lead: Lead | null;
  elapsedMs: number;
  totalFakeMs: number;
  isFakeMode: boolean;
  fakePlaying: boolean;
  fakeSpeed: number;
  wsState: "idle" | "connecting" | "open" | "closed" | "error";
  /** Shown: the 300px softphone column. Hidden: a 56px rail with the caller, timer, mute and call button. */
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** "Replay Full": play the recorded demo call (with pause, back, forward). Shown on the live screen. */
  onReplayFull?: () => void;
  /** "Start Live Simulation Call": a live call with a real person as the customer; opens the customer link to share. */
  onStartLiveSim?: () => void;
  /** True once the live simulation call has been started: the button then reopens the customer link. */
  liveSimActive?: boolean;
  /** The link for the person playing the customer (token in the fragment), shown inside the dialer. */
  customerLink?: string | null;
  shareOpen?: boolean;
  onShareOpenChange?: (open: boolean) => void;
  onStartCall: () => void;
  onEndCall: () => void;
  /** Recorded replay only: jump to a position, and leave the replay for the live screen. */
  onFakeSeek?: (ms: number) => void;
  onFakeSkip?: (deltaMs: number) => void;
  onExitReplay?: () => void;
  /** Real agent-mic mute (live mode). Without it the button is a local mock. */
  micMuted?: boolean;
  onToggleMute?: () => void;
  /** Agent mic state in live mode: live, off, needs-click (browser waits for a click) or error. */
  micStatus?: "live" | "off" | "needs-click" | "error";
  /** Speaker (relayed call audio) in live mode. Omitted in fake mode: no button is shown. */
  speakerOn?: boolean;
  onToggleSpeaker?: () => void;
  /** True while the browser holds playback until a click. */
  audioBlocked?: boolean;
  onFakeTogglePlay: () => void;
  onFakeSpeedChange: (speed: number) => void;
  onFakeRestart: () => void;
  onFakeSkipToEnd: () => void;
}

function formatMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function initials(name: string | undefined): string {
  if (!name) return "–";
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");
}

const STATUS_TEXT: Record<CallStatus, string> = { waiting: "Ready", connected: "On call", ended: "Call ended" };

/**
 * NautAI Dialer: a softphone column on the left edge (design A). It stands in for the
 * agent's real telephony, so it stays neutral host chrome and never takes RTA's blue.
 * Hidden, it folds to a 56px rail that still carries the timer, mute and the call button.
 */
export function MockDialerBar(props: MockDialerBarProps) {
  const {
    callStatus,
    lead,
    elapsedMs,
    totalFakeMs,
    isFakeMode,
    fakePlaying,
    fakeSpeed,
    wsState,
    open,
    onOpenChange,
    onStartCall,
    onEndCall,
    micMuted,
    onToggleMute,
    micStatus,
    speakerOn = true,
    onToggleSpeaker,
    audioBlocked = false,
  } = props;
  const [localMuted, setLocalMuted] = React.useState(false);
  const muted = onToggleMute ? Boolean(micMuted) : localMuted;
  const toggleMute = () => (onToggleMute ? onToggleMute() : setLocalMuted((m) => !m));
  const speedOptions = React.useMemo(
    () => Array.from(new Set([1, 2, 5, 8, 10, 20, fakeSpeed])).sort((a, b) => a - b),
    [fakeSpeed]
  );
  const timer = `${formatMs(elapsedMs)}`;
  const statusText = STATUS_TEXT[callStatus];
  const muteLabel = muted ? "Unmute microphone" : "Mute microphone";

  // On a live session, starting the call is the live simulation call: it starts and shows the customer link.
  const live = Boolean(props.onStartLiveSim);
  const startLabel = live ? "Call customer" : "Start call";
  const start = () => {
    if (props.onStartLiveSim) {
      props.onStartLiveSim();
      onOpenChange(true);
    } else onStartCall();
  };
  const callButton = (compact: boolean) =>
    callStatus === "waiting" ? (
      <button
        type="button"
        className={`nd-call nd-call--start${compact ? " nd-call--round" : ""}`}
        onClick={start}
        disabled={!lead}
        aria-label={compact ? startLabel : undefined}
        title={compact ? startLabel : live ? "Starts the call and gives you the link for the person playing the customer" : undefined}
        data-testid={compact ? "rail-call-start" : "btn-call-start"}
      >
        <Phone size={compact ? 15 : 16} aria-hidden="true" />
        {!compact && <span>{startLabel}</span>}
      </button>
    ) : (
      <button
        type="button"
        className={`nd-call nd-call--end${compact ? " nd-call--round" : ""}`}
        onClick={onEndCall}
        disabled={callStatus === "ended"}
        aria-label={compact ? "End call" : undefined}
        title={compact ? "End call" : undefined}
        data-testid={compact ? "rail-call-end" : "btn-call-end"}
      >
        <PhoneOff size={compact ? 15 : 16} aria-hidden="true" />
        {!compact && <span>{callStatus === "ended" ? "Call ended" : "End call"}</span>}
      </button>
    );

  /* ---------------------------------------------------------------- Hidden: 56px rail */
  if (!open) {
    return (
      <aside className="nd nd--rail" aria-label="NautAI Dialer, hidden" data-testid="dialer-rail">
        <button type="button" className="nd-icon-btn" onClick={() => onOpenChange(true)} aria-label="Show dialer" title="Show dialer" data-testid="dialer-show">
          <ChevronRight size={15} aria-hidden="true" />
        </button>
        <span className="nd-avatar nd-avatar--sm" aria-hidden="true">{initials(lead?.name)}</span>
        <span className={`nd-dot nd-dot--${callStatus}`} role="img" aria-label={statusText} />
        <span className="nd-rail-timer" aria-label="Call timer">{timer}</span>
        <span className="nd-grow" />
        <button
          type="button"
          className="nd-round"
          onClick={toggleMute}
          aria-pressed={muted}
          aria-label={muteLabel}
          title={muteLabel}
          data-testid="rail-mute"
        >
          {muted ? <MicOff size={15} aria-hidden="true" /> : <Mic size={15} aria-hidden="true" />}
        </button>
        {callButton(true)}
      </aside>
    );
  }

  /* ---------------------------------------------------------------- Shown: softphone column */
  return (
    <aside className="nd" aria-label="NautAI Dialer" data-testid="dialer">
      <div className="nd-head">
        <span className="mock-tag" title="Simulated telephony dialer">NautAI Dialer</span>
        <span className="nd-desk">Outbound Desk</span>
        <button type="button" className="nd-icon-btn" onClick={() => onOpenChange(false)} aria-label="Hide dialer" title="Hide dialer" data-testid="dialer-hide">
          <ChevronLeft size={15} aria-hidden="true" />
        </button>
      </div>

      <div className="nd-body">
        <div className="nd-row">
          <span className={`nd-status nd-status--${callStatus}`} role="status" aria-live="polite" data-testid="dialer-call-status">
            <span className={`nd-dot nd-dot--${callStatus}`} aria-hidden="true" />
            {statusText}
          </span>
          {callStatus === "connected" && (
            <span className="nd-rec" title="This call is being recorded">
              <span className="nd-rec-dot" aria-hidden="true" />
              REC
            </span>
          )}
        </div>

        <div className="nd-caller">
          <span className="nd-avatar" aria-hidden="true">{initials(lead?.name)}</span>
          <span className="nd-caller-text">
            <strong>{lead ? lead.name : "No active lead"}</strong>
            {lead && <span>{lead.lead_id} · {lead.city}</span>}
          </span>
        </div>

        <div className="nd-timer" aria-label="Call timer" data-testid="call-timer">
          {timer}
          {isFakeMode && totalFakeMs > 0 && <span className="nd-timer-total"> / {formatMs(totalFakeMs)}</span>}
        </div>

        <div className="nd-ctls">
          <button type="button" className="nd-ctl" onClick={toggleMute} aria-pressed={muted}
            title={onToggleMute ? "Mute your microphone" : "Mock mute"} data-testid="btn-mute">
            <span className="nd-round">{muted ? <MicOff size={16} aria-hidden="true" /> : <Mic size={16} aria-hidden="true" />}</span>
            {muted ? "Muted" : "Mute"}
          </button>
          {onToggleSpeaker ? (
            <button type="button" className="nd-ctl" onClick={onToggleSpeaker} aria-pressed={!speakerOn}
              title="Turn the call audio on or off for you only" data-testid="btn-speaker">
              <span className="nd-round">{speakerOn ? <Volume2 size={16} aria-hidden="true" /> : <VolumeX size={16} aria-hidden="true" />}</span>
              {speakerOn ? "Speaker" : "Speaker off"}
            </button>
          ) : (
            <button type="button" className="nd-ctl" disabled title="Call audio plays from the replay">
              <span className="nd-round"><Volume2 size={16} aria-hidden="true" /></span>
              Speaker
            </button>
          )}
          <button type="button" className="nd-ctl" disabled title="Not part of this demo">
            <span className="nd-round"><Pause size={16} aria-hidden="true" /></span>
            Hold
          </button>
          <button type="button" className="nd-ctl" disabled title="Not part of this demo">
            <span className="nd-round"><ArrowLeftRight size={16} aria-hidden="true" /></span>
            Transfer
          </button>
        </div>

        {callButton(false)}

        {callStatus === "waiting" && !lead && (
          <span className="nd-note nd-note--muted" role="status" data-testid="dialer-no-lead">
            {wsState === "open" ? "Waiting for the lead from the CRM…" : "Connect to Wiser to load the lead before calling."}
          </span>
        )}

        {live && callStatus === "waiting" && props.onReplayFull && (
          <button type="button" className="nd-link-btn" onClick={props.onReplayFull} title="Play the recorded mock call, with pause, back and forward" data-testid="btn-replay-full">
            <Play size={13} aria-hidden="true" />
            Or play the recorded mock call
          </button>
        )}

        {live && props.liveSimActive && (
          props.shareOpen ? (
            <ShareCustomerLink
              open
              onClose={() => props.onShareOpenChange?.(false)}
              link={props.customerLink ?? null}
              callStatus={callStatus}
            />
          ) : (
            <button type="button" className="dialer-btn nd-share-toggle" onClick={() => props.onShareOpenChange?.(true)} data-testid="btn-live-sim">
              <Radio size={13} aria-hidden="true" />
              <span>Customer link</span>
            </button>
          )
        )}

        {micStatus && micStatus !== "off" && (
          <span className={`nd-note nd-note--${micStatus === "live" && !muted ? "ok" : micStatus === "error" ? "bad" : "warn"}`} role="status" data-testid="agent-mic-status">
            {micStatus === "error"
              ? "Mic unavailable"
              : micStatus === "needs-click"
                ? "Click anywhere to enable mic"
                : muted
                  ? "Mic muted"
                  : "Mic live"}
          </span>
        )}
        {onToggleSpeaker && speakerOn && audioBlocked && (
          <span className="nd-note nd-note--warn" role="status" data-testid="agent-audio-blocked">
            Click anywhere to hear the call
          </span>
        )}
      </div>

      {isFakeMode ? (
        <section className="nd-replay" aria-label="Demo replay">
          <span className="mock-tag" title="Replaying the recorded demo call at its original timing">Demo replay</span>
          <div className="nd-replay-row">
            {props.onFakeSkip && (
              <button type="button" className="dialer-btn" onClick={() => props.onFakeSkip?.(-10_000)} aria-label="Back 10 seconds" title="Back 10 seconds" data-testid="replay-back">
                <Rewind size={13} aria-hidden="true" />
                <span>10s</span>
              </button>
            )}
            <button type="button" className="dialer-btn" onClick={props.onFakeTogglePlay} aria-label={fakePlaying ? "Pause replay" : "Play replay"} data-testid="fake-play-pause">
              {fakePlaying ? <Pause size={13} aria-hidden="true" /> : <Play size={13} aria-hidden="true" />}
              <span>{fakePlaying ? "Pause" : "Play"}</span>
            </button>
            {props.onFakeSkip && (
              <button type="button" className="dialer-btn" onClick={() => props.onFakeSkip?.(10_000)} aria-label="Forward 10 seconds" title="Forward 10 seconds" data-testid="replay-forward">
                <FastForward size={13} aria-hidden="true" />
                <span>10s</span>
              </button>
            )}
          </div>
          {props.onFakeSeek && totalFakeMs > 0 && (
            <input
              type="range"
              className="replay-scrubber nd-scrubber"
              min={0}
              max={totalFakeMs}
              step={250}
              value={Math.min(elapsedMs, totalFakeMs)}
              onChange={(e) => props.onFakeSeek?.(Number(e.target.value))}
              aria-label="Replay position"
              aria-valuetext={`${formatMs(elapsedMs)} of ${formatMs(totalFakeMs)}`}
              data-testid="replay-scrubber"
            />
          )}
          <div className="nd-replay-row">
            <label className="nd-speed">
              <span>Speed</span>
              <select className="speed-select" value={fakeSpeed} onChange={(e) => props.onFakeSpeedChange(Number(e.target.value))}
                aria-label="Fake stream playback speed" data-testid="fake-speed">
                {speedOptions.map((sp) => (
                  <option key={sp} value={sp}>{sp}x</option>
                ))}
              </select>
            </label>
            <button type="button" className="dialer-btn" onClick={props.onFakeRestart} aria-label="Restart fake call" title="Restart" data-testid="fake-restart">
              <RotateCcw size={13} aria-hidden="true" />
            </button>
            <button type="button" className="dialer-btn" onClick={props.onFakeSkipToEnd} aria-label="Skip to call end" title="Skip to the end" data-testid="fake-skip-end">
              <SkipForward size={13} aria-hidden="true" />
            </button>
          </div>
          {props.onExitReplay && (
            <button type="button" className="dialer-btn" onClick={props.onExitReplay} data-testid="replay-exit">
              <ArrowLeft size={13} aria-hidden="true" />
              <span>Exit replay</span>
            </button>
          )}
        </section>
) : (
        <div className="nd-conn" data-testid="ws-state">
          <span className={`nd-dot nd-dot--ws-${wsState}`} aria-hidden="true" />
          {wsState === "open" ? "Connected to Wiser" : wsState === "connecting" ? "Connecting to Wiser…" : wsState === "error" ? "Connection error" : wsState === "closed" ? "Disconnected" : "Not connected"}
        </div>
      )}
    </aside>
  );
}
