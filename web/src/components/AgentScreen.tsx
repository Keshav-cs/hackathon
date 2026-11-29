"use client";

import React from "react";
import { useSearchParams } from "next/navigation";
import {
  callReducer,
  createInitialCallState,
  selectVisiblePrompts,
} from "@/lib/callReducer";
import {
  ClientCommand,
  FeedbackRating,
  PromptActionType,
} from "@/lib/contracts";
import {
  FakeEventPlayer,
  LiveWsClient,
  buildGatewayHttpUrl,
  buildGatewayWsUrl,
  gatewayIsLocked,
  recordSentCommand,
} from "@/lib/eventSource";
import { loadCustomerToken, useRoomToken } from "@/lib/roomToken";
import { useAgentMic } from "@/lib/useAgentMic";
import { createPcmPlayer, PcmPlayer } from "@/lib/player";
import { MockDialerBar } from "./MockDialerBar";
import { MockCrmForm } from "./MockCrmForm";
import { Floater, TextSize, ThemeMode } from "./floater/Floater";
import { SplitHandle } from "./SplitHandle";

// Docked layout: the dialer + CRM take this share of the width, Wiser the rest (about 440 px on a 1366 px screen).
const WISER_SPLIT_DEFAULT = 68;
const WISER_SPLIT_MIN = 40;
const WISER_SPLIT_MAX = 76;

