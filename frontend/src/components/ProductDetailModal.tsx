"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ExternalLink,
  ImagePlus,
  MessageSquareText,
  Package,
  RefreshCw,
  Tag,
  Truck,
  Warehouse,
  X,
} from "lucide-react";
import { api, DealItem, HistoryPoint } from "@/lib/api";
import { ScoreBadge } from "@/components/ScoreBadge";
import { PriceHistoryChart } from "@/components/PriceHistoryChart";
import { useWorkspace } from "@/components/AssistantDrawer";

interface ProductDetailModalProps {
  listingId: number | null;
  onClose: () => void;
  onUpdated?: () => void;
}

const SCORE_METRICS = [
  { key: "discount_pts", label: "Descuento / caída histórica", max: 45 },
  { key: "arbitrage_pts", label: "Ventaja entre mayoristas", max: 20 },
  { key: "promo_pts", label: "Promoción unitaria activa", max: 15 },
  { key: "logistics_pts", label: "Disponibilidad Arequipa / Lima", max: 15 },
  { key: "category_pts", label: "Prioridad de hardware", max: 5 },
] as const;

const PROMO_TYPE_LABELS: Record<string, string> = {
  UNIT_DISCOUNT: "Descuento por unidad",
  GIFT_INCLUDED: "Regalo incluido",
  VOLUME_TIER: "Escala por volumen",
  BUNDLE_COMBO: "Combo / paquete",
};

