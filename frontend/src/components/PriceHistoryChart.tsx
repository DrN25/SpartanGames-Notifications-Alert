"use client";

import React from "react";
import { HistoryPoint, PriceSummary } from "@/lib/api";

interface PriceHistoryChartProps {
  history: HistoryPoint[];
  summary?: PriceSummary;
}

export function PriceHistoryChart({ history, summary }: PriceHistoryChartProps) {
  const valid = history.filter((p) => p.effective_price !== null);

  if (valid.length === 0) {
    return (
      <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] p-5 text-center text-xs text-[var(--ink-muted)]">
        Sin capturas de precio registradas todavía para este SKU.
      </div>
    );
  }

  if (valid.length === 1) {
    const point = valid[0];
    const dateLabel = new Date(point.captured_at).toLocaleDateString("es-PE", {
      day: "2-digit",
      month: "short",
      year: "numeric",
    });
    return (
      <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] px-4 py-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-xs font-medium text-[var(--ink-primary)]">
            Primer punto de referencia registrado
          </div>
          <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
            Capturado el {dateLabel}. Los próximos ciclos de sincronización dibujarán la curva temporal aquí.
          </p>
        </div>
        <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-right">
          <div className="text-[11px] text-[var(--ink-muted)]">Precio efectivo</div>
          <div className="font-mono text-sm font-semibold tabular-nums text-[var(--emerald-signal)]">
            ${point.effective_price?.toFixed(2)}
          </div>
        </div>
      </div>
    );
  }

  const width = 620;
  const height = 190;
  const padLeft = 56;
  const padRight = 18;
  const padTop = 18;
  const padBottom = 30;
  const innerW = width - padLeft - padRight;
  const innerH = height - padTop - padBottom;

  const prices = valid.flatMap((p) => {
    const arr = [p.effective_price as number];
    if (p.price_regular !== null) arr.push(p.price_regular);
    return arr;
  });

  const minVal = Math.min(...prices);
  const maxVal = Math.max(...prices);
  const spread = maxVal - minVal;
  const pad = spread > 0 ? spread * 0.14 : Math.max(1, minVal * 0.05);
  const yMin = Math.max(0, minVal - pad);
  const yMax = maxVal + pad;

  const toX = (idx: number) =>
    padLeft + (idx / Math.max(1, valid.length - 1)) * innerW;
  const toY = (val: number) =>
    padTop + innerH - ((val - yMin) / Math.max(0.001, yMax - yMin)) * innerH;

  const effPath = valid
    .map(
      (p, i) =>
        `${i === 0 ? "M" : "L"} ${toX(i).toFixed(1)} ${toY(
          p.effective_price as number
        ).toFixed(1)}`
    )
    .join(" ");

  const regPoints = valid
    .map((p, i) =>
      p.price_regular !== null
        ? { x: toX(i), y: toY(p.price_regular) }
        : null
    )
    .filter((pt): pt is { x: number; y: number } => pt !== null);

  const hasDiffReg =
    regPoints.length === valid.length &&
    valid.some(
      (p) =>
        p.price_regular !== null &&
        p.effective_price !== null &&
        Math.abs(p.price_regular - p.effective_price) > 0.01
    );

  const regPath = hasDiffReg
    ? regPoints
        .map(
          (pt, i) => `${i === 0 ? "M" : "L"} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`
        )
        .join(" ")
    : "";

  const areaPath = `${effPath} L ${toX(valid.length - 1).toFixed(1)} ${(
    padTop + innerH
  ).toFixed(1)} L ${toX(0).toFixed(1)} ${(padTop + innerH).toFixed(1)} Z`;

  const yTicks = [yMax, (yMax + yMin) / 2, yMin];
  const spanHours =
    (Date.parse(valid[valid.length - 1].captured_at) - Date.parse(valid[0].captured_at)) / 3600000;
  const showTime = spanHours < 72;

  return (
    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2.5">
      {summary && (
        <div className="grid grid-cols-3 gap-2">
          <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-1.5">
            <div className="text-[10px] text-[var(--ink-muted)]">Mínimo hist.</div>
            <div className="font-mono text-xs font-bold tabular-nums text-[var(--emerald-signal)]">
              {summary.min_effective !== null ? `$${summary.min_effective.toFixed(2)}` : "—"}
            </div>
          </div>
          <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-1.5">
            <div className="text-[10px] text-[var(--ink-muted)]">Promedio</div>
            <div className="font-mono text-xs font-semibold tabular-nums text-[var(--ink-primary)]">
              {summary.avg_effective !== null ? `$${summary.avg_effective.toFixed(2)}` : "—"}
            </div>
          </div>
          <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-1.5">
            <div className="text-[10px] text-[var(--ink-muted)]">Máximo hist.</div>
            <div className="font-mono text-xs font-semibold tabular-nums text-[var(--ink-primary)]">
              {summary.max_effective !== null ? `$${summary.max_effective.toFixed(2)}` : "—"}
            </div>
          </div>
        </div>
      )}
      <div className="flex items-center justify-between text-xs text-[var(--ink-muted)]">
        <span className="font-medium text-[var(--ink-secondary)]">
          Evolución de precio efectivo ({valid.length} capturas)
        </span>
        <div className="flex items-center gap-4 text-[11px]">
          <span className="inline-flex items-center gap-1.5 text-[var(--ink-secondary)]">
            <span className="inline-block h-2 w-2 rounded-full bg-[var(--emerald-signal)]" />
            Precio efectivo
          </span>
          {hasDiffReg && (
            <span className="inline-flex items-center gap-1.5 text-[var(--ink-muted)]">
              <span className="inline-block h-0.5 w-3 border-t border-dashed border-[var(--ink-muted)]" />
              Precio regular
            </span>
          )}
        </div>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-auto overflow-visible"
        role="img"
        aria-label="Gráfico de evolución de precios en USD"
      >
        {/* Horizontal grid lines & Y axis labels */}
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
                ${tick.toFixed(2)}
              </text>
            </g>
          );
        })}

        {/* Subtle area tint under effective price */}
        <path d={areaPath} fill="#0B6E4F" fillOpacity="0.07" />

        {/* Regular price dashed reference line */}
        {regPath && (
          <path
            d={regPath}
            fill="none"
            stroke="#8B948D"
            strokeWidth="1.5"
            strokeDasharray="4 4"
          />
        )}

        {/* Effective price crisp line */}
        <path
          d={effPath}
          fill="none"
          stroke="#0B6E4F"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />

        {/* Data points */}
        {valid.map((p, i) => {
          const cx = toX(i);
          const cy = toY(p.effective_price as number);
          const showLabel =
            i === 0 || i === valid.length - 1 || (valid.length >= 5 && i === Math.floor(valid.length / 2));
          const dStr = showTime
            ? new Date(p.captured_at).toLocaleString("es-PE", {
                day: "2-digit",
                month: "2-digit",
                hour: "2-digit",
                minute: "2-digit",
                hour12: false,
              })
            : new Date(p.captured_at).toLocaleDateString("es-PE", {
                day: "2-digit",
                month: "short",
              });
          return (
            <g key={i}>
              <circle
                cx={cx}
                cy={cy}
                r="3.2"
                fill="#FFFFFF"
                stroke="#0B6E4F"
                strokeWidth="2"
              />
              {showLabel && (
                <text
                  x={cx}
                  y={height - 8}
                  textAnchor={
                    i === 0 ? "start" : i === valid.length - 1 ? "end" : "middle"
                  }
                  fill="#5D665F"
                  fontSize="10"
                  fontFamily="var(--font-mono), monospace"
                >
                  {dStr}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
