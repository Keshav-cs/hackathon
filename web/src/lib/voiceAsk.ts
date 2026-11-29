"use client";

import React from "react";

/**
 * Voice ask: the agent speaks a question to the knowledge base instead of typing it mid-call.
 *
 * Uses the browser's speech recognition (Chrome and Edge; hi-IN or en-IN, which both handle Hinglish), so it needs no
 * key and no gateway change. While it listens, the caller mutes the call mic, so the customer never hears the question
 * and the gateway never transcribes it as part of the call.
 */

// Minimal typings: the Web Speech API is not in every TypeScript DOM lib.
interface RecognitionAlternative { transcript: string }
interface RecognitionResult { readonly isFinal: boolean; readonly length: number; [i: number]: RecognitionAlternative }
interface RecognitionEvent { readonly resultIndex: number; readonly results: { readonly length: number; [i: number]: RecognitionResult } }
interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function voiceAskSupported(): boolean {
  return recognitionCtor() !== null;
}

/** BCP-47 tag for the prompter language. Hindi gets Devanagari text; en-IN keeps Hinglish in Latin script. */
export function speechLang(lang: "en" | "hi"): string {
  return lang === "hi" ? "hi-IN" : "en-IN";
}

const ERRORS: Record<string, string> = {
  "not-allowed": "Microphone permission was refused.",
  "service-not-allowed": "Speech recognition is blocked in this browser.",
  "no-speech": "Didn't catch that. Tap the mic and ask again.",
  "audio-capture": "No microphone found.",
  network: "Speech recognition needs a network connection.",
};

export function voiceAskError(code: string): string {
  return ERRORS[code] ?? "Voice ask stopped. Type the question instead.";
}

/** Joins the recognised text so far; `final` is true once every piece is final. */
export function joinResults(e: RecognitionEvent): { text: string; final: boolean } {
  let text = "";
  let final = true;
  for (let i = 0; i < e.results.length; i++) {
    const r = e.results[i];
    text += r[0]?.transcript ?? "";
    if (!r.isFinal) final = false;
  }
  return { text: text.replace(/\s+/g, " ").trim(), final };
}

export interface VoiceAsk {
  supported: boolean;
  listening: boolean;
  /** What has been heard so far (shown in the ask box while listening). */
  partial: string;
  error: string | null;
  toggle: () => void;
}

export function useVoiceAsk(opts: {
  lang: "en" | "hi";
  onQuestion: (q: string) => void;
  onListeningChange?: (on: boolean) => void;
}): VoiceAsk {
  const [supported, setSupported] = React.useState(false);
  const [listening, setListening] = React.useState(false);
  const [partial, setPartial] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const recRef = React.useRef<Recognition | null>(null);
  const heardRef = React.useRef("");
  const optsRef = React.useRef(opts);
  optsRef.current = opts;

  // Detect after mount, so the server render and the first client render match.
  React.useEffect(() => setSupported(voiceAskSupported()), []);

  const setOn = React.useCallback((on: boolean) => {
    setListening(on);
    optsRef.current.onListeningChange?.(on);
  }, []);

  const stop = React.useCallback(() => recRef.current?.stop(), []);

  const start = React.useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor) return;
    const rec = new Ctor();
    rec.lang = speechLang(optsRef.current.lang);
    rec.interimResults = true;
    rec.continuous = false; // one question per tap; it stops by itself after a pause
    rec.maxAlternatives = 1;
    heardRef.current = "";
    rec.onresult = (e) => {
      const { text } = joinResults(e);
      heardRef.current = text;
      setPartial(text);
    };
    rec.onerror = (e) => {
      if (e.error !== "aborted") setError(voiceAskError(e.error));
    };
    rec.onend = () => {
      recRef.current = null;
      setOn(false);
      setPartial("");
      const q = heardRef.current.trim();
      if (q) optsRef.current.onQuestion(q.slice(0, 500));
    };
    recRef.current = rec;
    setError(null);
    setPartial("");
    setOn(true);
    try {
      rec.start();
    } catch {
      recRef.current = null;
      setOn(false);
      setError(voiceAskError("start"));
    }
  }, [setOn]);

  const toggle = React.useCallback(() => (recRef.current ? stop() : start()), [start, stop]);

  // Never leave the call mic muted: stop listening if the component goes away.
  React.useEffect(() => () => {
    if (recRef.current) {
      recRef.current.onend = null;
      recRef.current.abort();
      recRef.current = null;
      optsRef.current.onListeningChange?.(false);
    }
  }, []);

  return { supported, listening, partial, error, toggle };
}
