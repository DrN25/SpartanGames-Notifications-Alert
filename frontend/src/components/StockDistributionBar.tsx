"use client";

import React from "react";

interface StockDistributionBarProps {
  stockArequipa: number;
  stockLima: number;
  stockOther: number;
  stockTotal: number;
  showPercentagesInLegend?: boolean;
  headerLabel?: string;
}

export function StockDistributionBar({
  stockArequipa,
  stockLima,
  stockOther,
  stockTotal,
  showPercentagesInLegend = false,
  headerLabel,
}: StockDistributionBarProps) {
  const total = Math.max(0, stockTotal);
  const aqpPct = total > 0 ? Math.round((stockArequipa / total) * 100) : 0;
  const limaPct = total > 0 ? Math.round((stockLima / total) * 100) : 0;
  const otherPct = total > 0 ? Math.max(0, 100 - aqpPct - limaPct) : 0;

  return (
    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)]/70 p-2.5 space-y-2">
      {headerLabel ? (
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-[var(--ink-secondary)]">{headerLabel}</span>
          <span className="font-mono font-bold tabular-nums text-[var(--ink-primary)]">
            {total} u. totales
          </span>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div className="flex flex-wrap items-center gap-3 font-mono tabular-nums">
            <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-aqp-ink)]">
              <span className="h-2.5 w-2.5 rounded-sm bg-[var(--hub-aqp)] ring-1 ring-black/10" />
              AQP: {stockArequipa} u.
            </span>
            <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-lima-ink)]">
              <span className="h-2.5 w-2.5 rounded-sm bg-[var(--hub-lima)] ring-1 ring-black/10" />
              Lima: {stockLima} u.
            </span>
            {stockOther > 0 && (
              <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-other-ink)]">
                <span className="h-2.5 w-2.5 rounded-sm bg-[var(--hub-other)] ring-1 ring-black/15" />
                Otras: {stockOther} u.
              </span>
            )}
          </div>
          <span className="font-mono font-bold tabular-nums text-[var(--ink-primary)]">
            Total: {total} u.
          </span>
        </div>
      )}

      {/* Taller segmented bar with crisp white gaps separating Arequipa, Lima, and Other hubs */}
      <div className="flex h-4 w-full items-stretch gap-[3px] overflow-hidden rounded-md bg-[var(--bg-surface)] p-[2px] border border-[var(--border-strong)]/70">
        {aqpPct > 0 && (
          <div
            style={{ width: `${aqpPct}%` }}
            className="flex items-center justify-center rounded-[3px] bg-[var(--hub-aqp)] font-mono text-[10px] font-bold text-white tabular-nums transition-all duration-300"
            title={`Arequipa: ${stockArequipa} u. (${aqpPct}%)`}
          >
            {aqpPct >= 18 ? `${aqpPct}%` : null}
          </div>
        )}
        {limaPct > 0 && (
          <div
            style={{ width: `${limaPct}%` }}
            className="flex items-center justify-center rounded-[3px] bg-[var(--hub-lima)] font-mono text-[10px] font-bold text-white tabular-nums transition-all duration-300"
            title={`Lima: ${stockLima} u. (${limaPct}%)`}
          >
            {limaPct >= 18 ? `${limaPct}%` : null}
          </div>
        )}
        {otherPct > 0 && (
          <div
            style={{ width: `${otherPct}%` }}
            className="flex items-center justify-center rounded-[3px] bg-[var(--hub-other)] font-mono text-[10px] font-bold text-[#422006] tabular-nums transition-all duration-300"
            title={`Otras sedes: ${stockOther} u. (${otherPct}%)`}
          >
            {otherPct >= 18 ? `${otherPct}%` : null}
          </div>
        )}
      </div>

      {showPercentagesInLegend && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono tabular-nums">
          <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-aqp-ink)]">
            <span className="h-2.5 w-2.5 rounded-sm bg-[var(--hub-aqp)]" />
            Arequipa: {stockArequipa} u. ({aqpPct}%)
          </span>
          <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-lima-ink)]">
            <span className="h-2.5 w-2.5 rounded-sm bg-[var(--hub-lima)]" />
            Lima: {stockLima} u. ({limaPct}%)
          </span>
          <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-other-ink)]">
            <span className="h-2.5 w-2.5 rounded-sm bg-[var(--hub-other)]" />
            Otras: {stockOther} u. ({otherPct}%)
          </span>
        </div>
      )}
    </div>
  );
}
