"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  BrainCircuit,
  Cpu,
  MapPin,
  RotateCcw,
  Tag,
  Trash2,
  X,
} from "lucide-react";
import { api, PreferenceProfileSummary } from "@/lib/api";

interface PreferenceProfileModalProps {
  open: boolean;
  onClose: () => void;
  onSelectSku?: (listingId: number) => void;
  onResetComplete?: () => void;
}

const EVENT_LABELS: Record<string, string> = {
  view_detail: "Vista de ficha",
  dwell_detail: "Lectura detenida",
  tab_switch: "Cambio de pestaña",
  live_verify: "Verificación en vivo",
  external_click: "Clic en portal",
  chat_ask: "Consulta al asistente",
  chat_pin: "SKU fijado en chat",
  image_fetch: "Búsqueda de foto",
  search_filter: "Filtro / búsqueda",
};

export function PreferenceProfileModal({
  open,
  onClose,
  onSelectSku,
  onResetComplete,
}: PreferenceProfileModalProps) {
  const backdropRef = useRef<HTMLDivElement>(null);
  const [profile, setProfile] = useState<PreferenceProfileSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [resetting, setResetting] = useState(false);

  useEffect(() => {
    if (backdropRef.current) backdropRef.current.inert = !open;
    if (!open) return;
    setLoading(true);
    api
      .getPreferenceProfile()
      .then((res) => setProfile(res))
      .catch(() => null)
      .finally(() => setLoading(false));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  async function handleReset() {
    if (resetting) return;
    setResetting(true);
    try {
      await api.resetPreferenceProfile();
      const fresh = await api.getPreferenceProfile();
      setProfile(fresh);
      onResetComplete?.();
    } finally {
      setResetting(false);
    }
  }

  return (
    <div
      ref={backdropRef}
      data-open={open}
      aria-hidden={!open}
      onClick={onClose}
      className="overlay-backdrop fixed inset-0 z-50 flex items-center justify-center bg-[#141815]/35 p-3 sm:p-5"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Perfil de preferencias aprendido"
        onClick={(e) => e.stopPropagation()}
        className="modal-panel flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
      >
        <div className="flex items-start justify-between gap-4 border-b border-[var(--border-subtle)] px-5 py-4">
          <div className="min-w-0">
            <div className="inline-flex items-center gap-1.5 rounded border border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--hub-lima-ink)]">
              <BrainCircuit className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Aprendizaje implícito · Decaimiento exponencial (14 días) + log1p</span>
            </div>
            <h2 className="mt-2 text-lg font-bold text-[var(--ink-primary)]">
              Preferencias aprendidas del usuario
            </h2>
            <p className="mt-0.5 text-xs text-[var(--ink-secondary)]">
              Aprende automáticamente de tus aperturas de ficha, tiempo de lectura, verificaciones en vivo y búsquedas, sin alterar el Deal Score objetivo.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar perfil de preferencias"
            className="btn-tactile shrink-0 rounded-md border border-[var(--border-subtle)] p-1.5 text-[var(--ink-muted)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {loading && !profile ? (
            <div className="py-12 text-center text-sm text-[var(--ink-muted)]">
              Cargando modelo de preferencias...
            </div>
          ) : profile ? (
            <>
              {/* Confidence & Overview Strip */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] p-3">
                  <div className="text-[11px] text-[var(--ink-muted)]">Madurez del perfil</div>
                  <div className="mt-0.5 font-mono text-xl font-bold tabular-nums text-[var(--ink-primary)]">
                    {profile.confidence_pct}%
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-surface)]">
                    <div
                      className="h-full rounded-full bg-[var(--hub-lima)] transition-all duration-300"
                      style={{ width: `${profile.confidence_pct}%` }}
                    />
                  </div>
                </div>

                <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] p-3">
                  <div className="text-[11px] text-[var(--ink-muted)]">Señales registradas</div>
                  <div className="mt-0.5 font-mono text-xl font-bold tabular-nums text-[var(--ink-primary)]">
                    {profile.total_events}
                  </div>
                  <div className="mt-1 text-[11px] text-[var(--ink-muted)]">
                    Peso activo decaído: {profile.effective_interactions}
                  </div>
                </div>

                <div
                  className={`rounded-lg border p-3 ${
                    profile.preferred_hub === "AREQUIPA"
                      ? "border-[var(--hub-aqp-border)] bg-[var(--hub-aqp-soft)] text-[var(--hub-aqp-ink)]"
                      : profile.preferred_hub === "LIMA"
                        ? "border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] text-[var(--hub-lima-ink)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-secondary)]"
                  }`}
                >
                  <div className="flex items-center gap-1 text-[11px]">
                    <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Hub preferido detectado</span>
                  </div>
                  <div className="mt-0.5 font-mono text-lg font-bold">
                    {profile.preferred_hub || "Sin definir aún"}
                  </div>
                  <div className="mt-1 text-[11px] opacity-85">
                    Basado en almacenes consultados
                  </div>
                </div>
              </div>

              {profile.total_events === 0 ? (
                <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)]/60 p-6 text-center text-xs text-[var(--ink-secondary)]">
                  Aún no hay interacciones registradas. Abre algunas fichas, filtra por tus categorías o verifica stock en vivo y aquí verás cómo aprende tus prioridades.
                </div>
              ) : (
                <>
                  {/* Learned Feature Breakdown */}
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2">
                      <div className="flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-primary)]">
                        <Cpu className="h-3.5 w-3.5 text-[var(--emerald-signal)]" aria-hidden="true" />
                        <span>Categorías favoritas</span>
                      </div>
                      {profile.top_categories.map((cat) => (
                        <div key={cat.name} className="space-y-1">
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="truncate font-medium text-[var(--ink-secondary)]">
                              {cat.name}
                            </span>
                            <span className="ml-2 font-mono tabular-nums text-[var(--ink-muted)]">
                              {cat.weight} pts
                            </span>
                          </div>
                          <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-well)]">
                            <div
                              className="h-full rounded-full bg-[var(--emerald-signal)]"
                              style={{ width: `${cat.share_pct}%` }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-3">
                      <div>
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-primary)]">
                          <Tag className="h-3.5 w-3.5 text-[var(--hub-lima)]" aria-hidden="true" />
                          <span>Marcas y specs técnicas</span>
                        </div>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {profile.top_brands.map((b) => (
                            <span
                              key={b.name}
                              className="rounded border border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--hub-lima-ink)]"
                            >
                              {b.name} ({b.weight})
                            </span>
                          ))}
                          {profile.top_keywords.map((k) => (
                            <span
                              key={k.name}
                              className="rounded border border-[var(--hub-other-border)] bg-[var(--hub-other-soft)] px-2 py-0.5 font-mono text-[11px] font-medium text-[var(--hub-other-ink)]"
                            >
                              {k.name}
                            </span>
                          ))}
                        </div>
                      </div>

                      {profile.top_price_bands.length > 0 && (
                        <div className="border-t border-[var(--border-subtle)] pt-2.5">
                          <div className="text-[11px] font-semibold text-[var(--ink-muted)]">
                            Rango de precio habitual
                          </div>
                          <div className="mt-1 flex flex-wrap gap-1.5">
                            {profile.top_price_bands.map((pb) => (
                              <span
                                key={pb.name}
                                className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2 py-0.5 text-[11px] text-[var(--ink-primary)]"
                              >
                                {pb.name}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Most Watched Products */}
                  {profile.top_watched_products.length > 0 && (
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
                      <div className="mb-2 text-xs font-semibold text-[var(--ink-primary)]">
                        Productos con mayor interés registrado
                      </div>
                      <div className="divide-y divide-[var(--border-subtle)]">
                        {profile.top_watched_products.map((p) => (
                          <div
                            key={p.listing_id}
                            className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
                          >
                            <button
                              type="button"
                              onClick={() => {
                                onClose();
                                onSelectSku?.(p.listing_id);
                              }}
                              className="min-w-0 flex-1 truncate text-left font-medium text-[var(--ink-primary)] hover:text-[var(--hub-aqp-ink)]"
                            >
                              {p.title}
                            </button>
                            <div className="flex items-center gap-3 font-mono text-[11px] tabular-nums text-[var(--ink-muted)]">
                              <span>{p.view_count} vistas</span>
                              {p.live_verify_count > 0 && (
                                <span className="text-[var(--emerald-signal)]">
                                  {p.live_verify_count} live
                                </span>
                              )}
                              <span>{Math.round(p.total_dwell_seconds)}s</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Recent Events Ledger */}
                  {profile.recent_events.length > 0 && (
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)]/50 p-3">
                      <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                        <Activity className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Últimas trazas registradas</span>
                      </div>
                      <div className="space-y-1 text-[11px]">
                        {profile.recent_events.slice(0, 5).map((ev) => (
                          <div
                            key={ev.id}
                            className="flex items-center justify-between gap-2 text-[var(--ink-secondary)]"
                          >
                            <span className="truncate">
                              <strong>{EVENT_LABELS[ev.event_type] || ev.event_type}</strong>
                              {ev.dist_sku ? ` · ${ev.dist_sku}` : ""}
                              {ev.dwell_seconds > 0 ? ` (${Math.round(ev.dwell_seconds)}s)` : ""}
                            </span>
                            <span className="shrink-0 font-mono text-[10px] text-[var(--ink-muted)]">
                              +{ev.weight} pts
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </>
          ) : null}
        </div>

        <div className="flex items-center justify-between border-t border-[var(--border-subtle)] bg-[var(--bg-well)] px-5 py-3">
          <button
            type="button"
            disabled={resetting || !profile || profile.total_events === 0}
            onClick={() => void handleReset()}
            className="btn-tactile inline-flex items-center gap-1.5 rounded-md border border-[var(--danger-border)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--danger-signal)] hover:bg-[var(--danger-soft)] disabled:opacity-40"
          >
            {resetting ? (
              <RotateCcw className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>Reiniciar perfil aprendido</span>
          </button>

          <button
            type="button"
            onClick={onClose}
            className="btn-tactile rounded-md bg-[var(--ink-primary)] px-4 py-1.5 text-xs font-medium text-white hover:bg-[#262d28]"
          >
            Cerrar
          </button>
        </div>
      </div>
    </div>
  );
}
