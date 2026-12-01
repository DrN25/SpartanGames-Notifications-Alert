"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  BrainCircuit,
  Cpu,
  MapPin,
  RotateCcw,
  Search,
  SlidersHorizontal,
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
  const [editMode, setEditMode] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  useEffect(() => {
    if (backdropRef.current) backdropRef.current.inert = !open;
    if (!open) {
      setEditMode(false);
      return;
    }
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

  async function refreshAfterMutation() {
    const fresh = await api.getPreferenceProfile();
    setProfile(fresh);
    onResetComplete?.();
    window.dispatchEvent(new CustomEvent("argos:preference-updated"));
  }

  async function handleReset() {
    if (resetting) return;
    setResetting(true);
    try {
      await api.resetPreferenceProfile();
      await refreshAfterMutation();
    } finally {
      setResetting(false);
    }
  }

  async function handleRunDelete(key: string, action: () => Promise<unknown>) {
    if (busyKey !== null) return;
    setBusyKey(key);
    try {
      await action();
      await refreshAfterMutation();
    } finally {
      setBusyKey(null);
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
                          <div className="flex items-center justify-between text-[11px] gap-2">
                            <span className="truncate font-medium text-[var(--ink-secondary)]">
                              {cat.name}
                            </span>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <span className="font-mono tabular-nums text-[var(--ink-muted)]">
                                {cat.weight} pts
                              </span>
                              {editMode && (
                                <button
                                  type="button"
                                  disabled={busyKey !== null}
                                  onClick={() =>
                                    void handleRunDelete(`cat:${cat.name}`, () =>
                                      api.deletePreferenceFeature("category", cat.name)
                                    )
                                  }
                                  aria-label={`Olvidar categoría ${cat.name}`}
                                  title="Quitar categoría del perfil"
                                  className="rounded p-0.5 text-[var(--danger-signal)] hover:bg-[var(--danger-soft)] disabled:opacity-40"
                                >
                                  <X className="h-3 w-3" aria-hidden="true" />
                                </button>
                              )}
                            </div>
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
                              className="inline-flex items-center gap-1 rounded border border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--hub-lima-ink)]"
                            >
                              <span>{b.name} ({b.weight})</span>
                              {editMode && (
                                <button
                                  type="button"
                                  disabled={busyKey !== null}
                                  onClick={() =>
                                    void handleRunDelete(`brand:${b.name}`, () =>
                                      api.deletePreferenceFeature("brand", b.name)
                                    )
                                  }
                                  aria-label={`Olvidar marca ${b.name}`}
                                  className="rounded-full p-0.5 hover:bg-black/10 disabled:opacity-40"
                                >
                                  <X className="h-2.5 w-2.5" aria-hidden="true" />
                                </button>
                              )}
                            </span>
                          ))}
                          {profile.top_keywords.map((k) => (
                            <span
                              key={k.name}
                              className="inline-flex items-center gap-1 rounded border border-[var(--hub-other-border)] bg-[var(--hub-other-soft)] px-2 py-0.5 font-mono text-[11px] font-medium text-[var(--hub-other-ink)]"
                            >
                              <span>{k.name}</span>
                              {editMode && (
                                <button
                                  type="button"
                                  disabled={busyKey !== null}
                                  onClick={() =>
                                    void handleRunDelete(`kw:${k.name}`, () =>
                                      api.deletePreferenceFeature("keyword", k.name)
                                    )
                                  }
                                  aria-label={`Olvidar etiqueta ${k.name}`}
                                  className="rounded-full p-0.5 hover:bg-black/10 disabled:opacity-40"
                                >
                                  <X className="h-2.5 w-2.5" aria-hidden="true" />
                                </button>
                              )}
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

                  {/* Recorded Search Queries with Selective Deletion */}
                  {profile.recent_searches && profile.recent_searches.length > 0 && (
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
                      <div className="mb-2 flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-primary)]">
                          <Search className="h-3.5 w-3.5 text-[var(--ink-muted)]" aria-hidden="true" />
                          <span>Lo que buscaste ({profile.recent_searches.length})</span>
                        </div>
                        {editMode && (
                          <button
                            type="button"
                            disabled={busyKey !== null}
                            onClick={() =>
                              void handleRunDelete("clear-searches", () => api.deleteSearchHistory())
                            }
                            className="btn-tactile inline-flex items-center gap-1 rounded border border-[var(--danger-border)] bg-[var(--danger-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--danger-signal)] hover:opacity-90 disabled:opacity-40"
                          >
                            <Trash2 className="h-3 w-3" aria-hidden="true" />
                            <span>Borrar todas mis búsquedas</span>
                          </button>
                        )}
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {profile.recent_searches.map((s) => (
                          <div
                            key={s.query}
                            className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-1 text-xs text-[var(--ink-primary)]"
                          >
                            <span className="font-medium">{s.query}</span>
                            {s.count > 1 && (
                              <span className="font-mono text-[10px] text-[var(--ink-muted)]">
                                ×{s.count}
                              </span>
                            )}
                            {editMode && (
                              <button
                                type="button"
                                disabled={busyKey !== null}
                                onClick={() =>
                                  void handleRunDelete(`sq:${s.query}`, () =>
                                    api.deleteSearchHistory(s.query)
                                  )
                                }
                                aria-label={`Eliminar búsqueda ${s.query}`}
                                title="Eliminar esta búsqueda"
                                className="rounded p-0.5 text-[var(--danger-signal)] hover:bg-[var(--danger-soft)] disabled:opacity-40"
                              >
                                <X className="h-3 w-3" aria-hidden="true" />
                              </button>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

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
                              {editMode && (
                                <button
                                  type="button"
                                  disabled={busyKey !== null}
                                  onClick={() =>
                                    void handleRunDelete(`prod:${p.listing_id}`, () =>
                                      api.deleteWatchedProduct(p.listing_id)
                                    )
                                  }
                                  aria-label={`Olvidar producto ${p.dist_sku}`}
                                  title="Eliminar historial de este producto"
                                  className="rounded p-0.5 text-[var(--danger-signal)] hover:bg-[var(--danger-soft)] disabled:opacity-40"
                                >
                                  <Trash2 className="h-3 w-3" aria-hidden="true" />
                                </button>
                              )}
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
                        {profile.recent_events.slice(0, 8).map((ev) => (
                          <div
                            key={ev.id}
                            className="flex items-center justify-between gap-2 text-[var(--ink-secondary)]"
                          >
                            <span className="truncate">
                              <strong>{EVENT_LABELS[ev.event_type] || ev.event_type}</strong>
                              {ev.query_text ? ` · "${ev.query_text}"` : ""}
                              {ev.dist_sku ? ` · ${ev.dist_sku}` : ""}
                              {ev.dwell_seconds > 0 ? ` (${Math.round(ev.dwell_seconds)}s)` : ""}
                            </span>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <span className="font-mono text-[10px] text-[var(--ink-muted)]">
                                +{ev.weight} pts
                              </span>
                              {editMode && (
                                <button
                                  type="button"
                                  disabled={busyKey !== null}
                                  onClick={() =>
                                    void handleRunDelete(`ev:${ev.id}`, () =>
                                      api.deletePreferenceEvent(ev.id)
                                    )
                                  }
                                  aria-label={`Eliminar evento ${ev.id}`}
                                  title="Eliminar esta señal"
                                  className="rounded p-0.5 text-[var(--danger-signal)] hover:bg-[var(--danger-soft)] disabled:opacity-40"
                                >
                                  <X className="h-3 w-3" aria-hidden="true" />
                                </button>
                              )}
                            </div>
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

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] bg-[var(--bg-well)] px-5 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!profile || profile.total_events === 0}
              onClick={() => setEditMode((prev) => !prev)}
              className={`btn-tactile inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium disabled:opacity-40 ${
                editMode
                  ? "border-[var(--ink-primary)] bg-[var(--ink-primary)] text-white"
                  : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{editMode ? "Ocultar edición" : "Gestionar búsquedas y trazas"}</span>
            </button>

            {editMode && (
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
                <span>Reiniciar todo el perfil</span>
              </button>
            )}
          </div>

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
