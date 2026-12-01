"use client";

import React from "react";
import { HistoryPoint, StockSummary } from "@/lib/api";

interface StockHistoryChartProps {
  history: HistoryPoint[];
  summary?: StockSummary;
}

function formatAxisStamp(iso: string, showTime: boolean): string {
  const d = new Date(iso);
  if (showTime) {
    return d.toLocaleString("es-PE", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  }
  return d.toLocaleDateString("es-PE", {
    day: "2-digit",
    month: "short",
  });
}

export function StockHistoryChart({ history, summary }: StockHistoryChartProps) {
  if (!history || history.length === 0) {
    return (
      <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] p-5 text-center text-xs text-[var(--ink-muted)]">
        Sin registros históricos de stock disponibles todavía para este SKU.
      </div>
    );
  }

  const latest = history[history.length - 1];
  const prev = history.length >= 2 ? history[history.length - 2] : null;
  const totalSeries = history.map((h) => h.stock_total);
  const currentTotal = summary?.current_total ?? latest.stock_total;
  const minTotal = summary?.min_total ?? Math.min(...totalSeries);
  const maxTotal = summary?.max_total ?? Math.max(...totalSeries);
  const deltaTotal =
    summary?.delta_total_vs_prev !== undefined
      ? summary.delta_total_vs_prev
      : prev
        ? latest.stock_total - prev.stock_total
        : null;
  const deltaAqp =
    summary?.delta_aqp_vs_prev !== undefined
      ? summary.delta_aqp_vs_prev
      : prev
        ? latest.stock_arequipa - prev.stock_arequipa
        : null;

  const hasOther = history.some((h) => (h.stock_other ?? 0) > 0);

  if (history.length === 1) {
    const point = history[0];
    return (
      <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] px-4 py-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-xs font-medium text-[var(--ink-primary)]">
            Primer punto de trazabilidad de inventario
          </div>
          <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
            Capturado el {formatAxisStamp(point.captured_at, true)}. Las siguientes sincronizaciones (08:00 y 20:00) graficarán la rotación de stock por sede.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="rounded-md border border-[var(--hub-aqp-border)] bg-[var(--hub-aqp-soft)] px-2.5 py-1.5 text-right">
            <div className="text-[10px] font-medium text-[var(--hub-aqp-ink)]">Arequipa</div>
            <div className="font-mono text-xs font-semibold tabular-nums text-[var(--hub-aqp-ink)]">
              {point.stock_arequipa} u.
            </div>
          </div>
          <div className="rounded-md border border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] px-2.5 py-1.5 text-right">
            <div className="text-[10px] font-medium text-[var(--hub-lima-ink)]">Lima</div>
            <div className="font-mono text-xs font-semibold tabular-nums text-[var(--hub-lima-ink)]">
              {point.stock_lima} u.
            </div>
          </div>
          {(point.stock_other ?? 0) > 0 && (
            <div className="rounded-md border border-[var(--hub-other-border)] bg-[var(--hub-other-soft)] px-2.5 py-1.5 text-right">
              <div className="text-[10px] font-medium text-[var(--hub-other-ink)]">Otras</div>
              <div className="font-mono text-xs font-semibold tabular-nums text-[var(--hub-other-ink)]">
                {point.stock_other} u.
              </div>
            </div>
          )}
          <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-right">
            <div className="text-[10px] text-[var(--ink-muted)]">Total</div>
            <div className="font-mono text-xs font-semibold tabular-nums text-[var(--ink-primary)]">
              {point.stock_total} u.
            </div>
          </div>
        </div>
      </div>
    );
  }

  const width = 620;
  const height = 192;
  const padLeft = 46;
  const padRight = 18;
  const padTop = 18;
  const padBottom = 30;
  const innerW = width - padLeft - padRight;
  const innerH = height - padTop - padBottom;

  const allValues = history.flatMap((h) => [
    h.stock_total,
    h.stock_arequipa,
    h.stock_lima,
    h.stock_other ?? 0,
  ]);
  const rawMax = Math.max(...allValues, 1);
  const yMin = 0;
  const yMax = Math.max(4, Math.ceil(rawMax * 1.15));

  const toX = (idx: number) =>
    padLeft + (idx / Math.max(1, history.length - 1)) * innerW;
  const toY = (val: number) =>
    padTop + innerH - ((val - yMin) / Math.max(1, yMax - yMin)) * innerH;

  const buildPath = (extractor: (h: HistoryPoint) => number) =>
    history
      .map((h, i) => `${i === 0 ? "M" : "L"} ${toX(i).toFixed(1)} ${toY(extractor(h)).toFixed(1)}`)
      .join(" ");

  const totalPath = buildPath((h) => h.stock_total);
  const aqpPath = buildPath((h) => h.stock_arequipa);
  const limaPath = buildPath((h) => h.stock_lima);
  const otherPath = hasOther ? buildPath((h) => h.stock_other ?? 0) : "";
  const aqpArea = `${aqpPath} L ${toX(history.length - 1).toFixed(1)} ${(padTop + innerH).toFixed(1)} L ${toX(0).toFixed(1)} ${(padTop + innerH).toFixed(1)} Z`;

  const yTicks = [yMax, Math.round(yMax / 2), 0];
  const spanHours =
    (Date.parse(history[history.length - 1].captured_at) - Date.parse(history[0].captured_at)) /
    3600000;
  const showTime = spanHours < 72;

  return (
    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-3">
      {/* Traceability KPI Mini-Strip */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-1.5">
          <div className="text-[10px] text-[var(--ink-muted)]">Stock actual</div>
          <div className="font-mono text-xs font-bold tabular-nums text-[var(--ink-primary)]">
            {currentTotal} u.
          </div>
        </div>
        <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-1.5">
          <div className="text-[10px] text-[var(--ink-muted)]">Mín / Máx histórico</div>
          <div className="font-mono text-xs font-semibold tabular-nums text-[var(--ink-primary)]">
            {minTotal} – {maxTotal} u.
          </div>
        </div>
        <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-1.5">
          <div className="text-[10px] text-[var(--ink-muted)]">Variación total</div>
          <div
            className={`font-mono text-xs font-semibold tabular-nums ${
              deltaTotal === null || deltaTotal === 0
                ? "text-[var(--ink-secondary)]"
                : deltaTotal > 0
                  ? "text-[var(--emerald-signal)]"
                  : "text-[var(--danger-signal)]"
            }`}
          >
            {deltaTotal === null
              ? "Estable"
              : deltaTotal === 0
                ? "Sin cambios"
                : `${deltaTotal > 0 ? "+" : ""}${deltaTotal} u.`}
          </div>
        </div>
        <div className="rounded-md border border-[var(--hub-aqp-border)] bg-[var(--hub-aqp-soft)] px-2.5 py-1.5">
          <div className="text-[10px] font-medium text-[var(--hub-aqp-ink)]">Pulso Arequipa</div>
          <div className="font-mono text-xs font-semibold tabular-nums text-[var(--hub-aqp-ink)]">
            {latest.stock_arequipa} u.
            {deltaAqp !== null && deltaAqp !== 0
              ? ` (${deltaAqp > 0 ? "+" : ""}${deltaAqp})`
              : ""}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--ink-muted)]">
        <span className="font-medium text-[var(--ink-secondary)]">
          Trazabilidad de stock por almacén ({history.length} capturas)
        </span>
        <div className="flex flex-wrap items-center gap-3 text-[11px]">
          <span className="inline-flex items-center gap-1.5 text-[var(--ink-primary)]">
            <span className="inline-block h-2 w-2 rounded-full bg-[var(--ink-primary)]" />
            Total
          </span>
          <span className="inline-flex items-center gap-1.5 font-medium text-[var(--hub-aqp-ink)]">
            <span className="inline-block h-2 w-2 rounded-full bg-[var(--hub-aqp)]" />
            Arequipa
          </span>
          <span className="inline-flex items-center gap-1.5 font-medium text-[var(--hub-lima-ink)]">
            <span className="inline-block h-0.5 w-3 border-t-2 border-dashed border-[var(--hub-lima)]" />
            Lima
          </span>
          {hasOther && (
            <span className="inline-flex items-center gap-1.5 font-medium text-[var(--hub-other-ink)]">
              <span className="inline-block h-0.5 w-3 border-t-2 border-dotted border-[var(--hub-other)]" />
              Otras
            </span>
          )}
        </div>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-auto overflow-visible"
        role="img"
        aria-label="Gráfico histórico de stock total, Arequipa, Lima y otras sedes"
      >
        {yTicks.map((tick, idx) => {
          const y = toY(tick);
          return (
            <g key={idx}>
              <line
                x1={padLeft}
                x2={width - padRight}
                y1={y}
                y2={y}
                stroke="#E2E4DE"
                strokeDasharray="3 3"
              />
              <text
                x={padLeft - 8}
                y={y + 3.5}
                textAnchor="end"
                fill="#5D665F"
                fontSize="10"
                fontFamily="var(--font-mono), monospace"
              >
                {tick}u
              </text>
            </g>
          );
        })}

        <path d={aqpArea} fill="#C84B11" fillOpacity="0.09" />

        {otherPath && (
          <path
            d={otherPath}
            fill="none"
            stroke="#7839C7"
            strokeWidth="1.7"
            strokeDasharray="2 3"
            strokeLinecap="round"
          />
        )}

        <path
          d={limaPath}
          fill="none"
          stroke="#1D5BD6"
          strokeWidth="1.8"
          strokeDasharray="5 3"
          strokeLinecap="round"
        />

        <path
          d={aqpPath}
          fill="none"
          stroke="#C84B11"
          strokeWidth="2.1"
          strokeLinecap="round"
          strokeLinejoin="round"
        />

        <path
          d={totalPath}
          fill="none"
          stroke="#141815"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />

        {history.map((h, i) => {
          const cx = toX(i);
          const cyTotal = toY(h.stock_total);
          const cyAqp = toY(h.stock_arequipa);
          const showLabel =
            i === 0 || i === history.length - 1 || (history.length >= 5 && i === Math.floor(history.length / 2));
          return (
            <g key={i}>
              <circle cx={cx} cy={cyTotal} r="3.2" fill="#FFFFFF" stroke="#141815" strokeWidth="2" />
              <circle cx={cx} cy={cyAqp} r="2.7" fill="#C84B11" />
              {showLabel && (
                <text
                  x={cx}
                  y={height - 8}
                  textAnchor={i === 0 ? "start" : i === history.length - 1 ? "end" : "middle"}
                  fill="#5D665F"
                  fontSize="10"
                  fontFamily="var(--font-mono), monospace"
                >
                  {formatAxisStamp(h.captured_at, showTime)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