export function ProductDetailModal({
  listingId,
  onClose,
  onUpdated,
}: ProductDetailModalProps) {
  const { askAboutSku } = useWorkspace();
  const [renderedId, setRenderedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshingLive, setRefreshingLive] = useState(false);
  const [fetchingImage, setFetchingImage] = useState(false);
  const [liveResult, setLiveResult] = useState<string | null>(null);
  const [warehousesOpen, setWarehousesOpen] = useState(true);
  const [scoreBreakdownOpen, setScoreBreakdownOpen] = useState(false);
  const [data, setData] = useState<{
    item: DealItem;
    history: HistoryPoint[];
    cross_distributor_matches: DealItem[];
  } | null>(null);

  const open = listingId !== null;
  const backdropRef = useRef<HTMLDivElement>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (backdropRef.current) {
      backdropRef.current.inert = !open;
    }
    if (open) {
      prevFocusRef.current = document.activeElement as HTMLElement | null;
    } else if (
      prevFocusRef.current &&
      typeof prevFocusRef.current.focus === "function" &&
      document.contains(prevFocusRef.current)
    ) {
      prevFocusRef.current.focus();
      prevFocusRef.current = null;
    }
  }, [open]);

  function handleSafeClose() {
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
    if (listingId !== null) {
      setRenderedId(listingId);
    }
  }, [listingId]);

  useEffect(() => {
    if (!renderedId || !open) return;
    setLoading(true);
    setLiveResult(null);
    api
      .getListingDetail(renderedId)
      .then((res) => setData(res))
      .catch((err) => {
        setLiveResult(
          err instanceof Error ? err.message : "Error cargando detalle del SKU"
        );
      })
      .finally(() => setLoading(false));
  }, [renderedId, open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") handleSafeClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  async function handleLiveCheck() {
    if (!renderedId || refreshingLive) return;
    setRefreshingLive(true);
    setLiveResult(null);
    try {
      await api.refreshLiveSku(renderedId);
      const updated = await api.getListingDetail(renderedId);
      setData(updated);
      setLiveResult("Precio y stock verificados en vivo desde el mayorista.");
      onUpdated?.();
    } catch (err: unknown) {
      setLiveResult(
        err instanceof Error ? err.message : "Error verificando en vivo"
      );
    } finally {
      setRefreshingLive(false);
    }
  }

  async function handleFetchImage() {
    if (!renderedId || fetchingImage) return;
    setFetchingImage(true);
    setLiveResult(null);
    try {
      const res = await api.fetchSingleImage(renderedId, true);
      if (res.status === "cached") {
        const updated = await api.getListingDetail(renderedId);
        setData(updated);
        setLiveResult(`Foto recuperada (${res.source_type === "web_search" ? "búsqueda web" : "mayorista"}) y guardada localmente.`);
        onUpdated?.();
      } else {
        setLiveResult(res.error_message || "No se encontró imagen válida para este modelo.");
      }
    } catch (err: unknown) {
      setLiveResult(
        err instanceof Error ? err.message : "Error recuperando imagen del producto"
      );
    } finally {
      setFetchingImage(false);
    }
  }

  const item = data?.item;
  const displayImage = item?.local_image_url || item?.image_url || null;

  return (
    <div
      ref={backdropRef}
      data-open={open}
      aria-hidden={!open}
      onClick={handleSafeClose}
      className="overlay-backdrop fixed inset-0 z-40 flex items-center justify-center bg-[#141815]/30 p-3 sm:p-5"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={item ? `Detalle de ${item.title}` : "Detalle de producto"}
        onClick={(e) => e.stopPropagation()}
        className="modal-panel flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
      >
        {/* Top Modal Header */}
        <div className="flex items-start justify-between gap-4 border-b border-[var(--border-subtle)] px-5 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded border border-[var(--border-strong)] bg-[var(--bg-well)] px-2 py-0.5 font-mono font-semibold uppercase text-[var(--ink-primary)]">
                {item?.distributor || "SKU"}
              </span>
              {item?.brand && (
                <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 font-medium text-[var(--ink-secondary)]">
                  {item.brand}
                </span>
              )}
              {item && <ScoreBadge score={item.deal_score} />}
            </div>
            <h2 className="mt-2 text-base sm:text-lg font-bold leading-snug text-[var(--ink-primary)]">
              {item?.title || "Cargando ficha técnica..."}
            </h2>
            {item && (
              <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-xs text-[var(--ink-muted)]">
                <span>SKU: {item.dist_sku}</span>
                {item.mini_code && <span>Minicódigo: {item.mini_code}</span>}
                {item.part_number && <span>MPN: {item.part_number}</span>}
                {item.category_name && (
                  <span className="font-sans">
                    {item.category_name}
                    {item.subcategory_name ? ` / ${item.subcategory_name}` : ""}
                  </span>
                )}
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={handleSafeClose}
            aria-label="Cerrar detalle del producto"
            className="btn-tactile shrink-0 rounded-md border border-[var(--border-subtle)] p-1.5 text-[var(--ink-muted)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 overflow-y-auto px-5 py-5 space-y-4">
          {loading && !item ? (
            <div className="py-14 text-center text-sm text-[var(--ink-muted)]">
              Consultando ficha técnica e histórico en PostgreSQL...
            </div>
          ) : item ? (
            <>
              {/* Hero Two-Column Layout: Large Studio Image Left + Price/Logistics Right */}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-12 items-stretch">
                {/* Product Visual Showcase */}
                <div className="md:col-span-5 flex flex-col justify-between rounded-lg border border-[var(--border-subtle)] bg-white p-4">
                  <div className="flex flex-1 min-h-[190px] sm:min-h-[220px] items-center justify-center overflow-hidden">
                    {displayImage ? (
                      <img
                        src={displayImage}
                        alt={item.title}
                        className="max-h-52 sm:max-h-56 w-full object-contain"
                      />
                    ) : (
                      <div className="flex flex-col items-center gap-2 text-center text-xs text-[var(--ink-muted)]">
                        <Package className="h-12 w-12 opacity-60" aria-hidden="true" />
                        <span>Sin foto en caché local</span>
                      </div>
                    )}
                  </div>

                  <div className="mt-3 flex items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2.5 text-[11px] text-[var(--ink-muted)]">
                    <span className="truncate font-mono">
                      {item.local_image_url
                        ? item.image_source === "web_search"
                          ? "Caché local · Web"
                          : "Caché local · Mayorista"
                        : "Sin imagen guardada"}
                    </span>
                    <button
                      type="button"
                      disabled={fetchingImage}
                      onClick={() => void handleFetchImage()}
                      className="btn-tactile inline-flex shrink-0 items-center gap-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 py-1 text-[11px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)] disabled:opacity-50"
                    >
                      <ImagePlus
                        className={`h-3 w-3 text-[var(--emerald-signal)] ${fetchingImage ? "animate-pulse" : ""}`}
                        aria-hidden="true"
                      />
                      <span>
                        {fetchingImage
                          ? "Buscando..."
                          : item.local_image_url
                            ? "Actualizar foto"
                            : "Buscar foto"}
                      </span>
                    </button>
                  </div>
                </div>

                {/* Right Column: Pricing, Actions & Stock */}
                <div className="md:col-span-7 flex flex-col justify-between gap-3">
                  {/* Action & Summary Strip */}
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] p-4 space-y-3">
                    <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
                      <div>
                        <div className="text-[11px] font-medium uppercase tracking-wide text-[var(--ink-muted)]">
                          Precio efectivo
                        </div>
                        <div className="font-mono text-2xl font-bold tabular-nums text-[var(--ink-primary)]">
                          {item.effective_price !== null
                            ? `$${item.effective_price.toFixed(2)}`
                            : "Sin precio"}
                        </div>
                      </div>
                      {item.price_regular !== null &&
                        item.price_regular !== item.effective_price && (
                          <div>
                            <div className="text-[11px] font-medium uppercase tracking-wide text-[var(--ink-muted)]">
                              Precio regular
                            </div>
                            <div className="font-mono text-base tabular-nums text-[var(--ink-muted)] line-through">
                              ${item.price_regular.toFixed(2)}
                            </div>
                          </div>
                        )}
                      {item.fx_rate_pen && item.effective_price !== null && (
                        <div>
                          <div className="text-[11px] font-medium uppercase tracking-wide text-[var(--ink-muted)]">
                            Ref. soles (TC {item.fx_rate_pen.toFixed(2)})
                          </div>
                          <div className="font-mono text-base font-medium tabular-nums text-[var(--ink-secondary)]">
                            S/ {(item.effective_price * item.fx_rate_pen).toFixed(2)}
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          handleSafeClose();
                          askAboutSku({
                            listing_id: item.id,
                            dist_sku: item.dist_sku,
                            title: item.title,
                            effective_price: item.effective_price,
                            deal_score: item.deal_score,
                            stock_arequipa: item.stock_arequipa,
                            stock_lima: item.stock_lima,
                          });
                        }}
                        className="btn-tactile inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-hover)]"
                      >
                        <MessageSquareText className="h-3.5 w-3.5 text-[var(--emerald-signal)]" aria-hidden="true" />
                        <span>Consultar en asistente</span>
                      </button>

                      <button
                        type="button"
                        disabled={refreshingLive}
                        onClick={() => void handleLiveCheck()}
                        className="btn-tactile inline-flex items-center gap-1.5 rounded-md bg-[var(--ink-primary)] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#262d28] disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 ${refreshingLive ? "animate-spin" : ""}`}
                          aria-hidden="true"
                        />
                        <span>
                          {refreshingLive ? "Consultando API..." : "Verificar precio y stock hoy"}
                        </span>
                      </button>

                      {item.url && (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noreferrer"
                          className="btn-tactile inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-hover)]"
                        >
                          <span>Abrir ficha</span>
                          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                        </a>
                      )}
                    </div>
                  </div>

                  {/* Stock Summary & Accordion Warehouses */}
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 flex-1">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                        Disponibilidad logística
                      </h3>
                      <span className="font-mono text-xs font-semibold tabular-nums text-[var(--ink-primary)]">
                        Total: {item.stock_total} u.
                      </span>
                    </div>

                    <div className="mt-2.5 grid grid-cols-3 gap-2">
                      <div className="rounded-md border border-[var(--emerald-border)] bg-[var(--emerald-soft)] p-2.5">
                        <div className="text-[11px] font-medium text-[var(--emerald-signal)]">
                          Arequipa
                        </div>
                        <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-[var(--emerald-signal)]">
                          {item.stock_arequipa}
                        </div>
                      </div>
                      <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] p-2.5">
                        <div className="text-[11px] font-medium text-[var(--ink-secondary)]">
                          Lima
                        </div>
                        <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-[var(--ink-primary)]">
                          {item.stock_lima}
                        </div>
                      </div>
                      <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
                        <div className="text-[11px] font-medium text-[var(--ink-muted)]">
                          Otras sedes
                        </div>
                        <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-[var(--ink-secondary)]">
                          {item.stock_other}
                        </div>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => setWarehousesOpen((prev) => !prev)}
                      aria-expanded={warehousesOpen}
                      className="btn-tactile mt-3 flex w-full items-center justify-between rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-3 py-1.5 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                    >
                      <span className="inline-flex items-center gap-1.5">
                        <Warehouse className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Almacenes y tránsito ({item.warehouses?.length ?? 0})</span>
                      </span>
                      <ChevronDown
                        className={`h-3.5 w-3.5 transition-transform duration-200 ${
                          warehousesOpen ? "rotate-180" : ""
                        }`}
                        aria-hidden="true"
                      />
                    </button>

                    <div className="accordion-grid" data-open={warehousesOpen}>
                      <div className="accordion-inner">
                        <div className="mt-2 space-y-1 pt-1">
                          {item.warehouses && item.warehouses.length > 0 ? (
                            item.warehouses.map((w, idx) => (
                              <div
                                key={`${w.almacen_id}-${idx}`}
                                className="flex items-center justify-between border-b border-[var(--border-subtle)] py-1 text-xs last:border-0"
                              >
                                <span className="text-[var(--ink-secondary)]">
                                  {w.almacen_name}
                                </span>
                                <span className="font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                                  {w.cantidad}
                                  {w.hay_mas ? "+" : ""} u.
                                </span>
                              </div>
                            ))
                          ) : (
                            <div className="py-1.5 text-xs text-[var(--ink-muted)]">
                              Sin unidades en almacenes locales.
                            </div>
                          )}

                          {item.transit && item.transit.length > 0 && (
                            <div className="mt-2 rounded border border-[var(--amber-border)] bg-[var(--amber-soft)] px-2.5 py-1.5 text-xs text-[var(--amber-signal)]">
                              {item.transit.map((t, idx) => (
                                <div
                                  key={idx}
                                  className="flex items-center justify-between gap-2"
                                >
                                  <span className="inline-flex items-center gap-1">
                                    <Truck className="h-3 w-3" aria-hidden="true" />
                                    <span>Llegada estimada {t.fecha_llegada_estimada}</span>
                                  </span>
                                  <span className="font-mono font-semibold tabular-nums">
                                    +{t.disponible} u.
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {liveResult && (
                <div className="flex items-center gap-2 rounded-lg border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-3.5 py-2.5 text-xs text-[var(--emerald-signal)]">
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{liveResult}</span>
                </div>
              )}

              {/* Promo Notice */}
              {item.promo_type && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-4 py-2.5 text-xs text-[var(--emerald-signal)]">
                  <div className="flex items-center gap-2 font-medium">
                    <Tag className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>
                      {PROMO_TYPE_LABELS[item.promo_type] || item.promo_type}
                      {item.promo_text ? `: ${item.promo_text}` : ""}
                    </span>
                  </div>
                  <span className="font-mono font-semibold tabular-nums">
                    Compra mín: {item.promo_min_qty} unid.
                  </span>
                </div>
              )}

              {/* Compact Secondary Score Breakdown Accordion */}
              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-hidden">
                <button
                  type="button"
                  onClick={() => setScoreBreakdownOpen((prev) => !prev)}
                  aria-expanded={scoreBreakdownOpen}
                  className="flex w-full flex-wrap items-center justify-between gap-2 bg-[var(--bg-well)]/60 px-4 py-2.5 text-xs hover:bg-[var(--bg-well)] transition-colors"
                >
                  <span className="font-semibold text-[var(--ink-secondary)]">
                    Desglose de puntaje ({item.deal_score}/100)
                  </span>
                  <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] tabular-nums text-[var(--ink-muted)]">
                    <span>Desc {item.score_breakdown?.discount_pts ?? 0}/45</span>
                    <span>Comp {item.score_breakdown?.arbitrage_pts ?? 0}/20</span>
                    <span>Promo {item.score_breakdown?.promo_pts ?? 0}/15</span>
                    <span>Logística {item.score_breakdown?.logistics_pts ?? 0}/15</span>
                    <span>Cat {item.score_breakdown?.category_pts ?? 0}/5</span>
                    <ChevronDown
                      className={`h-3.5 w-3.5 transition-transform duration-200 ${
                        scoreBreakdownOpen ? "rotate-180" : ""
                      }`}
                      aria-hidden="true"
                    />
                  </div>
                </button>

                <div className="accordion-grid" data-open={scoreBreakdownOpen}>
                  <div className="accordion-inner">
                    <div className="grid grid-cols-1 gap-3 border-t border-[var(--border-subtle)] p-4 sm:grid-cols-2 lg:grid-cols-5">
                      {SCORE_METRICS.map(({ key, label, max }) => {
                        const val = Number(item.score_breakdown?.[key] ?? 0);
                        const pct = Math.min(100, Math.round((val / max) * 100));
                        return (
                          <div key={key} className="space-y-1">
                            <div className="flex items-center justify-between text-[11px]">
                              <span className="truncate text-[var(--ink-secondary)]" title={label}>
                                {label}
                              </span>
                              <span className="ml-1 shrink-0 font-mono font-medium tabular-nums text-[var(--ink-primary)]">
                                {val}/{max}
                              </span>
                            </div>
                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-well)]">
                              <div
                                className="h-full rounded-full bg-[var(--emerald-signal)]"
                                style={{ width: `${pct}%` }}
                              />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>

              {/* Price History Chart */}
              <PriceHistoryChart history={data?.history || []} />

              {/* Cross-distributor Matches */}
              {data?.cross_distributor_matches &&
                data.cross_distributor_matches.length > 0 && (
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                      Comparativa cruzada por MPN
                    </h3>
                    <div className="mt-2.5 divide-y divide-[var(--border-subtle)]">
                      {data.cross_distributor_matches.map((m) => (
                        <div
                          key={m.id}
                          className="flex flex-wrap items-center justify-between gap-3 py-2 text-xs"
                        >
                          <div>
                            <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1.5 py-0.5 font-mono uppercase text-[var(--ink-primary)]">
                              {m.distributor}
                            </span>
                            <span className="ml-2 font-mono text-[var(--ink-secondary)]">
                              {m.dist_sku}
                            </span>
                          </div>
                          <div className="flex items-center gap-4 font-mono tabular-nums">
                            <span className="text-[var(--ink-secondary)]">
                              Stock: {m.stock_total}
                            </span>
                            <span className="font-semibold text-[var(--ink-primary)]">
                              ${m.effective_price?.toFixed(2) ?? "S/D"}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

              {item.description_small && (
                <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] px-4 py-3 text-xs leading-relaxed text-[var(--ink-secondary)]">
                  <span className="font-semibold text-[var(--ink-primary)]">
                    Especificaciones:{" "}
                  </span>
                  {item.description_small}
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
