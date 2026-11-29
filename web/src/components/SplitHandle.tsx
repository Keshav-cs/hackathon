"use client";

import React from "react";

interface SplitHandleProps {
  /** Width of everything left of the handle as a percentage of the container. */
  pct: number;
  min: number;
  max: number;
  defaultPct: number;
  onChange: (pct: number) => void;
  /** The element whose width the percentage refers to. */
  containerRef: React.RefObject<HTMLElement | null>;
}

/** Draggable divider between the CRM pane and the assist panel. Mouse, touch and keyboard (arrows, Home to reset). */
export function SplitHandle({ pct, min, max, defaultPct, onChange, containerRef }: SplitHandleProps) {
  const clamp = (v: number) => Math.min(max, Math.max(min, v));

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    const move = (ev: PointerEvent) => {
      const box = containerRef.current?.getBoundingClientRect();
      if (box && box.width > 0) onChange(clamp(((ev.clientX - box.left) / box.width) * 100));
    };
    const up = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 5 : 2;
    if (e.key === "ArrowLeft") onChange(clamp(pct - step));
    else if (e.key === "ArrowRight") onChange(clamp(pct + step));
    else if (e.key === "Home") onChange(defaultPct);
    else return;
    e.preventDefault();
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize Quote & Proposal and Wiser panels"
      aria-valuenow={Math.round(pct)}
      aria-valuemin={min}
      aria-valuemax={max}
      tabIndex={0}
      className="split-handle"
      data-testid="split-handle"
      title="Drag to resize. Arrow keys adjust, Home or double-click resets."
      onPointerDown={onPointerDown}
      onKeyDown={onKeyDown}
      onDoubleClick={() => onChange(defaultPct)}
    >
      <span className="split-grip" aria-hidden="true" />
    </div>
  );
}
