"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  BarChart3,
  CheckCircle2,
  ChevronDown,
  ExternalLink,
  ImagePlus,
  Layers,
  MessageSquareText,
  Package,
  RefreshCw,
  Tag,
  TrendingDown,
  Truck,
  Warehouse,
  X,
} from "lucide-react";
import { api, DealItem, HistoryPoint, PriceSummary, StockSummary } from "@/lib/api";
import { ScoreBadge } from "@/components/ScoreBadge";
import { PriceHistoryChart } from "@/components/PriceHistoryChart";
import { StockHistoryChart } from "@/components/StockHistoryChart";
import { useWorkspace } from "@/components/AssistantDrawer";

interface ProductDetailModalProps {
  listingId: number | null;
  onClose: () => void;
  onUpdated?: () => void;
}

type ModalTab = "summary" | "warehouses" | "history";

const SCORE_METRICS = [
  { key: "discount_pts", label: "Descuento / caída hist.", max: 40 },
  { key: "arbitrage_pts", label: "Ventaja mayoristas", max: 20 },
  { key: "promo_pts", label: "Promo unitaria activa", max: 15 },
  { key: "logistics_pts", label: "Disponibilidad AQP / Lima", max: 15 },
  { key: "category_pts", label: "Prioridad RAM / GPU / Core", max: 10 },
] as const;

const PROMO_TYPE_LABELS: Record<string, string> = {
  UNIT_DISCOUNT: "Descuento por unidad",
  GIFT_INCLUDED: "Regalo incluido",
  VOLUME_TIER: "Escala por volumen",
  BUNDLE_COMBO: "Combo / paquete",
};

function classifyWarehouseEta(name: string): { hub: string; eta: string; tone: "aqp" | "lima" | "other" } {
  const upper = name.toUpperCase();
  if (upper.includes("AREQUIPA")) {
    return { hub: "Arequipa", eta: "Retiro inmediato / <3h", tone: "aqp" };
  }
  if (upper.includes("LIMA")) {
    return { hub: "Lima", eta: "Tránsito terrestre 36–48h", tone: "lima" };
  }
  return { hub: "Provincia", eta: "Sede regional 48–72h", tone: "other" };
}

