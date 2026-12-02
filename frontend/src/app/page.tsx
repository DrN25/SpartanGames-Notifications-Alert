"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowUpRight,
  BrainCircuit,
  Check,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Filter,
  ImagePlus,
  MessageSquareText,
  Package,
  PackageCheck,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Tag,
  TrendingDown,
} from "lucide-react";
import {
  api,
  DashboardStats,
  DealItem,
  ImageStatsResponse,
  PriceChangeSignal,
  SyncStatusResponse,
} from "@/lib/api";
import { ScoreBadge } from "@/components/ScoreBadge";
import { ProductDetailModal } from "@/components/ProductDetailModal";
import { StockDistributionBar } from "@/components/StockDistributionBar";
import { SyncConfirmModal } from "@/components/SyncConfirmModal";
import { PENDING_UI_ACTION_KEY, useWorkspace } from "@/components/AssistantDrawer";
import { useDebouncedSearch } from "@/lib/useDebouncedSearch";

const PAGE_SIZE = 20;

const SCORE_PRESETS = [
  { value: 0, label: "0+ Todas" },
  { value: 40, label: "40+ Activas" },
  { value: 60, label: "60+ Destacadas" },
];

const HUB_OPTIONS = [
  { value: "all", label: "Todo el país" },
  { value: "arequipa_lima", label: "Arequipa y Lima" },
  { value: "arequipa", label: "Solo Arequipa" },
  { value: "lima", label: "Solo Lima" },
];

const SORT_OPTIONS = [
  { value: "recommended", label: "Para ti (Puntaje + Perfil)" },
  { value: "deal_score", label: "Deal Score (Objetivo)" },
  { value: "preference", label: "Mayor afinidad aprendida" },
  { value: "stock_aqp", label: "Mayor stock Arequipa" },
  { value: "price_asc", label: "Menor precio USD" },
];

