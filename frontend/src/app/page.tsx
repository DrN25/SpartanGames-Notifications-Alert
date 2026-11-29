"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Check,
  ChevronLeft,
  ChevronRight,
  Filter,
  ImagePlus,
  MessageSquareText,
  Package,
  PackageCheck,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Tag,
} from "lucide-react";
import {
  api,
  DashboardStats,
  DealItem,
  ImageStatsResponse,
  SyncStatusResponse,
} from "@/lib/api";
import { ScoreBadge } from "@/components/ScoreBadge";
import { ProductDetailModal } from "@/components/ProductDetailModal";
import { SyncConfirmModal } from "@/components/SyncConfirmModal";
import { useWorkspace } from "@/components/AssistantDrawer";

const PAGE_SIZE = 24;

const SCORE_PRESETS = [
  { value: 60, label: "60+ Destacadas" },
  { value: 40, label: "40+ Activas" },
  { value: 0, label: "0+ Todas" },
];

const HUB_OPTIONS = [
  { value: "arequipa_lima", label: "Arequipa y Lima" },
  { value: "arequipa", label: "Solo Arequipa" },
  { value: "lima", label: "Solo Lima" },
  { value: "all", label: "Todo el país" },
];

export default function OpportunitiesPage() {
  const { askAboutSku, setAssistantOpen, refreshUnread } = useWorkspace();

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
  const [qInput, setQInput] = useState("");
  const [qDebounced, setQDebounced] = useState("");
  const [hub, setHub] = useState("arequipa_lima");
  const [minScore, setMinScore] = useState(60);
  const [tier, setTier] = useState("all");
  const [unitOnly, setUnitOnly] = useState(false);
  const [inStockOnly, setInStockOnly] = useState(true);
  const [offset, setOffset] = useState(0);

  const [selectedListingId, setSelectedListingId] = useState<number | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => {
      setQDebounced(qInput);
      setOffset(0);
    }, 240);
    return () => window.clearTimeout(t);
  }, [qInput]);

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

  const loadDeals = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getDeals({
        q: qDebounced,
        hub,
        min_score: minScore,
        tier,
        unit_only: unitOnly,
        in_stock_only: inStockOnly,
        limit: PAGE_SIZE,
        offset,
      });
      setDeals(res.items);
      setTotal(res.total);
    } catch (err: unknown) {
      setNotice({
        kind: "err",
        text:
          err instanceof Error
            ? err.message
            : "Error consultando oportunidades del servidor.",
      });
    } finally {
      setLoading(false);
    }
  }, [qDebounced, hub, minScore, tier, unitOnly, inStockOnly, offset]);

  useEffect(() => {
    void loadMetadata();
  }, [loadMetadata]);

  useEffect(() => {
    void loadDeals();
  }, [loadDeals]);

  async function handleOpenSyncModal() {
    setSyncModalOpen(true);
    await loadMetadata();
  }

  async function handleEnrichImages() {
    if (enrichingImages) return;
    setEnrichingImages(true);
    setNotice(null);
    try {
      const res = await api.enrichOfferImages(40, 20);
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
      {/* Page Title & Sync Bar */}
      <section className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-[var(--ink-primary)]">
            Oportunidades del día
          </h1>
          <p className="mt-1 text-sm text-[var(--ink-secondary)]">
            Ranking automatizado de 0 a 100 según caída de precio, promociones vigentes y stock en Arequipa y Lima.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setAssistantOpen(true)}
            className="btn-tactile inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-xs font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)]"
          >
            <MessageSquareText className="h-3.5 w-3.5 text-[var(--emerald-signal)]" aria-hidden="true" />
            <span>Consultar ofertas con asistente</span>
          </button>

          <button
            type="button"
            onClick={() => void handleOpenSyncModal()}
            title="Abrir confirmación, contador de cuota, cronómetro y opciones de re-análisis"
            className="btn-tactile inline-flex items-center gap-2 rounded-md bg-[var(--ink-primary)] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#262d28]"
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
          className={`flex items-center justify-between gap-3 rounded-lg border px-4 py-2.5 text-xs ${
            notice.kind === "ok"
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

      {/* Single Hairline KPI Strip */}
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

        <div className="kpi-cell bg-[var(--emerald-soft)]/40">
          <div className="text-xs font-medium text-[var(--emerald-signal)]">
            Stock en Arequipa
          </div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-[var(--emerald-signal)]">
            {stats ? stats.arequipa_in_stock.toLocaleString("es-PE") : "..."}
          </div>
          <div className="mt-0.5 text-[11px] text-[var(--ink-secondary)]">
            Entrega local sin flete externo
          </div>
        </div>

        <div className="kpi-cell">
          <div className="text-xs font-medium text-[var(--ink-muted)]">
            Stock en Lima
          </div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-[var(--ink-primary)]">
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
            {stats ? `${stats.unit_deals} promos desde 1 unid.` : "Alertables"}
          </div>
        </div>
      </section>

      {/* Filters Frame */}
      <section
        aria-label="Filtros de oportunidades"
        className="ledger-frame p-4 space-y-3.5"
      >
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          {/* Search Input */}
          <div className="relative flex-1 max-w-xl">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ink-muted)]"
              aria-hidden="true"
            />
            <input
              type="search"
              value={qInput}
              onChange={(e) => setQInput(e.target.value)}
              placeholder="Buscar por modelo, marca, SKU o número de parte..."
              aria-label="Buscar oportunidades"
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] py-2 pl-9 pr-3 text-sm text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:outline-none"
            />
          </div>

          {/* Score Threshold Segmented Buttons */}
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
                    className={`btn-tactile rounded px-2.5 py-1 text-xs font-medium ${
                      active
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

        {/* Second row: Hub, Tier, Toggles */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-3">
          <div className="flex flex-wrap items-center gap-2.5">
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

            <button
              type="button"
              role="switch"
              aria-checked={unitOnly}
              onClick={() => {
                setUnitOnly((prev) => !prev);
                setOffset(0);
              }}
              className={`btn-tactile inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium ${
                unitOnly
                  ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
                  : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--ink-secondary)]"
              }`}
            >
              {unitOnly && <Check className="h-3.5 w-3.5" aria-hidden="true" />}
              <span>Promoción desde 1 unidad</span>
            </button>

            <button
              type="button"
              role="switch"
              aria-checked={inStockOnly}
              onClick={() => {
                setInStockOnly((prev) => !prev);
                setOffset(0);
              }}
              className={`btn-tactile inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium ${
                inStockOnly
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
            <div className="font-mono text-xs tabular-nums text-[var(--ink-muted)]">
              {total.toLocaleString("es-PE")} resultados
            </div>
          </div>
        </div>
      </section>

      {/* Deals Grid */}
      {loading ? (
        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div
              key={idx}
              className="ledger-frame h-56 animate-pulse bg-[var(--bg-surface)] p-4"
            >
              <div className="h-4 w-28 rounded bg-[var(--bg-well)]" />
              <div className="mt-3 h-5 w-full rounded bg-[var(--bg-well)]" />
              <div className="mt-2 h-5 w-3/4 rounded bg-[var(--bg-well)]" />
              <div className="mt-8 h-8 w-36 rounded bg-[var(--bg-well)]" />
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
              setUnitOnly(false);
              setTier("all");
              setQInput("");
            }}
            className="btn-tactile mt-4 inline-flex items-center rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)]"
          >
            Restablecer filtros
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
          {deals.map((item, idx) => {
            const hasDiscount =
              item.price_regular !== null &&
              item.effective_price !== null &&
              item.price_regular > item.effective_price + 0.01;
            const discountPct = hasDiscount
              ? Math.round(
                  (((item.price_regular as number) - (item.effective_price as number)) /
                    (item.price_regular as number)) *
                    100
                )
              : 0;

            return (
              <article
                key={item.id}
                style={{ animationDelay: `${Math.min(idx, 6) * 28}ms` }}
                className="animate-ledger-in ledger-frame flex flex-col justify-between transition-colors hover:border-[var(--border-strong)]"
              >
                <div className="p-4 space-y-3">
                  {/* Top Row: Meta Badges & Score */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-[var(--ink-primary)]">
                        {item.distributor}
                      </span>
                      {item.brand && (
                        <span className="rounded border border-[var(--border-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
                          {item.brand}
                        </span>
                      )}
                      {item.category_name && (
                        <span className="truncate max-w-[130px] text-[11px] text-[var(--ink-muted)]">
                          {item.category_name}
                        </span>
                      )}
                    </div>
                    <ScoreBadge score={item.deal_score} compact />
                  </div>

                  {/* Product Thumbnail + Title */}
                  <div className="flex items-start gap-3">
                    <button
                      type="button"
                      onClick={() => setSelectedListingId(item.id)}
                      aria-label={`Ver ficha de ${item.title}`}
                      className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] p-1 hover:border-[var(--border-strong)]"
                    >
                      {item.local_image_url || item.image_url ? (
                        <img
                          src={item.local_image_url || item.image_url || ""}
                          alt=""
                          loading="lazy"
                          className="h-full w-full object-contain"
                        />
                      ) : (
                        <Package className="h-5 w-5 text-[var(--ink-muted)]" aria-hidden="true" />
                      )}
                    </button>

                    <div className="min-w-0 flex-1">
                      <button
                        type="button"
                        onClick={() => setSelectedListingId(item.id)}
                        className="text-left text-[14px] font-semibold leading-snug text-[var(--ink-primary)] hover:text-[var(--emerald-signal)] transition-colors line-clamp-2"
                      >
                        {item.title}
                      </button>
                      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[11px] text-[var(--ink-muted)]">
                        <span>SKU: {item.dist_sku}</span>
                        {item.part_number && <span>MPN: {item.part_number}</span>}
                      </div>
                    </div>
                  </div>

                  {/* Price & Savings Block */}
                  <div className="flex items-end justify-between gap-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)]/70 px-3 py-2.5">
                    <div>
                      <div className="text-[11px] text-[var(--ink-muted)]">
                        Precio efectivo
                      </div>
                      <div className="flex items-baseline gap-2">
                        <span className="font-mono text-xl font-bold tabular-nums text-[var(--ink-primary)]">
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
                    </div>

                    <div className="text-right">
                      {discountPct > 0 ? (
                        <span className="inline-flex items-center rounded border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-2 py-0.5 font-mono text-xs font-semibold tabular-nums text-[var(--emerald-signal)]">
                          -{discountPct}%
                        </span>
                      ) : item.promo_type ? (
                        <span className="inline-flex items-center gap-1 rounded border border-[var(--amber-border)] bg-[var(--amber-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--amber-signal)]">
                          <Tag className="h-3 w-3" aria-hidden="true" />
                          <span>Mín. {item.promo_min_qty}u</span>
                        </span>
                      ) : null}
                    </div>
                  </div>

                  {/* Warehouse Stock Distribution */}
                  <div className="grid grid-cols-3 gap-1.5 text-center text-xs">
                    <div
                      className={`rounded border px-2 py-1 ${
                        item.stock_arequipa > 0
                          ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
                          : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--ink-muted)]"
                      }`}
                    >
                      <span className="block text-[10px] uppercase tracking-wide">
                        AQP
                      </span>
                      <span className="font-mono font-semibold tabular-nums">
                        {item.stock_arequipa}
                      </span>
                    </div>
                    <div
                      className={`rounded border px-2 py-1 ${
                        item.stock_lima > 0
                          ? "border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-primary)]"
                          : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--ink-muted)]"
                      }`}
                    >
                      <span className="block text-[10px] uppercase tracking-wide">
                        Lima
                      </span>
                      <span className="font-mono font-semibold tabular-nums">
                        {item.stock_lima}
                      </span>
                    </div>
                    <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-[var(--ink-secondary)]">
                      <span className="block text-[10px] uppercase tracking-wide">
                        Total
                      </span>
                      <span className="font-mono font-semibold tabular-nums">
                        {item.stock_total}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Hairline Card Footer Actions */}
                <div className="flex items-center justify-between border-t border-[var(--border-subtle)] px-4 py-2.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setSelectedListingId(item.id)}
                    className="btn-tactile font-medium text-[var(--ink-primary)] hover:text-[var(--emerald-signal)]"
                  >
                    Ver ficha e histórico
                  </button>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        askAboutSku({
                          listing_id: item.id,
                          dist_sku: item.dist_sku,
                          title: item.title,
                          effective_price: item.effective_price,
                          deal_score: item.deal_score,
                          stock_arequipa: item.stock_arequipa,
                          stock_lima: item.stock_lima,
                        })
                      }
                      aria-label={`Consultar ${item.dist_sku} en asistente`}
                      title="Consultar en asistente"
                      className="btn-tactile rounded border border-[var(--border-subtle)] p-1 text-[var(--ink-muted)] hover:border-[var(--border-strong)] hover:text-[var(--ink-primary)]"
                    >
                      <MessageSquareText className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    {item.url && (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                        aria-label={`Abrir ${item.dist_sku} en portal mayorista`}
                        title="Abrir en portal del mayorista"
                        className="btn-tactile rounded border border-[var(--border-subtle)] p-1 text-[var(--ink-muted)] hover:border-[var(--border-strong)] hover:text-[var(--ink-primary)]"
                      >
                        <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                      </a>
                    )}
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
