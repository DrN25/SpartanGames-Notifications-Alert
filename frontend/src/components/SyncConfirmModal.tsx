"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Clock,
  Database,
  Info,
  RefreshCw,
  ShieldAlert,
  Timer,
  X,
} from "lucide-react";
import { SyncStatusResponse } from "@/lib/api";

interface SyncConfirmModalProps {
  open: boolean;
  syncStatus: SyncStatusResponse | null;
  syncingMode: "live" | "cache" | null;
  onClose: () => void;
  onConfirmSync: (useCache: boolean) => Promise<void>;
}

function formatHms(msRemaining: number): string {
  const clamped = Math.max(0, Math.floor(msRemaining / 1000));
  const hrs = Math.floor(clamped / 3600);
  const mins = Math.floor((clamped % 3600) / 60);
  const secs = clamped % 60;
  return [hrs, mins, secs].map((n) => String(n).padStart(2, "0")).join(":");
}

function formatElapsedMs(msElapsed: number): string {
  const totalSec = Math.max(0, Math.floor(msElapsed / 1000));
  const days = Math.floor(totalSec / 86400);
  const hrs = Math.floor((totalSec % 86400) / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  if (days > 0) return `${days}d ${String(hrs).padStart(2, "0")}h ${String(mins).padStart(2, "0")}m`;
  if (hrs > 0) return `${hrs}h ${String(mins).padStart(2, "0")}m ${String(secs).padStart(2, "0")}s`;
  return `${String(mins).padStart(2, "0")}m ${String(secs).padStart(2, "0")}s`;
}

function formatDatePe(iso: string | null | undefined): string {
  if (!iso) return "Sin registro";
  return new Date(iso).toLocaleString("es-PE", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

const TRIGGER_LABELS: Record<string, string> = {
  manual: "API manual",
  cron: "Cron automático",
  cache_import: "Caché local",
};

export function SyncConfirmModal({
  open,
  syncStatus,
  syncingMode,
  onClose,
  onConfirmSync,
}: SyncConfirmModalProps) {
  const backdropRef = useRef<HTMLDivElement>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);

  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [syncStartedAtMs, setSyncStartedAtMs] = useState<number | null>(null);

  // Offset between server UTC clock and local browser clock
  const serverOffsetMs = useMemo(() => {
    const serverIso = syncStatus?.deltron?.quota?.server_time;
    if (!serverIso) return 0;
    const parsed = Date.parse(serverIso);
    return Number.isNaN(parsed) ? 0 : parsed - Date.now();
  }, [syncStatus?.deltron?.quota?.server_time]);

  useEffect(() => {
    if (backdropRef.current) {
      backdropRef.current.inert = !open;
    }
    if (open) {
      prevFocusRef.current = document.activeElement as HTMLElement | null;
      setNowMs(Date.now());
    } else if (
      prevFocusRef.current &&
      typeof prevFocusRef.current.focus === "function" &&
      document.contains(prevFocusRef.current)
    ) {
      prevFocusRef.current.focus();
      prevFocusRef.current = null;
    }
  }, [open]);

  // 1-second live chronometer while modal is open
  useEffect(() => {
    if (!open) return;
    const interval = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(interval);
  }, [open]);

  // Track elapsed execution time when a sync runs
  useEffect(() => {
    if (syncingMode) {
      setSyncStartedAtMs((prev) => prev ?? Date.now());
    } else {
      setSyncStartedAtMs(null);
    }
  }, [syncingMode]);

  function handleSafeClose() {
    if (syncingMode) return;
    if (
      backdropRef.current &&
      document.activeElement instanceof HTMLElement &&
      backdropRef.current.contains(document.activeElement)
    ) {
      document.activeElement.blur();
    }
    onClose();
  }

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") handleSafeClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, syncingMode]);

  const quota = syncStatus?.deltron?.quota;
  const effectiveNowMs = nowMs + serverOffsetMs;

  const pct4h = quota ? Math.min(100, Math.round((quota.used_4h / quota.limit_4h) * 100)) : 0;
  const pct24h = quota ? Math.min(100, Math.round((quota.used_24h / quota.limit_24h) * 100)) : 0;

  const next4hDiff = quota?.next_4h_reset_at
    ? Date.parse(quota.next_4h_reset_at) - effectiveNowMs
    : null;
  const next24hDiff = quota?.next_24h_reset_at
    ? Date.parse(quota.next_24h_reset_at) - effectiveNowMs
    : null;
  const nextCronDiff = quota?.next_scheduled_sync_at
    ? Date.parse(quota.next_scheduled_sync_at) - effectiveNowMs
    : null;
  const lastAnalysisElapsed = quota?.last_analysis_at
    ? effectiveNowMs - Date.parse(quota.last_analysis_at)
    : null;

  const recentDeltronRuns = (syncStatus?.recent_runs || [])
    .filter((r) => r.distributor === "deltron")
    .slice(0, 3);

  const canSyncLive = Boolean(quota?.can_sync_catalog) && Boolean(syncStatus?.deltron?.configured);
  const canRunCache = Boolean(quota?.has_local_cache);

  return (
    <div
      ref={backdropRef}
      data-open={open}
      aria-hidden={!open}
      onClick={handleSafeClose}
      className="overlay-backdrop fixed inset-0 z-50 flex items-center justify-center bg-[#141815]/35 p-3 sm:p-5"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Confirmar sincronización y re-análisis de Deltron"
        onClick={(e) => e.stopPropagation()}
        className="modal-panel flex max-h-[92vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-[var(--border-subtle)] px-5 py-4">
          <div className="min-w-0">
            <div className="inline-flex items-center gap-1.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
              <Timer className="h-3.5 w-3.5 text-[var(--emerald-signal)]" aria-hidden="true" />
              <span>Control de cuota y re-análisis · Deltron Partner API</span>
            </div>
            <h2 className="mt-2 text-lg font-bold text-[var(--ink-primary)]">
              ¿Deseas sincronizar o re-analizar el catálogo?
            </h2>
            <p className="mt-0.5 text-xs text-[var(--ink-secondary)]">
              Verifica el consumo real de peticiones y el tiempo restante antes de ejecutar el proceso completo.
            </p>
          </div>

          <button
            type="button"
            disabled={Boolean(syncingMode)}
            onClick={handleSafeClose}
            aria-label="Cerrar confirmación"
            className="btn-tactile shrink-0 rounded-md border border-[var(--border-subtle)] p-1.5 text-[var(--ink-muted)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)] disabled:opacity-40"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {/* Why this action asks for confirmation */}
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] p-3.5 text-xs leading-relaxed text-[var(--ink-secondary)]">
            <div className="flex items-center gap-1.5 font-semibold text-[var(--ink-primary)]">
              <Info className="h-4 w-4 shrink-0 text-[var(--emerald-signal)]" aria-hidden="true" />
              <span>Por qué se pide confirmación y qué hace el re-análisis</span>
            </div>
            <p className="mt-1.5">
              Deltron limita su endpoint completo <code className="font-mono text-[11px] text-[var(--ink-primary)]">/api/catalogo</code> a{" "}
              <strong className="text-[var(--ink-primary)]">4 descargas cada 4 horas</strong> y{" "}
              <strong className="text-[var(--ink-primary)]">8 descargas cada 24 horas</strong> (incluyendo las{" "}
              {quota?.scheduler_enabled
                ? "2 corridas automáticas de 08:00 y 20:00"
                : "corridas programadas"}{" "}
              con puesta al día automática si prendes el equipo después de esa hora).
              Cada sincronización descarga más de 3,300 productos, guarda un nuevo punto histórico de precio y stock, recalcula todos los{" "}
              <strong className="text-[var(--ink-primary)]">Deal Scores (0–100)</strong> (priorizando RAM y tarjetas gráficas) y evalúa alertas para WhatsApp y la bandeja web.
            </p>
          </div>

          {/* Real Quota Counters */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {/* 4-hour Window Counter */}
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-[var(--ink-secondary)]">
                  Ventana actual (4 horas)
                </span>
                <span className="font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                  {quota ? `${quota.used_4h}/${quota.limit_4h}` : "..."} usadas
                </span>
              </div>

              <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-[var(--bg-well)]">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    quota && quota.used_4h >= quota.limit_4h
                      ? "bg-[var(--danger-signal)]"
                      : quota && quota.used_4h >= 3
                        ? "bg-[var(--amber-signal)]"
                        : "bg-[var(--emerald-signal)]"
                  }`}
                  style={{ width: `${pct4h}%` }}
                />
              </div>

              <div className="mt-2.5 flex items-center justify-between text-[11px]">
                <span className="text-[var(--ink-muted)]">
                  {quota ? `${quota.remaining_4h} cupos disponibles` : "Cargando"}
                </span>
                <span className="font-mono tabular-nums text-[var(--ink-primary)]">
                  {next4hDiff !== null && next4hDiff > 0
                    ? `Libera 1 en ${formatHms(next4hDiff)}`
                    : "Ventana limpia ahora"}
                </span>
              </div>
            </div>

            {/* 24-hour Daily Counter */}
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-[var(--ink-secondary)]">
                  Límite diario (24 horas)
                </span>
                <span className="font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                  {quota ? `${quota.used_24h}/${quota.limit_24h}` : "..."} usadas
                </span>
              </div>

              <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-[var(--bg-well)]">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    quota && quota.used_24h >= quota.limit_24h
                      ? "bg-[var(--danger-signal)]"
                      : quota && quota.used_24h >= 6
                        ? "bg-[var(--amber-signal)]"
                        : "bg-[var(--emerald-signal)]"
                  }`}
                  style={{ width: `${pct24h}%` }}
                />
              </div>

              <div className="mt-2.5 flex items-center justify-between text-[11px]">
                <span className="text-[var(--ink-muted)]">
                  {quota ? `${quota.remaining_24h} cupos disponibles` : "Cargando"}
                </span>
                <span className="font-mono tabular-nums text-[var(--ink-primary)]">
                  {next24hDiff !== null && next24hDiff > 0
                    ? `Reinicio en ${formatHms(next24hDiff)}`
                    : "0 gastadas en 24h"}
                </span>
              </div>
            </div>
          </div>

          {/* Live Chronometer Strip */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 flex items-start gap-2.5">
              <Clock className="mt-0.5 h-4 w-4 shrink-0 text-[var(--ink-muted)]" aria-hidden="true" />
              <div className="min-w-0">
                <div className="text-[11px] font-medium text-[var(--ink-muted)]">
                  Tiempo desde el último análisis
                </div>
                <div className="mt-0.5 font-mono text-base font-bold tabular-nums text-[var(--ink-primary)]">
                  {lastAnalysisElapsed !== null && lastAnalysisElapsed >= 0
                    ? `Hace ${formatElapsedMs(lastAnalysisElapsed)}`
                    : "Sin análisis registrados"}
                </div>
                <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
                  {quota?.last_api_sync_at
                    ? `Última API en vivo: ${formatDatePe(quota.last_api_sync_at)}`
                    : "Último catálogo importado desde caché local"}
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 flex items-start gap-2.5">
              <Timer className="mt-0.5 h-4 w-4 shrink-0 text-[var(--emerald-signal)]" aria-hidden="true" />
              <div className="min-w-0">
                <div className="text-[11px] font-medium text-[var(--ink-muted)]">
                  Próxima sincronización automática
                </div>
                <div className="mt-0.5 font-mono text-base font-bold tabular-nums text-[var(--emerald-signal)]">
                  {nextCronDiff !== null && nextCronDiff > 0
                    ? `En ${formatHms(nextCronDiff)}`
                    : "00:00:00"}
                </div>
                <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
                  Programada: {formatDatePe(quota?.next_scheduled_sync_at)} (Lima{" "}
                  {(quota?.scheduled_hours_lima || [8, 20])
                    .map((h) => `${String(h).padStart(2, "0")}:00`)
                    .join(" / ")}
                  )
                </div>
              </div>
            </div>
          </div>

          {/* Running Chronometer Notice if Syncing Now */}
          {syncingMode && syncStartedAtMs !== null && (
            <div
              role="status"
              className="flex items-center justify-between gap-3 rounded-lg border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-4 py-3 text-xs text-[var(--emerald-signal)]"
            >
              <div className="flex items-center gap-2 font-medium">
                <RefreshCw className="h-4 w-4 animate-spin shrink-0" aria-hidden="true" />
                <span>
                  {syncingMode === "live"
                    ? "Descargando catálogo en vivo desde Deltron y recalculando puntajes..."
                    : "Re-analizando archivo local y evaluando reglas de alerta..."}
                </span>
              </div>
              <span className="font-mono text-sm font-bold tabular-nums shrink-0">
                {formatElapsedMs(nowMs - syncStartedAtMs)}
              </span>
            </div>
          )}

          {/* Quota Blocked Warning */}
          {quota && !quota.can_sync_catalog && (
            <div className="flex items-start gap-2 rounded-lg border border-[var(--danger-border)] bg-[var(--danger-soft)] px-4 py-3 text-xs text-[var(--danger-signal)]">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div>
                <div className="font-semibold">
                  Límite de peticiones en vivo alcanzado temporalmente
                </div>
                <p className="mt-0.5">
                  Espera a que el cronómetro de ventana libere un cupo o ejecuta el re-análisis desde la caché local sin gastar cuota.
                </p>
              </div>
            </div>
          )}

          {/* Recent Runs Mini-Ledger */}
          {recentDeltronRuns.length > 0 && (
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
              <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                Últimas ejecuciones registradas
              </div>
              <div className="divide-y divide-[var(--border-subtle)] text-xs">
                {recentDeltronRuns.map((run) => (
                  <div
                    key={run.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-1.5"
                  >
                    <div className="flex items-center gap-2">
                      <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--ink-primary)]">
                        {TRIGGER_LABELS[run.trigger_type] || run.trigger_type}
                      </span>
                      <span className="font-mono text-[11px] text-[var(--ink-muted)]">
                        {formatDatePe(run.started_at)}
                      </span>
                    </div>
                    <div className="font-mono text-[11px] tabular-nums text-[var(--ink-secondary)]">
                      {run.items_fetched.toLocaleString("es-PE")} SKUs · Top {run.top_score}/100
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Action Confirmation Footer */}
        <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-well)] px-5 py-3.5 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-medium text-[var(--ink-primary)]">
              Elige cómo proceder:
            </span>
            {canRunCache && quota?.local_cache_updated_at && (
              <span className="font-mono text-[11px] text-[var(--ink-muted)]">
                Caché en disco: {formatDatePe(quota.local_cache_updated_at)}
              </span>
            )}
          </div>

          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-between">
            <button
              type="button"
              disabled={Boolean(syncingMode)}
              onClick={handleSafeClose}
              className="btn-tactile rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-2 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] disabled:opacity-40"
            >
              Cancelar
            </button>

            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <button
                type="button"
                disabled={Boolean(syncingMode) || !canRunCache}
                onClick={() => void onConfirmSync(true)}
                title="Recalcula puntajes y reglas usando la última copia local sin consumir cuota de Deltron"
                className="btn-tactile inline-flex items-center justify-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-2 text-xs font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-hover)] disabled:opacity-40"
              >
                <Database className="h-3.5 w-3.5 text-[var(--emerald-signal)]" aria-hidden="true" />
                <span>Re-analizar caché local (0 cupos)</span>
              </button>

              <button
                type="button"
                disabled={Boolean(syncingMode) || !canSyncLive}
                onClick={() => void onConfirmSync(false)}
                title="Descarga catálogo actualizado desde Deltron API y consume 1 cupo de la cuota"
                className="btn-tactile inline-flex items-center justify-center gap-1.5 rounded-md bg-[var(--ink-primary)] px-4 py-2 text-xs font-medium text-white hover:bg-[#262d28] disabled:opacity-45"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${syncingMode === "live" ? "animate-spin" : ""}`}
                  aria-hidden="true"
                />
                <span>Confirmar descarga en vivo (-1 cupo)</span>
              </button>
            </div>
          </div>

          {!syncStatus?.deltron?.configured && (
            <div className="flex items-center gap-1.5 text-[11px] text-[var(--amber-signal)]">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>Faltan credenciales de Deltron en .env para descarga en vivo.</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
