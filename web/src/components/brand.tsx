import React from "react";

/**
 * Brand marks (chosen on the "NautAI and Wiser Logos" canvas).
 * NautAI: N6 Tide badge, a rounded tile with an N and a tide line along its foot.
 * Wiser (the RTA product): W8 Speaking tile, the same rounded tile with a speech tail and a W.
 * Colours come from CSS: `color` is the tile, `--brand-on` the letter, `--brand-acc` the tide.
 */

export function NautAIMark({ size = 26, className }: { size?: number; className?: string }) {
  const id = `nautai-clip-${React.useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true" className={className}>
      <clipPath id={id}>
        <rect x="2" y="2" width="44" height="44" rx="12" />
      </clipPath>
      <g clipPath={`url(#${id})`}>
        <rect x="2" y="2" width="44" height="44" fill="currentColor" />
        <path d="M15 33 V13 L33 33 V13" fill="none" stroke="var(--brand-on, #ffffff)" strokeWidth="4.6" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M-2 42 q5 -4.5 10 0 t10 0 t10 0 t10 0 t10 0 t10 0" fill="none" stroke="var(--brand-acc, #5eead4)" strokeWidth="3.4" />
      </g>
    </svg>
  );
}

export function WiserMark({ size = 22, className }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true" className={className}>
      <path d="M14 3 H34 A11 11 0 0 1 45 14 V27 A11 11 0 0 1 34 38 H16 L6 46 V14 A11 11 0 0 1 14 3 Z" fill="currentColor" />
      <path d="M13 13 L18.5 29 L25 18 L31.5 29 L37 13" fill="none" stroke="var(--brand-on, #1a58c4)" strokeWidth="4.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