function cleanPromoCopy(raw: string | null | undefined): string {
  if (!raw) return "";
  return raw
    .replace(/\uFFFD|ï¿½/g, "·")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function formatLimaTimestamp(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  return dt.toLocaleString("es-PE", {
    timeZone: "America/Lima",
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function getPromoMeta(promoType: string | null | undefined, minQty: number) {
  switch (promoType) {
    case "UNIT_DISCOUNT":
      return {
        isActive: true,
        label: "Oferta unitaria (1+ u.)",
        badge: "bg-emerald-600 text-white",
        panel: "bg-gradient-to-b from-amber-50/90 via-yellow-50/60 to-orange-50/45 border-l-4 border-l-amber-400",
        cardBorder: "border-amber-200/90",
      };
    case "GIFT_INCLUDED":
      return {
        isActive: true,
        label: "Incluye regalo (1+ u.)",
        badge: "bg-amber-600 text-white",
        panel: "bg-gradient-to-b from-amber-50/95 via-yellow-50/70 to-orange-50/50 border-l-4 border-l-amber-500",
        cardBorder: "border-amber-300/80",
      };
    case "VOLUME_TIER":
      return {
        isActive: true,
        label: `Volumen (mín. ${minQty} u.)`,
        badge: "bg-orange-600 text-white",
        panel: "bg-gradient-to-b from-orange-50/85 to-amber-50/45 border-l-4 border-l-orange-500",
        cardBorder: "border-orange-200/90",
      };
    case "BUNDLE_COMBO":
      return {
        isActive: true,
        label: `Combo (${minQty}+ u.)`,
        badge: "bg-orange-700 text-white",
        panel: "bg-gradient-to-b from-orange-50/85 to-amber-50/45 border-l-4 border-l-orange-600",
        cardBorder: "border-orange-200/90",
      };
    case "PRICE_HIGHER_GIFT":
      return {
        isActive: true,
        label: "Regalo c/ sobrecosto",
        badge: "bg-amber-700 text-white",
        panel: "bg-gradient-to-b from-amber-50/95 to-yellow-50/60 border-l-4 border-l-amber-500",
        cardBorder: "border-amber-300/80",
      };
    default:
      return {
        isActive: false,
        label: "Sin promo activa",
        badge: "bg-[var(--bg-well)] text-[var(--ink-secondary)] border border-[var(--border-subtle)]",
        panel: "bg-[var(--bg-well)]/35",
        cardBorder: "border-[var(--border-subtle)]",
      };
  }
}

function OfferOriginBox({ item }: { item: DealItem }) {
  const promoMeta = getPromoMeta(item.promo_type, item.promo_min_qty);
  const promoCopy = cleanPromoCopy(item.promo_text);
  const distName = item.distributor.toUpperCase();
  const isUnitPromoApplied =
    (item.promo_type === "UNIT_DISCOUNT" || item.promo_type === "GIFT_INCLUDED") &&
    item.price_promo !== null &&
    item.price_regular !== null &&
    item.price_promo > 0 &&
    item.price_promo < item.price_regular;
  const isVolumeOrCombo =
    item.promo_type === "VOLUME_TIER" || item.promo_type === "BUNDLE_COMBO";
  const isHigherGift =
    item.promo_type === "PRICE_HIGHER_GIFT" &&
    item.price_promo !== null &&
    item.price_regular !== null &&
    item.price_promo >= item.price_regular;

  let priceOrigin = `Tarifa regular de catálogo (${distName})`;
  if (isUnitPromoApplied) {
    priceOrigin = `Precio promo unitario (${distName} · /api/catalogo)`;
  } else if (isHigherGift) {
    priceOrigin = `Mostrando tarifa regular 1 u. (${distName}); campaña suma obsequio por +$${(
      (item.price_promo as number) - (item.price_regular as number)
    ).toFixed(2)} USD`;
  } else if (isVolumeOrCombo) {
    priceOrigin = `Tarifa regular 1 u. (${distName}); promo exige ${item.promo_min_qty}+ u./combo`;
  } else if (item.promo_type === "GIFT_INCLUDED" && item.effective_price !== null) {
    priceOrigin = `Precio catálogo + obsequio incluido (${distName})`;
  }

  const syncedLabel = formatLimaTimestamp(item.synced_at);
  const histDropPct = Number(item.score_breakdown?.hist_drop_pct ?? 0);

  return (
    <div className={`flex h-full flex-col justify-between gap-2.5 p-3.5 ${promoMeta.panel}`}>
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-1.5">
          <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wide text-[var(--ink-secondary)]">
            <Tag className="h-3 w-3 text-amber-700" aria-hidden="true" />
            <span>Oferta / Promo</span>
          </span>
          <span
            className={`inline-flex items-center rounded px-2 py-0.5 text-[10px] font-bold tracking-tight ${promoMeta.badge}`}
          >
            {promoMeta.label}
          </span>
        </div>

        {promoCopy ? (
          <p
            title={promoCopy}
            className={`rounded-md border ${promoMeta.cardBorder} bg-white/95 px-2.5 py-2 text-[11px] font-medium leading-snug text-[var(--ink-primary)] line-clamp-3 shadow-xs`}
          >
            {promoCopy}
          </p>
        ) : (
          <p className="rounded-md border border-dashed border-[var(--border-strong)]/60 bg-white/60 px-2.5 py-2 text-[11px] leading-snug text-[var(--ink-muted)]">
            Producto sin campaña promocional vigente en este corte.
          </p>
        )}

        {isHigherGift && (
          <div className="rounded border border-amber-400/70 bg-white/90 px-2.5 py-1 font-mono text-[10px] font-semibold text-amber-900 tabular-nums">
            Precio c/ regalo: ${(item.price_promo as number).toFixed(2)} (+$
            {((item.price_promo as number) - (item.price_regular as number)).toFixed(2)} USD)
          </div>
        )}

        {isVolumeOrCombo &&
          item.price_promo !== null &&
          item.price_promo > 0 &&
          item.price_regular !== null &&
          item.price_promo < item.price_regular && (
            <div className="rounded border border-orange-400/60 bg-white/90 px-2.5 py-1 font-mono text-[10px] font-semibold text-orange-900 tabular-nums">
              Tarifa lote promo: ${item.price_promo.toFixed(2)} USD (desde {item.promo_min_qty} u.)
            </div>
          )}
      </div>

      <div className="space-y-1 border-t border-black/10 pt-2 text-[10px]">
        <div className="font-bold uppercase tracking-wide text-[var(--ink-muted)]">
          Origen del precio
        </div>
        <div className="leading-snug text-[var(--ink-secondary)]">
          {priceOrigin}
        </div>
        {histDropPct >= 1 && (
          <div className="font-mono font-semibold text-emerald-700 tabular-nums">
            -{histDropPct.toFixed(1)}% frente a mediana 30d
          </div>
        )}
        {item.competitor && item.competitor.effective_price !== null && (
          <div className="font-mono font-medium text-[var(--ink-secondary)] tabular-nums">
            Comp. {item.competitor.distributor.toUpperCase()}: $
            {item.competitor.effective_price.toFixed(2)} USD
          </div>
        )}
        {syncedLabel && (
          <div className="font-mono text-[var(--ink-muted)] tabular-nums">
            Corte: {syncedLabel} (Lima)
          </div>
        )}
      </div>
    </div>
  );
}

function MiniTrendSparkline({
  priceTrend,
  priceTrendDates,
  priceChange,
}: {
  priceTrend?: number[];
  priceTrendDates?: string[];
  priceChange?: PriceChangeSignal | null;
}) {
  const prices = priceTrend && priceTrend.length > 0 ? priceTrend : [];
  const status = priceChange?.status ?? "unchanged";
  const pointsCount = priceChange?.points_count ?? prices.length;
  const series =
    prices.length >= 2
      ? prices
      : prices.length === 1
        ? [prices[0], prices[0]]
        : [1, 1];

  const palette =
    status === "dropped"
      ? {
          box: "border-emerald-500 bg-emerald-50",
          title: "text-emerald-900",
          sub: "text-emerald-700",
          stroke: "#10b981",
          dot: "#047857",
        }
      : status === "increased"
        ? {
            box: "border-red-500 bg-red-50",
            title: "text-red-900",
            sub: "text-red-700",
            stroke: "#ef4444",
            dot: "#b91c1c",
          }
        : {
            box: "border-yellow-400 bg-yellow-50/95",
            title: "text-yellow-900",
            sub: "text-yellow-800",
            stroke: "#eab308",
            dot: "#ca8a04",
          };

  const w = 104;
  const h = 28;
  const pad = 4;
  const minVal = Math.min(...series);
  const maxVal = Math.max(...series);
  const spread = maxVal - minVal;

  const points = series.map((val, idx) => {
    const x = pad + (idx / (series.length - 1)) * (w - pad * 2);
    const y =
      spread > 0
        ? pad + (1 - (val - minVal) / spread) * (h - pad * 2)
        : h / 2;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  let headline = "Sin cambios";
  let subline = pointsCount >= 2 ? `${pointsCount} capturas · estable` : "Base inicial (1 captura)";

  if (status === "dropped" && priceChange) {
    const absUsd = Math.abs(priceChange.delta_usd);
    const absPct = Math.abs(priceChange.delta_pct);
    headline = `Bajó -$${absUsd.toFixed(2)} (-${absPct.toFixed(1)}%)`;
    subline = priceChange.ref_date_lima
      ? `vs ${priceChange.ref_date_lima} ($${(priceChange.ref_price ?? 0).toFixed(2)})`
      : "Más barato que antes";
  } else if (status === "increased" && priceChange) {
    headline = `Subió +$${priceChange.delta_usd.toFixed(2)} (+${priceChange.delta_pct.toFixed(1)}%)`;
    subline = priceChange.ref_date_lima
      ? `vs ${priceChange.ref_date_lima} ($${(priceChange.ref_price ?? 0).toFixed(2)})`
      : "Más caro que antes";
  }

  const tooltipText =
    prices.length >= 2 && priceTrendDates && priceTrendDates.length === prices.length
      ? `${priceTrendDates[0]}: $${prices[0].toFixed(2)} → ${priceTrendDates[priceTrendDates.length - 1]}: $${prices[prices.length - 1].toFixed(2)}`
      : headline;

  return (
    <div
      title={tooltipText}
      className={`flex items-center justify-between gap-2 rounded-md border px-2.5 py-2 ${palette.box}`}
    >
      <div className="min-w-0">
        <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
          Tendencia vs ant.
        </div>
        <div className={`truncate font-mono text-[11px] font-bold tabular-nums ${palette.title}`}>
          {headline}
        </div>
        <div className={`truncate font-mono text-[10px] tabular-nums ${palette.sub}`}>
          {subline}
        </div>
      </div>
      <svg
        width={w}
        height={h}
        viewBox={`0 0 ${w} ${h}`}
        className="shrink-0 overflow-visible"
        aria-hidden="true"
      >
        <polyline
          fill="none"
          stroke={palette.stroke}
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeLinejoin="round"
          points={points.join(" ")}
        />
        <circle
          cx={points[points.length - 1].split(",")[0]}
          cy={points[points.length - 1].split(",")[1]}
          r="3.2"
          fill={palette.dot}
        />
      </svg>
    </div>
  );
}

export default function OpportunitiesPage() {
  const { askAboutSku, refreshUnread } = useWorkspace();

  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [syncStatus, setSyncStatus] = useState<SyncStatusResponse | null>(null);
  const [imageStats, setImageStats] = useState<ImageStatsResponse | null>(null);
  const [enrichingImages, setEnrichingImages] = useState(false);
  const [deals, setDeals] = useState<DealItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [syncModalOpen, setSyncModalOpen] = useState(false);
  const [syncingMode, setSyncingMode] = useState<"live" | "cache" | null>(null);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(
    null
  );

  // Filters
  const resetOffset = useCallback(() => setOffset(0), []);
  const {
    input: qInput,
    setInput: setQInput,
    debounced: qDebounced,
    flushNow: flushSearchNow,
    isWaiting: searchWaiting,
  } = useDebouncedSearch(450, resetOffset);
  const [hub, setHub] = useState("all");
  const [minScore, setMinScore] = useState(0);
  const [tier, setTier] = useState("all");
  const [sortBy, setSortBy] = useState("recommended");
  const [priorityOnly, setPriorityOnly] = useState(false);
  const [unitOnly, setUnitOnly] = useState(false);
  const [inStockOnly, setInStockOnly] = useState(true);
  const [offset, setOffset] = useState(0);

  const [selectedListingId, setSelectedListingId] = useState<number | null>(null);
  const [profileConfidencePct, setProfileConfidencePct] = useState(0);
  const lastTrackedFilterRef = useRef<string>("");

  const loadMetadata = useCallback(async () => {
    try {
      const [s, sync, imgs] = await Promise.all([
        api.getStats(),
        api.getSyncStatus(),
        api.getImageStats(),
      ]);
      setStats(s);
      setSyncStatus(sync);
      setImageStats(imgs);
    } catch {
      // Errors surfaced by deals request
    }
  }, []);

  const loadDeals = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      try {
        const res = await api.getDeals(
          {
            q: qDebounced,
            hub,
            min_score: minScore,
            tier,
            sort_by: sortBy,
            priority_only: priorityOnly,
            unit_only: unitOnly,
            in_stock_only: inStockOnly,
            limit: PAGE_SIZE,
            offset,
          },
          signal
        );
        if (signal?.aborted) return;
        setDeals(res.items);
        setTotal(res.total);
        setProfileConfidencePct(res.profile_confidence_pct ?? 0);
      } catch (err: unknown) {
        if (
          signal?.aborted ||
          (err instanceof Error && err.name === "AbortError")
        ) {
          return;
        }
        setNotice({
          kind: "err",
          text:
            err instanceof Error
              ? err.message
              : "Error consultando oportunidades del servidor.",
        });
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [qDebounced, hub, minScore, tier, sortBy, priorityOnly, unitOnly, inStockOnly, offset]
  );

  useEffect(() => {
    void loadMetadata();
  }, [loadMetadata]);

  useEffect(() => {
    const controller = new AbortController();
    void loadDeals(controller.signal);
    return () => controller.abort();
  }, [loadDeals]);

  useEffect(() => {
    const trimmed = qDebounced.trim();
    const isDefault =
      trimmed.length < 2 && !priorityOnly && hub === "all" && minScore === 0;
    if (isDefault) return;

    const sig = JSON.stringify({ q: trimmed, hub, priorityOnly });
    if (lastTrackedFilterRef.current === sig) return;
    lastTrackedFilterRef.current = sig;

    const t = window.setTimeout(() => {
      void api
        .trackInteraction({
          event_type: "search_filter",
          metadata: {
            query: trimmed || undefined,
            hub,
            priority_only: priorityOnly,
            tier,
            min_score: minScore,
          },
        })
        .catch(() => null);
    }, 550);

    return () => window.clearTimeout(t);
  }, [qDebounced, hub, priorityOnly, tier, minScore]);

  const applyFilterPayload = useCallback(
    (detail: Record<string, unknown>) => {
      if (typeof detail.query === "string") {
        flushSearchNow(detail.query);
      }
      if (typeof detail.hub === "string") setHub(detail.hub);
      if (typeof detail.min_score === "number") setMinScore(detail.min_score);
      if (typeof detail.priority_only === "boolean") setPriorityOnly(detail.priority_only);
      if (typeof detail.unit_only === "boolean") setUnitOnly(detail.unit_only);
      setOffset(0);
    },
    [flushSearchNow]
  );

  useEffect(() => {
    const onOpenListing = (e: Event) => {
      const id = Number((e as CustomEvent<{ listingId?: number }>).detail?.listingId);
      if (id) setSelectedListingId(id);
    };
    const onApplyFilter = (e: Event) => {
      const detail = (e as CustomEvent<Record<string, unknown>>).detail || {};
      applyFilterPayload(detail);
    };
    const onOpenSync = () => {
      setSyncModalOpen(true);
      void loadMetadata();
    };
    const onDataUpdated = () => {
      void loadMetadata();
      void loadDeals();
      void refreshUnread();
    };
    const onPreferenceUpdated = () => {
      void loadDeals();
    };

    window.addEventListener("argos:open-listing", onOpenListing);
    window.addEventListener("argos:apply-filter", onApplyFilter);
    window.addEventListener("argos:open-sync", onOpenSync);
    window.addEventListener("argos:data-updated", onDataUpdated);
    window.addEventListener("argos:preference-updated", onPreferenceUpdated);

    const pendingRaw = window.sessionStorage.getItem(PENDING_UI_ACTION_KEY);
    if (pendingRaw) {
      window.sessionStorage.removeItem(PENDING_UI_ACTION_KEY);
      try {
        const parsed = JSON.parse(pendingRaw) as { eventName?: string; detail?: Record<string, unknown> };
        if (parsed.eventName === "argos:open-listing" && parsed.detail?.listingId) {
          setSelectedListingId(Number(parsed.detail.listingId));
        } else if (parsed.eventName === "argos:apply-filter" && parsed.detail) {
          applyFilterPayload(parsed.detail);
        } else if (parsed.eventName === "argos:open-sync") {
          setSyncModalOpen(true);
          void loadMetadata();
        }
      } catch {
        // Ignore malformed pending UI action
      }
    }

    return () => {
      window.removeEventListener("argos:open-listing", onOpenListing);
      window.removeEventListener("argos:apply-filter", onApplyFilter);
      window.removeEventListener("argos:open-sync", onOpenSync);
      window.removeEventListener("argos:data-updated", onDataUpdated);
      window.removeEventListener("argos:preference-updated", onPreferenceUpdated);
    };
  }, [applyFilterPayload, loadDeals, loadMetadata, refreshUnread]);

  async function handleOpenSyncModal() {
    setSyncModalOpen(true);
    await loadMetadata();
  }

  async function handleEnrichImages() {
    if (enrichingImages) return;
    setEnrichingImages(true);
    setNotice(null);
    try {
      const res = await api.enrichOfferImages(40, 10);
      setNotice({
        kind: "ok",
        text: `Fotos procesadas: ${res.cached} nuevas en caché local (${res.from_distributor} de mayorista, ${res.from_web} encontradas en web). Total en caché: ${res.total_cached_now}.`,
      });
      await Promise.all([loadMetadata(), loadDeals()]);
    } catch (err: unknown) {
      setNotice({
        kind: "err",
        text:
          err instanceof Error
            ? err.message
            : "No se pudo completar la recuperación de imágenes.",
      });
    } finally {
      setEnrichingImages(false);
    }
  }

  async function handleConfirmDeltronSync(useCache: boolean) {
    if (syncingMode) return;
    setSyncingMode(useCache ? "cache" : "live");
    setNotice(null);
    try {
      const res = await api.triggerDeltronSync(useCache);
      setNotice({
        kind: "ok",
        text: `${useCache ? "Re-análisis desde caché completado" : "Sincronización en vivo completada"}: ${res.items_fetched.toLocaleString("es-PE")} productos procesados, puntaje máximo ${res.top_score}/100 y ${res.alerts_created} alertas nuevas.`,
      });
      await Promise.all([loadMetadata(), loadDeals(), refreshUnread()]);
      setSyncModalOpen(false);
    } catch (err: unknown) {
      setNotice({
        kind: "err",
        text:
          err instanceof Error
            ? err.message
            : "No se pudo completar el análisis del catálogo.",
      });
      setSyncModalOpen(false);
    } finally {
      setSyncingMode(null);
    }
  }

  const quota = syncStatus?.deltron?.quota;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;

  return (
    <div className="space-y-5">
      {/* Stitch V3 Top Bar: Clear Operational Title + Scheduled Status + Quota Action */}
      <section className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
            <span className="inline-block h-1.5 w-1.5 rounded-full bg-[var(--emerald-signal)] animate-live-dot" />
            <span>Ciclos automáticos 08:00 y 20:00 (Lima) · Prioridad RAM y GPU</span>
          </div>
          <h1 className="mt-2 text-xl sm:text-2xl font-bold tracking-tight text-[var(--ink-primary)]">
            Oportunidades del día
          </h1>
          <p className="mt-0.5 text-sm text-[var(--ink-secondary)]">
            Mesa comparativa de precios (+IGV), trazabilidad de inventario Arequipa/Lima y ranking 0–100.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void handleOpenSyncModal()}
            title="Abrir confirmación, contador de cuota, cronómetro y opciones de re-análisis"
            className="btn-tactile inline-flex items-center gap-2 rounded-md bg-[var(--ink-primary)] px-4 py-2 text-xs font-medium text-white hover:bg-[#262d28]"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${syncingMode ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>
              {syncingMode ? "Analizando Deltron..." : "Sincronizar / Re-analizar"}
            </span>
            {quota && (
              <span className="rounded bg-white/15 px-1.5 py-0.5 font-mono text-[11px] tabular-nums">
                {quota.used_24h}/{quota.limit_24h} hoy
              </span>
            )}
          </button>
        </div>
      </section>

      {notice && (
        <div
          role="status"
          className={`flex items-center justify-between gap-3 rounded-lg border px-4 py-2.5 text-xs ${notice.kind === "ok"
            ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
            : "border-[var(--danger-border)] bg-[var(--danger-soft)] text-[var(--danger-signal)]"
            }`}
        >
          <span className="inline-flex items-center gap-2 font-medium">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{notice.text}</span>
          </span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            className="font-mono text-[11px] underline"
          >
            Ocultar
          </button>
        </div>
      )}

      {/* Stitch V3 KPI Strip: Arequipa highlighted in Terracotta & Lima in Royal Cobalt */}
      <section aria-label="Resumen operativo" className="kpi-strip animate-ledger-in">
        <div className="kpi-cell">
          <div className="text-xs font-medium text-[var(--ink-muted)]">
            SKUs indexados
          </div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-[var(--ink-primary)]">
            {stats ? stats.total_skus.toLocaleString("es-PE") : "..."}
          </div>
          <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            {stats ? `${stats.categories.length} categorías activas` : "Cargando índice"}
          </div>
        </div>

        <div className="kpi-cell">
          <div className="text-xs font-medium text-[var(--ink-muted)]">
            Con stock hoy
          </div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-[var(--ink-primary)]">
            {stats ? stats.in_stock.toLocaleString("es-PE") : "..."}
          </div>
          <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            {stats
              ? `${Math.round((stats.in_stock / Math.max(1, stats.total_skus)) * 100)}% con inventario`
              : "Disponibilidad total"}
          </div>
        </div>

        <div className="kpi-cell kpi-cell-aqp">
          <div className="flex items-center gap-1.5 text-xs font-medium text-white/95">
            <span className="inline-block h-2 w-2 rounded-full bg-white animate-live-dot" />
            <span>Stock en Arequipa</span>
          </div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-white">
            {stats ? stats.arequipa_in_stock.toLocaleString("es-PE") : "..."}
          </div>
          <div className="mt-0.5 text-[11px] text-white/90">
            Entrega local sin flete externo
          </div>
        </div>

        <div className="kpi-cell">
          <div className="flex items-center gap-1.5 text-xs font-medium text-[var(--hub-lima-ink)]">
            <span className="inline-block h-2 w-2 rounded-full bg-[var(--hub-lima)]" />
            <span>Stock en Lima</span>
          </div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-[var(--hub-lima-ink)]">
            {stats ? stats.lima_in_stock.toLocaleString("es-PE") : "..."}
          </div>
          <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            Hub principal de despacho
          </div>
        </div>

        <div className="kpi-cell">
          <div className="text-xs font-medium text-[var(--ink-muted)]">
            Ofertas 60+ pts
          </div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-[var(--ink-primary)]">
            {stats ? stats.high_score_deals.toLocaleString("es-PE") : "..."}
          </div>
          <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            {stats
              ? `${stats.high_priority_in_stock ?? 0} RAM/GPU · ${stats.unit_deals} desde 1 u.`
              : "Alertables"}
          </div>
        </div>
      </section>

      {/* Filters Frame */}
      <section
        aria-label="Filtros de oportunidades"
        className="ledger-frame p-4 space-y-3.5"
      >
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              flushSearchNow();
            }}
            className="relative flex-1 max-w-xl"
          >
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ink-muted)]"
              aria-hidden="true"
            />
            <input
              type="search"
              value={qInput}
              onChange={(e) => setQInput(e.target.value)}
              placeholder="Buscar modelo, marca, SKU, RAM o RTX... (Enter para buscar ya)"
              aria-label="Buscar oportunidades"
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] py-2 pl-9 pr-24 text-sm text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:outline-none"
            />
            {searchWaiting && (
              <span className="pointer-events-none absolute right-8 top-1/2 -translate-y-1/2 rounded bg-[var(--bg-well)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--ink-muted)]">
                Enter ↵
              </span>
            )}
          </form>

          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--ink-muted)]">
              <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Umbral:</span>
            </span>
            <div className="inline-flex rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] p-0.5">
              {SCORE_PRESETS.map((preset) => {
                const active = minScore === preset.value;
                return (
                  <button
                    key={preset.value}
                    type="button"
                    onClick={() => {
                      setMinScore(preset.value);
                      setOffset(0);
                    }}
                    className={`btn-tactile rounded px-2.5 py-1 text-xs font-medium ${active
                      ? "bg-[var(--ink-primary)] text-white"
                      : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                      }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* Second row: Hub, Tier, High Priority RAM/GPU toggle, Unit & Stock */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-1.5 text-xs text-[var(--ink-secondary)]">
              <Filter className="h-3.5 w-3.5 text-[var(--ink-muted)]" aria-hidden="true" />
              <span>Hub:</span>
              <select
                value={hub}
                onChange={(e) => {
                  setHub(e.target.value);
                  setOffset(0);
                }}
                className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:outline-none"
              >
                {HUB_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="inline-flex items-center gap-1.5 text-xs text-[var(--ink-secondary)]">
              <span>Nivel:</span>
              <select
                value={tier}
                onChange={(e) => {
                  setTier(e.target.value);
                  setOffset(0);
                }}
                className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:outline-none"
              >
                <option value="all">Todas las categorías</option>
                <option value="core">Hardware principal</option>
                <option value="extended">Energía, redes e impresión</option>
                <option value="software">Licencias y software</option>
                <option value="accessories_other">Accesorios y varios</option>
              </select>
            </label>

            <label className="inline-flex items-center gap-1.5 text-xs text-[var(--ink-secondary)]">
              <span>Orden:</span>
              <select
                value={sortBy}
                onChange={(e) => {
                  setSortBy(e.target.value);
                  setOffset(0);
                }}
                className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:outline-none"
              >
                {SORT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>

            <button
              type="button"
              role="switch"
              aria-checked={priorityOnly}
              onClick={() => {
                setPriorityOnly((prev) => {
                  const next = !prev;
                  if (next && minScore >= 60) {
                    setMinScore(40);
                  }
                  return next;
                });
                setOffset(0);
              }}
              className={`btn-tactile inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium ${priorityOnly
                ? "border-[var(--emerald-border)] bg-[var(--emerald-signal)] text-white"
                : "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)] hover:bg-[#dff1e9]"
                }`}
            >
              <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
              <span>
                RAM y Gráficas
                {stats?.high_priority_in_stock ? ` (${stats.high_priority_in_stock})` : ""}
              </span>
            </button>

            <button
              type="button"
              role="switch"
              aria-checked={unitOnly}
              onClick={() => {
                setUnitOnly((prev) => !prev);
                setOffset(0);
              }}
              className={`btn-tactile inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium ${unitOnly
                ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
                : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--ink-secondary)]"
                }`}
            >
              {unitOnly && <Check className="h-3.5 w-3.5" aria-hidden="true" />}
              <span>Desde 1 unidad</span>
            </button>

            <button
              type="button"
              role="switch"
              aria-checked={inStockOnly}
              onClick={() => {
                setInStockOnly((prev) => !prev);
                setOffset(0);
              }}
              className={`btn-tactile inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium ${inStockOnly
                ? "border-[var(--ink-primary)] bg-[var(--ink-primary)] text-white"
                : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--ink-secondary)]"
                }`}
            >
              {inStockOnly && <Check className="h-3.5 w-3.5" aria-hidden="true" />}
              <span>Solo con stock</span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {imageStats && (
              <button
                type="button"
                disabled={enrichingImages}
                onClick={() => void handleEnrichImages()}
                title="Descarga y guarda localmente fotos reales de mayoristas o web para ofertas activas (40+ pts)"
                className="btn-tactile inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)] disabled:opacity-50"
              >
                <ImagePlus
                  className={`h-3.5 w-3.5 text-[var(--emerald-signal)] ${enrichingImages ? "animate-pulse" : ""}`}
                  aria-hidden="true"
                />
                <span>
                  {enrichingImages
                    ? "Buscando fotos..."
                    : `Fotos ofertas: ${imageStats.deals_40_plus_cached}/${imageStats.deals_40_plus}`}
                </span>
              </button>
            )}
            <div className="flex flex-wrap items-center gap-2 font-mono text-xs tabular-nums text-[var(--ink-muted)]">
              <span>{total.toLocaleString("es-PE")} resultados</span>
              <span aria-hidden="true">·</span>
              <Link
                href="/catalog"
                title="Ver tabla con los 3,300+ productos completos (con y sin stock)"
                className="font-sans text-[11px] font-medium text-[var(--emerald-signal)] hover:underline"
              >
                Ver todo el catálogo ({stats ? stats.total_skus.toLocaleString("es-PE") : "3,000+"}) →
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Stitch V3: Wide Horizontal Comparative Workstation Rows */}
      {loading ? (
        <div className="space-y-3">
          {Array.from({ length: 5 }).map((_, idx) => (
            <div
              key={idx}
              className="ledger-frame h-44 animate-pulse bg-[var(--bg-surface)] p-4 flex gap-4"
            >
              <div className="h-full w-40 rounded-lg bg-[var(--bg-well)] shrink-0" />
              <div className="flex-1 space-y-3">
                <div className="h-4 w-48 rounded bg-[var(--bg-well)]" />
                <div className="h-6 w-3/4 rounded bg-[var(--bg-well)]" />
                <div className="h-3 w-full rounded bg-[var(--bg-well)]" />
              </div>
              <div className="hidden md:block w-72 rounded-lg bg-[var(--bg-well)] shrink-0" />
            </div>
          ))}
        </div>
      ) : deals.length === 0 ? (
        <div className="ledger-frame py-12 px-6 text-center">
          <PackageCheck
            className="mx-auto h-8 w-8 text-[var(--ink-muted)]"
            aria-hidden="true"
          />
          <h2 className="mt-3 text-sm font-semibold text-[var(--ink-primary)]">
            No hay ofertas con esos filtros
          </h2>
          <p className="mt-1 text-xs text-[var(--ink-muted)]">
            Prueba bajar el umbral de puntaje a 40+ o incluir Todo el país para ver inventario adicional.
          </p>
          <button
            type="button"
            onClick={() => {
              setMinScore(0);
              setHub("all");
              setPriorityOnly(false);
              setUnitOnly(false);
              setInStockOnly(true);
              setTier("all");
              flushSearchNow("");
            }}
            className="btn-tactile mt-4 inline-flex items-center rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)]"
          >
            Restablecer filtros
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {deals.map((item, idx) => {
            const hasDiscount =
              item.price_regular !== null &&
              item.effective_price !== null &&
              item.price_regular > item.effective_price + 0.01;
            const discountUsd = hasDiscount
              ? (item.price_regular as number) - (item.effective_price as number)
              : 0;
            const discountPct = hasDiscount
              ? Math.round((discountUsd / (item.price_regular as number)) * 100)
              : 0;

            return (
              <article
                key={item.id}
                style={{ animationDelay: `${Math.min(idx, 7) * 26}ms` }}
                className="animate-ledger-in ledger-frame workstation-card overflow-hidden flex flex-col lg:flex-row"
              >
                {/* LEFT COLUMN: Clean Large Product Showcase */}
                <div className="relative flex md:flex-row lg:flex-col lg:w-44 xl:w-48 shrink-0 flex-col justify-center border-b lg:border-b-0 lg:border-r border-[var(--border-subtle)] bg-white p-3.5">
                  <div className="mb-2 flex items-center justify-between gap-1.5 lg:hidden">
                    <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-[var(--ink-primary)]">
                      {item.distributor}
                    </span>
                    <ScoreBadge score={item.deal_score} compact />
                  </div>

                  <button
                    type="button"
                    onClick={() => setSelectedListingId(item.id)}
                    aria-label={`Ver ficha de ${item.title}`}
                    className="group flex h-32 lg:h-36 w-full items-center justify-center overflow-hidden rounded-md"
                  >
                    {item.local_image_url || item.image_url ? (
                      <img
                        src={item.local_image_url || item.image_url || ""}
                        alt={item.title}
                        loading="lazy"
                        className="max-h-full max-w-full object-contain transition-transform duration-300 group-hover:scale-[1.04]"
                      />
                    ) : (
                      <Package className="h-10 w-10 text-[var(--ink-muted)] opacity-60" aria-hidden="true" />
                    )}
                  </button>

                  <div className="mt-2 hidden lg:flex items-center justify-between text-[10px] font-mono text-[var(--ink-muted)]">
                    <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1.5 py-0.5 font-semibold uppercase text-[var(--ink-primary)]">
                      {item.distributor}
                    </span>
                    <span className="truncate">{item.dist_sku}</span>
                  </div>
                </div>

                {/* CENTER COLUMN: Specs, Badges & Taller Segmented Hub Stock Bar */}
                <div className="min-w-0 flex-1 flex flex-col justify-between gap-3 p-4">
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <div className="hidden lg:block">
                        <ScoreBadge score={item.deal_score} compact />
                      </div>
                      {profileConfidencePct > 0 &&
                        typeof item.preference_score === "number" &&
                        item.preference_score >= 25 && (
                          <span
                            className="inline-flex items-center gap-1 rounded border border-[#0f766e]/25 bg-[#f0fdfa] px-1.5 py-0.5 font-mono text-[11px] font-semibold text-[#115e59] tabular-nums"
                            title={
                              item.preference_reasons && item.preference_reasons.length > 0
                                ? `Afinidad aprendida: ${item.preference_reasons.join(" · ")}`
                                : "Afinidad aprendida por tu historial"
                            }
                          >
                            <BrainCircuit className="h-3 w-3" aria-hidden="true" />
                            <span>Afinidad {Math.round(item.preference_score)}%</span>
                          </span>
                        )}
                      {item.is_high_priority && (
                        <span className="inline-flex items-center gap-1 rounded border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--emerald-signal)]">
                          <Cpu className="h-3 w-3" aria-hidden="true" />
                          <span>RAM / GPU Alta Prioridad</span>
                        </span>
                      )}
                      {item.brand && (
                        <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
                          {item.brand}
                        </span>
                      )}
                      {item.category_name && (
                        <span className="truncate text-[11px] text-[var(--ink-muted)]">
                          {item.category_name}
                        </span>
                      )}
                    </div>

                    <button
                      type="button"
                      onClick={() => setSelectedListingId(item.id)}
                      className="block text-left text-[15px] font-bold leading-snug text-[var(--ink-primary)] hover:text-[var(--emerald-signal)] transition-colors"
                    >
                      {item.title}
                    </button>

                    {item.description_small && (
                      <p className="text-xs text-[var(--ink-secondary)] line-clamp-1">
                        {item.description_small}
                      </p>
                    )}

                    <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[11px] text-[var(--ink-muted)]">
                      <span>SKU: {item.dist_sku}</span>
                      {item.part_number && <span>MPN: {item.part_number}</span>}
                      {item.warranty && <span>Garantía: {item.warranty}</span>}
                    </div>
                  </div>

                  {/* Proportional Visual Stock Diagram (Taller + Segmented) */}
                  <StockDistributionBar
                    stockArequipa={item.stock_arequipa}
                    stockLima={item.stock_lima}
                    stockOther={item.stock_other}
                    stockTotal={item.stock_total}
                  />
                </div>

                {/* RIGHT GROUP: Offer/Origin Box (left) + Price/Sparkline/Actions (right) */}
                <div className="flex flex-col md:flex-row lg:w-[492px] xl:w-[540px] shrink-0 border-t lg:border-t-0 lg:border-l border-[var(--border-subtle)]">
                  <div className="md:w-1/2 lg:w-[238px] xl:w-[260px] shrink-0 border-b md:border-b-0 md:border-r border-[var(--border-subtle)]">
                    <OfferOriginBox item={item} />
                  </div>

                  {/* RIGHT COLUMN: Price, Net Savings, Semantic Sparkline & Actions */}
                  <div className="md:w-1/2 lg:w-[254px] xl:w-[280px] shrink-0 bg-[var(--bg-well)]/40 p-3.5 flex flex-col justify-between gap-2.5">
                    <div className="space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="flex items-baseline gap-2">
                            <span className="font-mono text-2xl font-bold tabular-nums text-[var(--ink-primary)]">
                              {item.effective_price !== null
                                ? `$${item.effective_price.toFixed(2)}`
                                : "S/D"}
                            </span>
                            {hasDiscount && (
                              <span className="font-mono text-xs tabular-nums text-[var(--ink-muted)] line-through">
                                ${item.price_regular?.toFixed(2)}
                              </span>
                            )}
                          </div>
                          <div className="font-mono text-[11px] tabular-nums text-[var(--ink-muted)]">
                            {item.fx_rate_pen && item.effective_price !== null
                              ? `Ref. S/ ${(item.effective_price * item.fx_rate_pen).toFixed(2)} + IGV`
                              : "USD + IGV mayorista"}
                          </div>
                        </div>

                        {discountPct > 0 && (
                          <span className="inline-flex items-center gap-0.5 rounded border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-2 py-0.5 font-mono text-xs font-bold tabular-nums text-[var(--emerald-signal)]">
                            <TrendingDown className="h-3 w-3" aria-hidden="true" />
                            -{discountPct}%
                          </span>
                        )}
                      </div>

                      {discountUsd > 0 && (
                        <div className="rounded border border-[var(--emerald-border)] bg-[var(--emerald-soft)]/70 px-2.5 py-1 font-mono text-[11px] font-semibold tabular-nums text-[var(--emerald-signal)]">
                          Ahorro: -${discountUsd.toFixed(2)} USD
                          {item.fx_rate_pen
                            ? ` (S/ ${(discountUsd * item.fx_rate_pen).toFixed(2)})`
                            : ""}
                        </div>
                      )}

                      <MiniTrendSparkline
                        priceTrend={item.price_trend}
                        priceTrendDates={item.price_trend_dates}
                        priceChange={item.price_change}
                      />
                    </div>

                  {/* Card Actions */}
                  <div className="flex items-center justify-between gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => setSelectedListingId(item.id)}
                      className="btn-tactile flex-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-center text-xs font-semibold text-[var(--ink-primary)] hover:bg-[var(--bg-hover)] hover:border-[var(--ink-primary)]"
                    >
                      Ver ficha e histórico
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        void api
                          .trackInteraction({
                            listing_id: item.id,
                            event_type: "chat_ask",
                            metadata: { source: "dashboard_card" },
                          })
                          .then(() => {
                            window.dispatchEvent(new CustomEvent("argos:preference-updated"));
                          })
                          .catch(() => null);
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
                      aria-label={`Consultar ${item.dist_sku} en asistente`}
                      title="Consultar en asistente IA"
                      className="btn-tactile rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] p-1.5 text-[var(--emerald-signal)] hover:bg-[var(--emerald-soft)]"
                    >
                      <MessageSquareText className="h-4 w-4" aria-hidden="true" />
                    </button>

                    {item.url && (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                        onClick={() => {
                          void api
                            .trackInteraction({
                              listing_id: item.id,
                              event_type: "external_click",
                              metadata: { source: "dashboard_card" },
                            })
                            .then(() => {
                              window.dispatchEvent(new CustomEvent("argos:preference-updated"));
                            })
                            .catch(() => null);
                        }}
                        aria-label={`Abrir ${item.dist_sku} en portal mayorista`}
                        title="Abrir en portal del mayorista"
                        className="btn-tactile rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] p-1.5 text-[var(--ink-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--ink-primary)]"
                      >
                        <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
                      </a>
                    )}
                  </div>
                </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* Pagination */}
      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-4 text-xs text-[var(--ink-secondary)]">
          <span className="font-mono tabular-nums">
            Página {currentPage} de {pageCount} ({total.toLocaleString("es-PE")} registros)
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              className="btn-tactile inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)] disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Anterior</span>
            </button>
            <button
              type="button"
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
              className="btn-tactile inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)] disabled:opacity-40"
            >
              <span>Siguiente</span>
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      )}

      <ProductDetailModal
        listingId={selectedListingId}
        onClose={() => setSelectedListingId(null)}
        onUpdated={() => {
          void loadDeals();
          void loadMetadata();
        }}
      />

      <SyncConfirmModal
        open={syncModalOpen}
        syncStatus={syncStatus}
        syncingMode={syncingMode}
        onClose={() => setSyncModalOpen(false)}
        onConfirmSync={handleConfirmDeltronSync}
      />
    </div>
  );
}