export function ProductDetailModal({
  listingId,
  onClose,
  onUpdated,
}: ProductDetailModalProps) {
  const { askAboutSku } = useWorkspace();
  const [renderedId, setRenderedId] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<ModalTab>("summary");
  const [loading, setLoading] = useState(false);
  const [refreshingLive, setRefreshingLive] = useState(false);
  const [fetchingImage, setFetchingImage] = useState(false);
  const [liveResult, setLiveResult] = useState<string | null>(null);
  const [scoreBreakdownOpen, setScoreBreakdownOpen] = useState(false);
  const [data, setData] = useState<{
    item: DealItem;
    history: HistoryPoint[];
    stock_summary?: StockSummary;
    price_summary?: PriceSummary;
    cross_distributor_matches: DealItem[];
  } | null>(null);

  const open = listingId !== null;
  const backdropRef = useRef<HTMLDivElement>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);
  const openedAtRef = useRef<number | null>(null);
  const trackedViewIdRef = useRef<number | null>(null);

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

  function flushDwellMetric() {
    if (renderedId && openedAtRef.current !== null) {
      const dwellSec = (Date.now() - openedAtRef.current) / 1000;
      openedAtRef.current = null;
      if (dwellSec >= 3) {
        void api
          .trackInteraction(
            {
              event_type: "dwell_detail",
              listing_id: renderedId,
              dwell_seconds: Math.round(dwellSec * 10) / 10,
              surface: "modal",
            },
            true
          )
          .then(() => {
            window.dispatchEvent(new CustomEvent("argos:preference-updated"));
          });
      }
    }
  }

  function handleSafeClose() {
    flushDwellMetric();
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
      setActiveTab("summary");
      setScoreBreakdownOpen(false);
    } else {
      trackedViewIdRef.current = null;
    }
  }, [listingId]);

  useEffect(() => {
    if (!renderedId || !open) return;
    setLoading(true);
    setLiveResult(null);
    openedAtRef.current = Date.now();
    api
      .getListingDetail(renderedId)
      .then((res) => {
        setData(res);
        if (trackedViewIdRef.current !== renderedId) {
          trackedViewIdRef.current = renderedId;
          void api
            .trackInteraction({
              event_type: "view_detail",
              listing_id: renderedId,
              surface: "modal",
            })
            .then(() => {
              window.dispatchEvent(new CustomEvent("argos:preference-updated"));
            });
        }
      })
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  async function handleLiveCheck() {
    if (!renderedId || refreshingLive) return;
    setRefreshingLive(true);
    setLiveResult(null);
    try {
      await api.refreshLiveSku(renderedId);
      void api
        .trackInteraction({
          event_type: "live_verify",
          listing_id: renderedId,
          surface: "modal",
        })
        .then(() => window.dispatchEvent(new CustomEvent("argos:preference-updated")));
      const updated = await api.getListingDetail(renderedId);
      setData(updated);
      setLiveResult("Precio y stock verificados en vivo y guardados en el histórico.");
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
        void api
          .trackInteraction({
            event_type: "image_fetch",
            listing_id: renderedId,
            surface: "modal",
          })
          .then(() => window.dispatchEvent(new CustomEvent("argos:preference-updated")));
        const updated = await api.getListingDetail(renderedId);
        setData(updated);
        setLiveResult(
          `Foto recuperada (${res.source_type === "web_search" ? "búsqueda web" : "mayorista"}) y guardada localmente.`
        );
        onUpdated?.();
      } else {
        setLiveResult(
          res.error_message || "No se encontró imagen válida para este modelo."
        );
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
  const discountUsd =
    item &&
    item.price_regular !== null &&
    item.effective_price !== null &&
    item.price_regular > item.effective_price
      ? item.price_regular - item.effective_price
      : 0;
  const discountPct =
    discountUsd > 0 && item?.price_regular
      ? Math.round((discountUsd / item.price_regular) * 100)
      : 0;

  const totalStock = Math.max(0, item?.stock_total ?? 0);
  const aqpPct = totalStock > 0 ? Math.round(((item?.stock_arequipa ?? 0) / totalStock) * 100) : 0;
  const limaPct = totalStock > 0 ? Math.round(((item?.stock_lima ?? 0) / totalStock) * 100) : 0;
  const otherPct = Math.max(0, 100 - aqpPct - limaPct);

  return (
    <div
      ref={backdropRef}
      data-open={open}
      aria-hidden={!open}
      onClick={handleSafeClose}
      className="overlay-backdrop fixed inset-0 z-40 flex items-center justify-center bg-[#141815]/35 p-3 sm:p-5"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={item ? `Detalle de ${item.title}` : "Detalle de producto"}
        onClick={(e) => e.stopPropagation()}
        className="modal-panel flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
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
              {item?.is_high_priority && (
                <span className="rounded border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-2 py-0.5 font-semibold text-[var(--emerald-signal)]">
                  RAM / GPU Alta Prioridad
                </span>
              )}
              {item && <ScoreBadge score={item.deal_score} />}
              {item && (item.preference_score ?? 0) >= 25 && (
                <span
                  title={(item.preference_reasons || []).join(" · ") || "Coincide con tus búsquedas recientes"}
                  className="rounded border border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] px-2 py-0.5 font-mono font-semibold text-[var(--hub-lima-ink)]"
                >
                  Afinidad {item.preference_score}%
                </span>
              )}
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

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-5 py-5">
          {loading && !item ? (
            <div className="py-16 text-center text-sm text-[var(--ink-muted)]">
              Consultando ficha técnica, trazabilidad de stock e histórico en PostgreSQL...
            </div>
          ) : item ? (
            <div className="grid grid-cols-1 gap-5 md:grid-cols-12 items-start">
              {/* LEFT COLUMN: Fixed Studio Image + Core Metadata + Direct Actions */}
              <div className="md:col-span-5 space-y-3">
                <div className="rounded-lg border border-[var(--border-subtle)] bg-white p-4">
                  <div className="flex min-h-[200px] sm:min-h-[230px] items-center justify-center overflow-hidden">
                    {displayImage ? (
                      <img
                        src={displayImage}
                        alt={item.title}
                        className="max-h-56 w-full object-contain transition-transform duration-300 hover:scale-[1.03]"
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
                      className="btn-tactile inline-flex shrink-0 items-center gap-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-[11px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)] disabled:opacity-50"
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

                {/* Quick Hardware Facts */}
                <div className="grid grid-cols-3 gap-2">
                  <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-2">
                    <div className="text-[10px] uppercase tracking-wide text-[var(--ink-muted)]">
                      Estado
                    </div>
                    <div className="mt-0.5 truncate text-xs font-semibold text-[var(--ink-primary)]">
                      {item.condition_name?.replace("(NV) ", "") || "Nuevo"}
                    </div>
                  </div>
                  <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-2">
                    <div className="text-[10px] uppercase tracking-wide text-[var(--ink-muted)]">
                      Garantía
                    </div>
                    <div className="mt-0.5 truncate text-xs font-semibold text-[var(--ink-primary)]">
                      {item.warranty || "Consultar"}
                    </div>
                  </div>
                  <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-2">
                    <div className="text-[10px] uppercase tracking-wide text-[var(--ink-muted)]">
                      Capturas
                    </div>
                    <div className="mt-0.5 font-mono text-xs font-semibold tabular-nums text-[var(--ink-primary)]">
                      {data?.history?.length ?? 1} pts
                    </div>
                  </div>
                </div>

                {item.description_small && (
                  <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)]/70 px-3.5 py-2.5 text-xs leading-relaxed text-[var(--ink-secondary)]">
                    <span className="font-semibold text-[var(--ink-primary)]">
                      Especificaciones:{" "}
                    </span>
                    {item.description_small}
                  </div>
                )}

                {/* Direct Action Buttons */}
                <div className="space-y-2 pt-0.5">
                  <button
                    type="button"
                    disabled={refreshingLive}
                    onClick={() => void handleLiveCheck()}
                    className="btn-tactile flex w-full items-center justify-center gap-1.5 rounded-md bg-[var(--ink-primary)] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#262d28] disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${refreshingLive ? "animate-spin" : ""}`}
                      aria-hidden="true"
                    />
                    <span>
                      {refreshingLive
                        ? "Consultando API en vivo..."
                        : "Verificar precio y stock hoy (en vivo)"}
                    </span>
                  </button>

                  <div className="grid grid-cols-2 gap-2">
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
                      className="btn-tactile inline-flex items-center justify-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-hover)]"
                    >
                      <MessageSquareText className="h-3.5 w-3.5 text-[var(--emerald-signal)]" aria-hidden="true" />
                      <span>Consultar IA</span>
                    </button>

                    {item.url ? (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                        onClick={() => {
                          void api
                            .trackInteraction({
                              event_type: "external_click",
                              listing_id: item.id,
                              surface: "modal",
                            })
                            .then(() => window.dispatchEvent(new CustomEvent("argos:preference-updated")));
                        }}
                        className="btn-tactile inline-flex items-center justify-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-hover)]"
                      >
                        <span>Abrir ficha</span>
                        <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                      </a>
                    ) : (
                      <div />
                    )}
                  </div>
                </div>
              </div>

              {/* RIGHT COLUMN: Stitch Modal V1 3-Tab Analysis Workspace */}
              <div className="md:col-span-7 space-y-4">
                {liveResult && (
                  <div className="flex items-center gap-2 rounded-lg border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-3.5 py-2.5 text-xs text-[var(--emerald-signal)]">
                    <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{liveResult}</span>
                  </div>
                )}

                {/* Internal Navigation Tabs */}
                <div
                  role="tablist"
                  aria-label="Secciones de análisis del producto"
                  className="flex flex-wrap items-center gap-1.5 border-b border-[var(--border-subtle)] pb-2.5"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "summary"}
                    onClick={() => setActiveTab("summary")}
                    className={`btn-tactile inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                      activeTab === "summary"
                        ? "bg-[var(--ink-primary)] text-white"
                        : "border border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                    }`}
                  >
                    <Layers className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Resumen y precios</span>
                  </button>

                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "warehouses"}
                    onClick={() => {
                      setActiveTab("warehouses");
                      if (item) {
                        void api.trackInteraction({
                          event_type: "tab_switch",
                          listing_id: item.id,
                          surface: "modal",
                          metadata: { tab: "warehouses" },
                        });
                      }
                    }}
                    className={`btn-tactile inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                      activeTab === "warehouses"
                        ? "bg-[var(--ink-primary)] text-white"
                        : "border border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                    }`}
                  >
                    <Warehouse className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Almacenes ({item.stock_total} u.)</span>
                  </button>

                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "history"}
                    onClick={() => {
                      setActiveTab("history");
                      if (item) {
                        void api.trackInteraction({
                          event_type: "tab_switch",
                          listing_id: item.id,
                          surface: "modal",
                          metadata: { tab: "history" },
                        });
                      }
                    }}
                    className={`btn-tactile inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                      activeTab === "history"
                        ? "bg-[var(--ink-primary)] text-white"
                        : "border border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                    }`}
                  >
                    <BarChart3 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Histórico Precio &amp; Stock</span>
                  </button>
                </div>

                {/* TAB 1: Resumen y precios */}
                {activeTab === "summary" && (
                  <div key="tab-summary" className="animate-tab-in space-y-3.5">
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] p-4">
                      <div className="flex flex-wrap items-start justify-between gap-4">
                        <div>
                          <div className="text-[11px] font-medium uppercase tracking-wide text-[var(--ink-muted)]">
                            Precio efectivo mayorista (+IGV)
                          </div>
                          <div className="mt-0.5 flex flex-wrap items-baseline gap-2.5">
                            <span className="font-mono text-3xl font-bold tabular-nums text-[var(--ink-primary)]">
                              {item.effective_price !== null
                                ? `$${item.effective_price.toFixed(2)}`
                                : "Sin precio"}
                            </span>
                            {discountPct > 0 && item.price_regular !== null && (
                              <span className="font-mono text-base tabular-nums text-[var(--ink-muted)] line-through">
                                ${item.price_regular.toFixed(2)}
                              </span>
                            )}
                            {discountPct > 0 && (
                              <span className="inline-flex items-center gap-1 rounded border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-2 py-0.5 font-mono text-xs font-bold tabular-nums text-[var(--emerald-signal)]">
                                <TrendingDown className="h-3 w-3" aria-hidden="true" />
                                -{discountPct}%
                              </span>
                            )}
                          </div>
                        </div>

                        {discountUsd > 0 && (
                          <div className="rounded-md border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-3 py-2 text-right">
                            <div className="text-[10px] font-medium uppercase text-[var(--emerald-signal)]">
                              Ahorro neto / unid.
                            </div>
                            <div className="font-mono text-base font-bold tabular-nums text-[var(--emerald-signal)]">
                              -${discountUsd.toFixed(2)} USD
                            </div>
                          </div>
                        )}
                      </div>

                      {item.fx_rate_pen && item.effective_price !== null && (
                        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2.5 text-xs">
                          <span className="text-[var(--ink-muted)]">
                            Referencia en Soles (TC {item.fx_rate_pen.toFixed(2)})
                          </span>
                          <span className="font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                            S/ {(item.effective_price * item.fx_rate_pen).toFixed(2)}
                            {discountUsd > 0
                              ? ` · Ahorras S/ ${(discountUsd * item.fx_rate_pen).toFixed(2)}`
                              : ""}
                          </span>
                        </div>
                      )}
                    </div>

                    {/* Promo Box */}
                    {item.promo_type && (
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-4 py-3 text-xs text-[var(--emerald-signal)]">
                        <div className="flex items-start gap-2 font-medium">
                          <Tag className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                          <span>
                            {PROMO_TYPE_LABELS[item.promo_type] || item.promo_type}
                            {item.promo_text ? `: ${item.promo_text}` : ""}
                          </span>
                        </div>
                        <span className="rounded border border-[var(--emerald-border)] bg-white/80 px-2 py-0.5 font-mono font-semibold tabular-nums">
                          Compra mín: {item.promo_min_qty} unid.
                        </span>
                      </div>
                    )}

                    {/* Hub Logistics Snapshot */}
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                          Disponibilidad por hub
                        </span>
                        <button
                          type="button"
                          onClick={() => setActiveTab("warehouses")}
                          className="text-xs font-medium text-[var(--emerald-signal)] hover:underline"
                        >
                          Ver desglose de sedes →
                        </button>
                      </div>

                      <div className="mt-3 grid grid-cols-3 gap-2.5">
                        <div className="rounded-md border border-[var(--hub-aqp-border)] bg-[var(--hub-aqp-soft)] p-2.5">
                          <div className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--hub-aqp-ink)]">
                            <span className="inline-block h-2 w-2 rounded-full bg-[var(--hub-aqp)] animate-live-dot" />
                            <span>Arequipa</span>
                          </div>
                          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-[var(--hub-aqp-ink)]">
                            {item.stock_arequipa} u.
                          </div>
                        </div>

                        <div className="rounded-md border border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] p-2.5">
                          <div className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--hub-lima-ink)]">
                            <span className="inline-block h-2 w-2 rounded-full bg-[var(--hub-lima)]" />
                            <span>Lima central</span>
                          </div>
                          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-[var(--hub-lima-ink)]">
                            {item.stock_lima} u.
                          </div>
                        </div>

                        <div className="rounded-md border border-[var(--hub-other-border)] bg-[var(--hub-other-soft)] p-2.5">
                          <div className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--hub-other-ink)]">
                            <span className="inline-block h-2 w-2 rounded-full bg-[var(--hub-other)]" />
                            <span>Otras sedes</span>
                          </div>
                          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-[var(--hub-other-ink)]">
                            {item.stock_other} u.
                          </div>
                        </div>
                      </div>
                    </div>

                    {/* Score Breakdown Accordion */}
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
                          <span>Desc {item.score_breakdown?.discount_pts ?? 0}/40</span>
                          <span>Comp {item.score_breakdown?.arbitrage_pts ?? 0}/20</span>
                          <span>Promo {item.score_breakdown?.promo_pts ?? 0}/15</span>
                          <span>Log {item.score_breakdown?.logistics_pts ?? 0}/15</span>
                          <span>Cat {item.score_breakdown?.category_pts ?? 0}/10</span>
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
                  </div>
                )}

                {/* TAB 2: Almacenes e inventario */}
                {activeTab === "warehouses" && (
                  <div key="tab-warehouses" className="animate-tab-in space-y-3.5">
                    {/* Proportional Visual Stock Diagram */}
                    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-semibold text-[var(--ink-primary)]">
                          Distribución proporcional del inventario
                        </span>
                        <span className="font-mono font-bold tabular-nums text-[var(--ink-primary)]">
                          {item.stock_total} u. totales
                        </span>
                      </div>

                      <div className="flex h-3 w-full overflow-hidden rounded-full bg-[var(--bg-well)]">
                        {aqpPct > 0 && (
                          <div
                            style={{ width: `${aqpPct}%` }}
                            title={`Arequipa: ${item.stock_arequipa} u. (${aqpPct}%)`}
                            className="bg-[var(--hub-aqp)] transition-all duration-300"
                          />
                        )}
                        {limaPct > 0 && (
                          <div
                            style={{ width: `${limaPct}%` }}
                            title={`Lima: ${item.stock_lima} u. (${limaPct}%)`}
                            className="bg-[var(--hub-lima)] transition-all duration-300"
                          />
                        )}
                        {otherPct > 0 && (
                          <div
                            style={{ width: `${otherPct}%` }}
                            title={`Otras sedes: ${item.stock_other} u. (${otherPct}%)`}
                            className="bg-[var(--hub-other)] transition-all duration-300"
                          />
                        )}
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono tabular-nums">
                        <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-aqp-ink)]">
                          <span className="h-2 w-2 rounded-full bg-[var(--hub-aqp)]" />
                          Arequipa: {item.stock_arequipa} u. ({aqpPct}%)
                        </span>
                        <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-lima-ink)]">
                          <span className="h-2 w-2 rounded-full bg-[var(--hub-lima)]" />
                          Lima: {item.stock_lima} u. ({limaPct}%)
                        </span>
                        <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--hub-other-ink)]">
                          <span className="h-2 w-2 rounded-full bg-[var(--hub-other)]" />
                          Provincia: {item.stock_other} u. ({otherPct}%)
                        </span>
                      </div>
                    </div>

                    {/* Structured Warehouse Table */}
                    <div className="overflow-x-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
                      <table className="w-full text-left text-xs">
                        <thead className="border-b border-[var(--border-subtle)] bg-[var(--bg-well)] text-[11px] uppercase tracking-wide text-[var(--ink-muted)]">
                          <tr>
                            <th className="px-4 py-2.5 font-semibold">Almacén</th>
                            <th className="px-4 py-2.5 font-semibold">Hub</th>
                            <th className="px-4 py-2.5 font-semibold">Disponibilidad a Arequipa</th>
                            <th className="px-4 py-2.5 font-semibold text-right">Stock</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[var(--border-subtle)]">
                          {item.warehouses && item.warehouses.length > 0 ? (
                            item.warehouses.map((w, idx) => {
                              const meta = classifyWarehouseEta(w.almacen_name);
                              return (
                                <tr key={`${w.almacen_id}-${idx}`} className="hover:bg-[var(--bg-hover)]">
                                  <td className="px-4 py-2.5 font-medium text-[var(--ink-primary)]">
                                    {w.almacen_name}
                                  </td>
                                  <td className="px-4 py-2.5">
                                    <span
                                      className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                                        meta.tone === "aqp"
                                          ? "border border-[var(--hub-aqp-border)] bg-[var(--hub-aqp-soft)] text-[var(--hub-aqp-ink)]"
                                          : meta.tone === "lima"
                                            ? "border border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] text-[var(--hub-lima-ink)]"
                                            : "border border-[var(--hub-other-border)] bg-[var(--hub-other-soft)] text-[var(--hub-other-ink)]"
                                      }`}
                                    >
                                      {meta.hub}
                                    </span>
                                  </td>
                                  <td className="px-4 py-2.5 text-[var(--ink-muted)]">{meta.eta}</td>
                                  <td className="px-4 py-2.5 text-right font-mono font-bold tabular-nums text-[var(--ink-primary)]">
                                    {w.cantidad}
                                    {w.hay_mas ? "+" : ""} u.
                                  </td>
                                </tr>
                              );
                            })
                          ) : (
                            <tr>
                              <td colSpan={4} className="px-4 py-6 text-center text-[var(--ink-muted)]">
                                Sin unidades registradas en almacenes locales.
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>

                    {item.transit && item.transit.length > 0 && (
                      <div className="rounded-lg border border-[var(--amber-border)] bg-[var(--amber-soft)] px-4 py-3 text-xs text-[var(--amber-signal)] space-y-1.5">
                        <div className="font-semibold">Unidades en tránsito próximas a arribar:</div>
                        {item.transit.map((t, idx) => (
                          <div key={idx} className="flex items-center justify-between gap-2">
                            <span className="inline-flex items-center gap-1.5">
                              <Truck className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Fecha estimada {t.fecha_llegada_estimada}</span>
                            </span>
                            <span className="font-mono font-bold tabular-nums">+{t.disponible} u.</span>
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="flex justify-end">
                      <button
                        type="button"
                        onClick={() => setActiveTab("history")}
                        className="text-xs font-medium text-[var(--emerald-signal)] hover:underline"
                      >
                        Ver trazabilidad temporal de stock y precio →
                      </button>
                    </div>
                  </div>
                )}

                {/* TAB 3: Histórico Precio & Stock */}
                {activeTab === "history" && (
                  <div key="tab-history" className="animate-tab-in space-y-4">
                    <PriceHistoryChart
                      history={data?.history || []}
                      summary={data?.price_summary}
                    />

                    <StockHistoryChart
                      history={data?.history || []}
                      summary={data?.stock_summary}
                    />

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
                                    Stock: {m.stock_total} u.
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
                  </div>
                )}
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
