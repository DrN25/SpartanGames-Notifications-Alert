"use client";

import React from "react";

interface ScoreBadgeProps {
  score: number;
  compact?: boolean;
}

export function ScoreBadge({ score, compact = false }: ScoreBadgeProps) {
  let tone =
    "bg-[var(--bg-well)] text-[var(--ink-secondary)] border-[var(--border-subtle)]";
  let label = "Base";

  if (score >= 80) {
    tone =
      "bg-[var(--emerald-soft)] text-[var(--emerald-signal)] border-[var(--emerald-border)]";
    label = "Muy alta";
  } else if (score >= 60) {
    tone =
      "bg-[var(--amber-soft)] text-[var(--amber-signal)] border-[var(--amber-border)]";
    label = "Oportunidad";
  } else if (score >= 40) {
    tone =
      "bg-[var(--cobalt-soft)] text-[var(--cobalt-signal)] border-[var(--cobalt-border)]";
    label = "Seguimiento";
  }

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 font-mono text-xs font-semibold tabular-nums ${tone}`}
      title={`Puntaje de oportunidad: ${score}/100 (${label})`}
    >
      <span>
        {score}
        {!compact ? "/100" : ""}
      </span>
      {!compact && (
        <span className="font-sans text-[11px] font-medium">· {label}</span>
      )}
    </span>
  );
}