export function AgentScreen() {
  const searchParams = useSearchParams();
  const urlFake = searchParams.get("fake") === "1";
  // The mock call is the recorded call with a few pauses, so each prompt is on screen before the agent's line.
  // ?scenario=original plays the first recording, without the pauses.
  const scenarioSuffix = searchParams.get("scenario") === "original" ? "" : ".supported";
  // "Replay Full" plays the recorded demo call in place of the live screen; "Exit replay" returns to it.
  const [replayMode, setReplayMode] = React.useState(false);
  const isFakeMode = urlFake || replayMode;
  const initialSpeedParam = Number(searchParams.get("speed") || "1");
  const initialSpeed =
    Number.isFinite(initialSpeedParam) && initialSpeedParam > 0 ? initialSpeedParam : 1;

  const room = searchParams.get("room");
  const token = useRoomToken(room);
  const gateway = searchParams.get("gateway");

  const [state, dispatch] = React.useReducer(callReducer, undefined, createInitialCallState);
  const [elapsedMs, setElapsedMs] = React.useState(0);
  const [totalFakeMs, setTotalFakeMs] = React.useState(0);
  const [fakePlaying, setFakePlaying] = React.useState(false);
  const [fakeSpeed, setFakeSpeed] = React.useState(initialSpeed);
  const [wsState, setWsState] = React.useState<
    "idle" | "connecting" | "open" | "closed" | "error"
  >("idle");
  const [streamError, setStreamError] = React.useState<string | null>(null);
  const [shareOpen, setShareOpen] = React.useState(false);
  const [liveSimActive, setLiveSimActive] = React.useState(false);
  const [customerToken, setCustomerToken] = React.useState<string | null>(null);

  const gatewayHttpUrl = React.useMemo(() => buildGatewayHttpUrl(gateway), [gateway]);
  const canLive = !isFakeMode && Boolean(gatewayHttpUrl && room && token);
  React.useEffect(() => setCustomerToken(loadCustomerToken(room)), [room]);
  // The customer opens this on another device; the token travels in the fragment, like the demo launcher's links.
  const customerLink = React.useMemo(() => {
    if (!room || !customerToken || !gatewayHttpUrl || typeof window === "undefined") return null;
    const gatewayQuery = gatewayIsLocked() ? "" : `&gateway=${encodeURIComponent(gatewayHttpUrl)}`;
    return `${window.location.origin}/customer?room=${encodeURIComponent(room)}${gatewayQuery}#token=${encodeURIComponent(customerToken)}`;
  }, [room, customerToken, gatewayHttpUrl]);

  // Two separate themes: the CRM (host page, dialer included) and RTA (set in RTA Settings).
  const [theme, setTheme] = React.useState<ThemeMode>("light");
  const [crmTheme, setCrmTheme] = React.useState<ThemeMode>("light");
  React.useEffect(() => {
    try {
      const t = window.localStorage.getItem("rta-crm-theme");
      if (t === "dark" || t === "light") setCrmTheme(t);
    } catch {
      /* default: light */
    }
  }, []);
  const handleCrmTheme = React.useCallback((next: ThemeMode) => {
    setCrmTheme(next);
    try {
      window.localStorage.setItem("rta-crm-theme", next);
    } catch {
      /* ignore */
    }
  }, []);
  // Agent corrections to auto-filled fields. A corrected field wins over the AI value; "" means cleared.
  const [corrections, setCorrections] = React.useState<Record<string, string>>({});
  React.useEffect(() => setCorrections({}), [state.lead?.lead_id]);
  // A restarted call (fields emptied) starts with no corrections.
  const fieldsEmpty = Object.keys(state.fields).length === 0;
  React.useEffect(() => {
    if (fieldsEmpty) setCorrections({});
  }, [fieldsEmpty]);
  const handleCorrect = React.useCallback((id: string, value: string | null) => {
    setCorrections((prev) => {
      const next = { ...prev };
      if (value === null) delete next[id];
      else next[id] = value;
      return next;
    });
  }, []);
  const correctedState = React.useMemo(() => {
    if (Object.keys(corrections).length === 0) return state;
    return {
      ...state,
      fields: { ...state.fields, ...corrections },
      wrapup: state.wrapup ? { ...state.wrapup, fields: { ...state.wrapup.fields, ...corrections } } : state.wrapup,
    };
  }, [state, corrections]);
  // The dialer column is shown by default; hiding it folds it to a 56px rail so the CRM gets the width.
  const [dialerOpen, setDialerOpen] = React.useState(true);
  React.useEffect(() => {
    try {
      if (window.localStorage.getItem("rta-dialer-open") === "0") setDialerOpen(false);
    } catch {
      /* default: shown */
    }
  }, []);
  const handleDialerOpen = React.useCallback((next: boolean) => {
    setDialerOpen(next);
    try {
      window.localStorage.setItem("rta-dialer-open", next ? "1" : "0");
    } catch {
      /* ignore */
    }
  }, []);
  React.useEffect(() => {
    try {
      const t = window.localStorage.getItem("rta-theme");
      if (t === "dark" || t === "light") setTheme(t);
    } catch {
      /* storage unavailable: the defaults apply */
    }
  }, []);
  React.useEffect(() => {
    try {
      window.localStorage.setItem("rta-theme", theme);
    } catch {
      /* ignore */
    }
  }, [theme]);
  const [textSize, setTextSize] = React.useState<TextSize>("M");
  // Docked: the prompter sits beside the CRM as a fixed column (side by side). Remembered per browser.
  const [docked, setDocked] = React.useState(true);
  React.useEffect(() => {
    try {
      // v2: docked is the default; an older saved "floating" choice from before that no longer applies.
      setDocked(window.localStorage.getItem("rta-docked-v2") !== "0");
    } catch {
      /* default: docked */
    }
  }, []);
  // Docked: how much of the width the dialer + CRM keep (the rest is Wiser). Dragged with the handle, remembered per browser.
  const [leftPct, setLeftPct] = React.useState(WISER_SPLIT_DEFAULT);
  const bodyRef = React.useRef<HTMLDivElement | null>(null);
  React.useEffect(() => {
    try {
      const v = Number(window.localStorage.getItem("rta-wiser-split"));
      if (Number.isFinite(v) && v >= WISER_SPLIT_MIN && v <= WISER_SPLIT_MAX) setLeftPct(v);
    } catch {
      /* default */
    }
  }, []);
  React.useEffect(() => {
    try {
      window.localStorage.setItem("rta-wiser-split", String(Math.round(leftPct)));
    } catch {
      /* ignore */
    }
  }, [leftPct]);
  const handleDockChange = React.useCallback((next: boolean) => {
    setDocked(next);
    try {
      window.localStorage.setItem("rta-docked-v2", next ? "1" : "0");
    } catch {
      /* ignore */
    }
  }, []);

  const fakePlayerRef = React.useRef<FakeEventPlayer | null>(null);
  const wsClientRef = React.useRef<LiveWsClient | null>(null);
  const playerRef = React.useRef<PcmPlayer | null>(null);
  const [speakerOn, setSpeakerOn] = React.useState(true);
  const speakerOnRef = React.useRef(true);
  const [audioBlocked, setAudioBlocked] = React.useState(false);
  const elapsedMsRef = React.useRef(0);
  elapsedMsRef.current = elapsedMs;

  // Sync theme and text size tokens onto <html>
  React.useEffect(() => {
    document.documentElement.setAttribute("data-theme", crmTheme);
  }, [crmTheme]);

  React.useEffect(() => {
    document.documentElement.setAttribute("data-text-size", textSize);
  }, [textSize]);

  // Unified command sender (live WS + inspectable command log)
  const sendCommand = React.useCallback((cmd: ClientCommand) => {
    recordSentCommand(cmd, Math.round(elapsedMsRef.current));
    if (wsClientRef.current) {
      wsClientRef.current.send(cmd);
    }
  }, []);

  // Recorded replay audio: the demo call MP3 follows the replay's clock (play, pause, seek, speed).
  const replayAudioRef = React.useRef<HTMLAudioElement | null>(null);
  const syncReplayAudio = React.useCallback(() => {
    const audio = replayAudioRef.current;
    const player = fakePlayerRef.current;
    if (!audio || !player) return;
    const target = player.getElapsedMs() / 1000;
    if (Math.abs(audio.currentTime - target) > 0.25) {
      try {
        audio.currentTime = target;
      } catch {
        /* metadata not loaded yet: the loadedmetadata handler syncs again */
      }
    }
    audio.playbackRate = Math.min(4, Math.max(0.5, player.getSpeed()));
    if (player.isPlaying() && target < (audio.duration || Infinity)) {
      audio.play().catch(() => {});
    } else {
      audio.pause();
    }
  }, []);

  React.useEffect(() => {
    syncReplayAudio();
  }, [fakePlaying, syncReplayAudio]);

  // Initialize FakeEventPlayer (?fake=1) or LiveWsClient
  React.useEffect(() => {
    setStreamError(null);
    dispatch({ type: "reset" });
    setElapsedMs(0);

    if (isFakeMode) {
      const player = new FakeEventPlayer(
        {
          onEvent: (event) => {
            dispatch({ type: "server_event", event });
          },
          onReset: () => dispatch({ type: "reset" }),
          onTick: (ms) => {
            setElapsedMs(ms);
          },
          onComplete: () => {
            setFakePlaying(false);
          },
          onError: (err) => {
            setStreamError(err);
            setFakePlaying(false);
          },
        },
        initialSpeed
      );
      fakePlayerRef.current = player;
      const audio = new Audio(`/demo_call${scenarioSuffix}.mp3`);
      audio.preload = "auto";
      audio.addEventListener("loadedmetadata", () => syncReplayAudio());
      replayAudioRef.current = audio;
      setFakeSpeed(initialSpeed);
      setFakePlaying(true);

      player.loadAndStart(`/events${scenarioSuffix}.jsonl`).then(() => {
        setTotalFakeMs(player.getTotalMs());
        syncReplayAudio();
      });

      return () => {
        player.dispose();
        fakePlayerRef.current = null;
        audio.pause();
        replayAudioRef.current = null;
      };
    }

    const wsUrl = buildGatewayWsUrl({ gateway, room, role: "agent" });
    if (!wsUrl || !token) {
      setWsState("idle");
      return;
    }

    // Relayed call audio (customer voice, and both sides during a replay) plays through one PCM player.
    let cancelled = false;
    createPcmPlayer()
      .then((p) => {
        if (cancelled) {
          p.close().catch(() => {});
          return;
        }
        p.setMuted(!speakerOnRef.current);
        playerRef.current = p;
      })
      .catch(() => {});
    const blockedId = window.setInterval(() => setAudioBlocked(Boolean(playerRef.current?.suspended)), 500);

    const client = new LiveWsClient({
      url: wsUrl,
      authToken: token,
      onEvent: (event) => dispatch({ type: "server_event", event }),
      onStateChange: (next) => setWsState(next),
      onAudio: (channel, pcm) => playerRef.current?.push(channel, pcm),
    });
    wsClientRef.current = client;
    client.connect();

    return () => {
      cancelled = true;
      window.clearInterval(blockedId);
      playerRef.current?.close().catch(() => {});
      playerRef.current = null;
      client.close();
      wsClientRef.current = null;
    };
  }, [isFakeMode, initialSpeed, gateway, room, token, syncReplayAudio]);

  // Live call clock when not in fake playback mode
  React.useEffect(() => {
    if (isFakeMode || state.callStatus !== "connected") return;
    const started = performance.now() - elapsedMsRef.current;
    const id = window.setInterval(() => {
      setElapsedMs(performance.now() - started);
    }, 500);
    return () => window.clearInterval(id);
  }, [isFakeMode, state.callStatus]);

  // Agent microphone: streams while a live call is connected. Muted frames are dropped; during a full
  // replay the WAV supplies the agent channel, so the mic is not sent either.
  const [micMuted, setMicMuted] = React.useState(false);
  // While the agent asks the knowledge base by voice, the call mic is muted: the customer must not hear the question.
  const [voiceAsking, setVoiceAsking] = React.useState(false);
  const fullReplayRef = React.useRef(false);
  const agentMic = useAgentMic({
    enabled: !isFakeMode && wsState === "open" && state.callStatus === "connected",
    muted: micMuted || voiceAsking,
    skip: () => fullReplayRef.current,
    send: (pcm) => {
      wsClientRef.current?.sendBinary(pcm);
    },
  });

  const visiblePrompts = React.useMemo(() => selectVisiblePrompts(state), [state]);
  // H/N act on the top non-alert prompt. An alert can't be used or skipped: it stays pinned
  // in the breach block (PRODUCT.md, Operating Context).
  const topPrompt = visiblePrompts.find((p) => p.kind !== "alert") ?? null;

  const handlePromptAction = React.useCallback(
    (promptId: string, action: PromptActionType) => {
      // Cards offer Used ("use") and Skip ("dismiss"). Using a prompt also records a thumbs-up,
      // so the post-call feedback step starts pre-filled; skipping leaves the rating to that step.
      sendCommand({ type: "prompt_action", prompt_id: promptId, action });
      dispatch({ type: "local_prompt_action", prompt_id: promptId, action });
      if (action === "use") {
        const rating: FeedbackRating = "up";
        sendCommand({ type: "feedback", prompt_id: promptId, rating });
        dispatch({ type: "local_feedback_rated", prompt_id: promptId, rating });
      }
    },
    [sendCommand]
  );

  // Global keyboard shortcuts on the top prompt: H = helpful, N = not helpful
  React.useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (!topPrompt || state.callStatus === "ended") return;

      const key = e.key.toLowerCase();
      if (key === "h") {
        e.preventDefault();
        handlePromptAction(topPrompt.prompt_id, "use");
      } else if (key === "n") {
        e.preventDefault();
        handlePromptAction(topPrompt.prompt_id, "dismiss");
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [topPrompt, state.callStatus, handlePromptAction]);

  const handleStartCall = () => {
    if (!state.lead) return;
    sendCommand({ type: "call_start", lead_id: state.lead.lead_id });
  };

  const handleEndCall = () => {
    sendCommand({ type: "call_end" });
    if (isFakeMode && fakePlayerRef.current) {
      fakePlayerRef.current.skipToEnd();
      syncReplayAudio();
    }
  };

  const handleAsk = (question: string) => {
    sendCommand({ type: "ask", question });
    dispatch({ type: "local_ask_sent", question });
    if (isFakeMode) {
      // The recorded call has no gateway to answer, so say so instead of "Looking it up…" forever.
      const t_ms = Math.round(elapsedMsRef.current);
      window.setTimeout(() => {
        dispatch({
          type: "server_event",
          event: {
            t_ms,
            type: "ask_answer",
            question,
            answer: "Heard you. In the recorded demo there is no live knowledge base: start a live call (needs a Gemini key) to get the answer with its source.",
            source: null,
          },
        });
      }, 600);
    }
  };

  const handleSaveWrapup = (payload: {
    fields: Record<string, unknown>;
    disposition: string;
    consent: { recording: boolean; data: boolean };
  }) => {
    if (!payload.consent.recording || !payload.consent.data) return;
    sendCommand({
      type: "wrapup_save",
      fields: payload.fields,
      disposition: payload.disposition,
      consent: payload.consent,
    });
    if (wsClientRef.current) {
      dispatch({ type: "local_wrapup_save_pending", fields: payload.fields });
    } else {
      dispatch({ type: "local_wrapup_saved", fields: payload.fields });
      if (isFakeMode) {
        // Mock call: no gateway, so show the QA card the way a real call does, with a sample score after a short wait.
        const t_ms = Math.round(elapsedMsRef.current);
        const call_id = "mock-demo-call";
        dispatch({ type: "server_event", event: { t_ms, type: "wrapup_saved", ok: true, call_id, qa: "sent" } });
        window.setTimeout(() => {
          dispatch({
            type: "server_event",
            event: {
              t_ms,
              type: "qa_result",
              call_id,
              status: "done",
              qa_score: 88,
              rating: "Good",
              fatal: false,
              breaches: [],
              lost: [],
            },
          });
        }, 2500);
      }
    }
  };

  const handleRatePrompt = (promptId: string, rating: FeedbackRating) => {
    sendCommand({ type: "feedback", prompt_id: promptId, rating });
    dispatch({ type: "local_feedback_rated", prompt_id: promptId, rating });
  };

  const handleFakeTogglePlay = () => {
    const player = fakePlayerRef.current;
    if (!player) return;
    if (player.isPlaying()) {
      player.pause();
      setFakePlaying(false);
    } else {
      player.play();
      setFakePlaying(true);
    }
    syncReplayAudio();
  };

  const handleFakeSpeedChange = (nextSpeed: number) => {
    setFakeSpeed(nextSpeed);
    fakePlayerRef.current?.setSpeed(nextSpeed);
    syncReplayAudio();
  };

  const handleFakeRestart = () => {
    dispatch({ type: "reset" });
    setElapsedMs(0);
    setFakePlaying(true);
    fakePlayerRef.current?.restart();
    syncReplayAudio();
  };

  const handleFakeSkipToEnd = () => {
    fakePlayerRef.current?.skipToEnd();
    setFakePlaying(false);
    syncReplayAudio();
  };

  const handleFakeSeek = (ms: number) => {
    fakePlayerRef.current?.seekTo(ms);
    setFakePlaying(Boolean(fakePlayerRef.current?.isPlaying()));
    syncReplayAudio();
  };

  const handleFakeSkip = (deltaMs: number) => {
    const player = fakePlayerRef.current;
    if (player) handleFakeSeek(player.getElapsedMs() + deltaMs);
  };

  const handleReplayFull = () => {
    setShareOpen(false);
    setReplayMode(true);
  };

  const handleExitReplay = () => setReplayMode(false);

  // Live simulation call: a real person plays the customer. Starting it shows the link to send them.
  const handleStartLiveSim = () => {
    if (state.lead && state.callStatus === "waiting") sendCommand({ type: "call_start", lead_id: state.lead.lead_id });
    setLiveSimActive(true);
    setShareOpen(true);
  };

  return (
    <div className="workstation" data-panel-mode={docked ? "docked" : "floating"}>
      <div className="narrow-notice" role="status" aria-live="polite" data-testid="narrow-notice">
        Wiser needs a screen at least 1024 px wide.
      </div>


      {streamError && (
        <div
          role="alert"
          style={{
            padding: "6px 14px",
            background: "var(--danger-bg)",
            borderBottom: "1px solid var(--danger-border)",
            color: "var(--danger-text)",
            fontSize: "var(--fs-xs)",
            fontWeight: 700,
          }}
        >
          Event stream error: {streamError}
        </div>
      )}

      <div
        className="workstation-body"
        ref={bodyRef}
        style={{ "--crm-flex": "1 1 0", "--wiser-w": `${100 - leftPct}%` } as React.CSSProperties}
      >
        <MockDialerBar
          callStatus={state.callStatus}
          lead={state.lead}
          elapsedMs={elapsedMs}
          totalFakeMs={totalFakeMs}
          isFakeMode={isFakeMode}
          fakePlaying={fakePlaying}
          fakeSpeed={fakeSpeed}
          wsState={wsState}
          open={dialerOpen}
          onOpenChange={handleDialerOpen}
          onReplayFull={canLive ? handleReplayFull : undefined}
          onStartLiveSim={canLive ? handleStartLiveSim : undefined}
          liveSimActive={liveSimActive}
          customerLink={customerLink}
          shareOpen={shareOpen}
          onShareOpenChange={setShareOpen}
          onFakeSeek={handleFakeSeek}
          onFakeSkip={handleFakeSkip}
          onExitReplay={replayMode ? handleExitReplay : undefined}
          onStartCall={handleStartCall}
          onEndCall={handleEndCall}
          micMuted={micMuted}
          onToggleMute={() => setMicMuted((m) => !m)}
          speakerOn={speakerOn}
          audioBlocked={audioBlocked}
          onToggleSpeaker={
            isFakeMode
              ? undefined
              : () => {
                  const next = !speakerOnRef.current;
                  speakerOnRef.current = next;
                  setSpeakerOn(next);
                  playerRef.current?.setMuted(!next);
                }
          }
          micStatus={
            isFakeMode
              ? undefined
              : agentMic.error
                ? "error"
                : agentMic.needsClick
                  ? "needs-click"
                  : agentMic.active
                    ? "live"
                    : "off"
          }
          onFakeTogglePlay={handleFakeTogglePlay}
          onFakeSpeedChange={handleFakeSpeedChange}
          onFakeRestart={handleFakeRestart}
          onFakeSkipToEnd={handleFakeSkipToEnd}
        />

        <MockCrmForm
          lead={state.lead}
          fields={state.fields}
          callStatus={state.callStatus}
          corrections={corrections}
          onCorrect={handleCorrect}
          theme={crmTheme}
          onThemeChange={handleCrmTheme}
        />

      {docked && (
        <SplitHandle
          pct={leftPct}
          min={WISER_SPLIT_MIN}
          max={WISER_SPLIT_MAX}
          defaultPct={WISER_SPLIT_DEFAULT}
          onChange={setLeftPct}
          containerRef={bodyRef}
        />
      )}
      <Floater
        state={correctedState}
        aiFields={state.fields}
        corrections={corrections}
        onCorrect={handleCorrect}
        visiblePrompts={visiblePrompts}
        elapsedMs={elapsedMs}
        theme={theme}
        textSize={textSize}
        isFakeMode={isFakeMode}
        docked={docked}
        onDockChange={handleDockChange}
        onThemeChange={setTheme}
        onTextSizeChange={setTextSize}
        onPromptAction={handlePromptAction}
        onAsk={handleAsk}
        onVoiceAskListening={setVoiceAsking}
        onRateAskAnswer={(rating) => {
          const answer = state.latestAskAnswer;
          if (answer) sendCommand({ type: "feedback", prompt_id: `ask-${answer.t_ms}`, rating });
          dispatch({ type: "local_dismiss_ask_answer" });
        }}
        onSaveWrapup={handleSaveWrapup}
        onRatePrompt={handleRatePrompt}
        onFinishFeedback={() => dispatch({ type: "local_set_post_call_phase", phase: "done" })}
        onReviewAgain={() => dispatch({ type: "local_set_post_call_phase", phase: "feedback" })}
        onApproveKb={(suggestionId) => sendCommand({ type: "kb_approve", suggestion_id: suggestionId })}
      />
      </div>
    </div>
  );
}
