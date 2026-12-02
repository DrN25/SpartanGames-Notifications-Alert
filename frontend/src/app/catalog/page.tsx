"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowUpRight,
  Boxes,
  Check,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Package,
  Search,
} from "lucide-react";
import { api, DashboardStats, DealItem } from "@/lib/api";
import { ScoreBadge } from "@/components/ScoreBadge";
import { ProductDetailModal } from "@/components/ProductDetailModal";
import { useDebouncedSearch } from "@/lib/useDebouncedSearch";

const PAGE_SIZE = 30;

export default function CatalogPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [items, setItems] = useState<DealItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const resetOffset = useCallback(() => setOffset(0), []);
  const {
    input: qInput,
    setInput: setQInput,
    debounced: qDebounced,
    flushNow: flushSearchNow,
    isWaiting: searchWaiting,
  } = useDebouncedSearch(450, resetOffset);
  const [distributor, setDistributor] = useState("all");
  const [tier, setTier] = useState("all");
  const [category, setCategory] = useState("");
  const [priorityOnly, setPriorityOnly] = useState(false);
  const [inStockOnly, setInStockOnly] = useState(false);
  const [offset, setOffset] = useState(0);

  const [selectedListingId, setSelectedListingId] = useState<number | null>(null);

  useEffect(() => {
    api
      .getStats()
      .then((res) => setStats(res))
      .catch(() => null);
  }, []);

  const loadCatalog = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const res = await api.searchCatalog(
          {
            q: qDebounced,
            distributor,
            tier,
            category,
            priority_only: priorityOnly,
            in_stock_only: inStockOnly,
            limit: PAGE_SIZE,
            offset,
          },
          signal
        );
        if (signal?.aborted) return;
        setItems(res.items);
        setTotal(res.total);
      } catch (err: unknown) {
        if (
          signal?.aborted ||
          (err instanceof Error && err.name === "AbortError")
        ) {
          return;
        }
        setErrorMsg(
          err instanceof Error ? err.message : "Error cargando el catálogo."
        );
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [qDebounced, distributor, tier, category, priorityOnly, inStockOnly, offset]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadCatalog(controller.signal);
    return () => controller.abort();
  }, [loadCatalog]);

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;

  return (
    <div className="space-y-5">
      {/* Header */}
      <section className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-[var(--ink-primary)]">
            Catálogo e histórico de precios
          </h1>
          <p className="mt-1 text-sm text-[var(--ink-secondary)]">
            Búsqueda completa por SKU, código del fabricante, marca y disponibilidad en las 62 categorías indexadas.
          </p>
        </div>
        <div className="font-mono text-xs tabular-nums text-[var(--ink-muted)]">
          {total.toLocaleString("es-PE")} productos encontrados
        </div>
      </section>

      {/* Filter Bar */}
      <section aria-label="Filtros de catálogo" className="ledger-frame p-4 space-y-3">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              flushSearchNow();
            }}
            className="relative md:col-span-5"
          >
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ink-muted)]"
              aria-hidden="true"
            />
            <input
              type="search"
              value={qInput}
              onChange={(e) => setQInput(e.target.value)}
              placeholder="Buscar por nombre, SKU, minicódigo o MPN..."
              aria-label="Buscar en catálogo"
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] py-2 pl-9 pr-20 text-sm text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:outline-none"
            />
            {searchWaiting && (
              <span className="pointer-events-none absolute right-8 top-1/2 -translate-y-1/2 rounded bg-[var(--bg-well)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--ink-muted)]">
                Enter ↵
              </span>
            )}
          </form>

          <div className="md:col-span-3">
            <select
              aria-label="Filtrar por categoría"
              value={category}
              onChange={(e) => {
                setCategory(e.target.value);
                setOffset(0);
              }}
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-xs font-medium text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:outline-none"
            >
              <option value="">
                Todas las categorías ({stats?.categories.length ?? 0})
              </option>
              {stats?.categories.map((cat) => (
                <option key={cat.name} value={cat.name}>
                  {cat.name} ({cat.count})
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <select
              aria-label="Filtrar por mayorista"
              value={distributor}
              onChange={(e) => {
                setDistributor(e.target.value);
                setOffset(0);
              }}
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-xs font-medium text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:outline-none"
            >
              <option value="all">Todos los mayoristas</option>
              <option value="deltron">Deltron</option>
              <option value="ingram">Ingram Micro</option>
            </select>
          </div>

          <div className="md:col-span-2">
            <select
              aria-label="Filtrar por nivel de hardware"
              value={tier}
              onChange={(e) => {
                setTier(e.target.value);
                setOffset(0);
              }}
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-xs font-medium text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:outline-none"
            >
              <option value="all">Todos los niveles</option>
              <option value="core">Hardware principal</option>
              <option value="extended">Extendida</option>
              <option value="software">Software</option>
              <option value="accessories_other">Accesorios</option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              role="switch"
              aria-checked={priorityOnly}
              onClick={() => {
                setPriorityOnly((prev) => !prev);
                setOffset(0);
              }}
              className={`btn-tactile inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium ${
                priorityOnly
                  ? "border-[var(--emerald-border)] bg-[var(--emerald-signal)] text-white"
                  : "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
              }`}
            >
              <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
              <span>RAM y Gráficas (Alta Prioridad)</span>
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
              <span>Solo productos con stock disponible</span>
            </button>
          </div>

          {(qInput || category || distributor !== "all" || tier !== "all" || priorityOnly || inStockOnly) && (
            <button
              type="button"
              onClick={() => {
                flushSearchNow("");
                setCategory("");
                setDistributor("all");
                setTier("all");
                setPriorityOnly(false);
                setInStockOnly(false);
                setOffset(0);
              }}
              className="text-xs font-medium text-[var(--ink-muted)] hover:text-[var(--ink-primary)] underline"
            >
              Limpiar filtros
            </button>
          )}
        </div>
      </section>

      {errorMsg && (
        <div className="rounded-lg border border-[var(--danger-border)] bg-[var(--danger-soft)] px-4 py-3 text-xs text-[var(--danger-signal)]">
          {errorMsg}
        </div>
      )}

      {/* Desktop Crisp Ledger Table */}
      <div className="hidden md:block ledger-frame overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] bg-[var(--bg-well)] text-[11px] font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                <th className="px-4 py-3">SKU / MPN</th>
                <th className="px-4 py-3">Producto y categoría</th>
                <th className="px-4 py-3 text-right">Regular</th>
                <th className="px-4 py-3 text-right">Efectivo</th>
                <th className="px-4 py-3 text-right">AQP</th>
                <th className="px-4 py-3 text-right">Lima</th>
                <th className="px-4 py-3 text-right">Puntaje</th>
                <th className="px-4 py-3 text-right">Ficha</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)] bg-[var(--bg-surface)]">
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-sm text-[var(--ink-muted)]">
                    Consultando catálogo en PostgreSQL...
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center">
                    <Boxes className="mx-auto h-7 w-7 text-[var(--ink-muted)]" aria-hidden="true" />
                    <div className="mt-2 text-sm font-medium text-[var(--ink-primary)]">
                      No se encontraron coincidencias
                    </div>
                  </td>
                </tr>
              ) : (
                items.map((item) => (
                  <tr
                    key={item.id}
                    onClick={() => setSelectedListingId(item.id)}
                    className="cursor-pointer transition-colors hover:bg-[var(--bg-hover)]"
                  >
                    <td className="px-4 py-3 align-top">
                      <div className="flex items-center gap-1.5">
                        <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-[var(--ink-primary)]">
                          {item.distributor}
                        </span>
                      </div>
                      <div className="mt-1 font-mono text-xs font-medium text-[var(--ink-primary)]">
                        {item.dist_sku}
                      </div>
                      {item.part_number && (
                        <div className="font-mono text-[11px] text-[var(--ink-muted)]">
                          {item.part_number}
                        </div>
                      )}
                    </td>

                    <td className="px-4 py-3 align-middle max-w-md">
                      <div className="flex items-center gap-3">
                        <div className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-md border border-[var(--border-subtle)] bg-white p-1.5">
                          {item.local_image_url || item.image_url ? (
                            <img
                              src={item.local_image_url || item.image_url || ""}
                              alt={item.title}
                              loading="lazy"
                              className="h-full w-full object-contain"
                            />
                          ) : (
                            <Package className="h-5 w-5 text-[var(--ink-muted)]" aria-hidden="true" />
                          )}
                        </div>
                        <div className="min-w-0">
                          <div className="font-semibold text-[13px] text-[var(--ink-primary)] leading-snug line-clamp-2">
                            {item.title}
                          </div>
                          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[var(--ink-muted)]">
                            {item.brand && (
                              <span className="font-medium text-[var(--ink-secondary)]">
                                {item.brand}
                              </span>
                            )}
                            {item.is_high_priority && (
                              <span className="rounded border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-1.5 py-0.2 font-semibold text-[var(--emerald-signal)]">
                                RAM/GPU
                              </span>
                            )}
                            {item.category_name && <span>{item.category_name}</span>}
                            {item.promo_type && (
                              <span className="rounded border border-[var(--amber-border)] bg-[var(--amber-soft)] px-1.5 py-0.2 text-[var(--amber-signal)] font-medium">
                                Promo {item.promo_min_qty > 1 ? `${item.promo_min_qty}+ u.` : "1u"}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    </td>

                    <td className="px-4 py-3 align-top text-right font-mono tabular-nums text-[var(--ink-muted)]">
                      {item.price_regular !== null ? `$${item.price_regular.toFixed(2)}` : "S/D"}
                    </td>

                    <td className="px-4 py-3 align-top text-right font-mono text-[13px] font-bold tabular-nums text-[var(--ink-primary)]">
                      {item.effective_price !== null ? `$${item.effective_price.toFixed(2)}` : "S/D"}
                    </td>

                    <td className="px-4 py-3 align-top text-right font-mono tabular-nums">
                      <span
                        className={
                          item.stock_arequipa > 0
                            ? "inline-block rounded border border-[var(--hub-aqp-border)] bg-[var(--hub-aqp-soft)] px-1.5 py-0.5 font-semibold text-[var(--hub-aqp-ink)]"
                            : "text-[var(--ink-muted)]"
                        }
                      >
                        {item.stock_arequipa}
                      </span>
                    </td>

                    <td className="px-4 py-3 align-top text-right font-mono tabular-nums">
                      <span
                        className={
                          item.stock_lima > 0
                            ? "inline-block rounded border border-[var(--hub-lima-border)] bg-[var(--hub-lima-soft)] px-1.5 py-0.5 font-semibold text-[var(--hub-lima-ink)]"
                            : "text-[var(--ink-muted)]"
                        }
                      >
                        {item.stock_lima}
                      </span>
                    </td>

                    <td className="px-4 py-3 align-top text-right">
                      <ScoreBadge score={item.deal_score} compact />
                    </td>

                    <td
                      className="px-4 py-3 align-top text-right"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {item.url ? (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noreferrer"
                          aria-label={`Abrir ${item.dist_sku} en portal`}
                          className="inline-flex rounded border border-[var(--border-subtle)] p-1 text-[var(--ink-muted)] hover:border-[var(--border-strong)] hover:text-[var(--ink-primary)]"
                        >
                          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                        </a>
                      ) : (
                        <span className="text-[var(--ink-muted)]">-</span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Mobile Ledger Stack (< 768px) */}
      <div className="space-y-2.5 md:hidden">
        {loading ? (
          <div className="ledger-frame p-6 text-center text-xs text-[var(--ink-muted)]">
            Consultando catálogo...
          </div>
        ) : (
          items.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setSelectedListingId(item.id)}
              className="ledger-frame w-full p-3.5 text-left space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[11px] font-semibold text-[var(--ink-muted)]">
                  {item.distributor.toUpperCase()} · {item.dist_sku}
                </span>
                <ScoreBadge score={item.deal_score} compact />
              </div>
              <div className="flex items-start gap-3">
                <div className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-md border border-[var(--border-subtle)] bg-white p-1">
                  {item.local_image_url || item.image_url ? (
                    <img
                      src={item.local_image_url || item.image_url || ""}
                      alt={item.title}
                      loading="lazy"
                      className="h-full w-full object-contain"
                    />
                  ) : (
                    <Package className="h-5 w-5 text-[var(--ink-muted)]" aria-hidden="true" />
                  )}
                </div>
                <div className="min-w-0 flex-1 text-sm font-semibold text-[var(--ink-primary)] leading-snug line-clamp-3">
                  {item.title}
                </div>
              </div>
              <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-2 text-xs">
                <span className="font-mono font-bold tabular-nums text-[var(--ink-primary)]">
                  {item.effective_price !== null ? `$${item.effective_price.toFixed(2)}` : "S/D"}
                </span>
                <span className="font-mono tabular-nums text-xs flex items-center gap-2">
                  <span className="font-semibold text-[var(--hub-aqp-ink)]">
                    AQP {item.stock_arequipa}
                  </span>
                  <span className="font-semibold text-[var(--hub-lima-ink)]">
                    LIM {item.stock_lima}
                  </span>
                  {item.stock_other > 0 && (
                    <span className="font-semibold text-[var(--hub-other-ink)]">
                      OTR {item.stock_other}
                    </span>
                  )}
                </span>
              </div>
            </button>
          ))
        )}
      </div>

      {/* Pagination */}
      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-4 text-xs text-[var(--ink-secondary)]">
          <span className="font-mono tabular-nums">
            Página {currentPage} de {pageCount}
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
        onUpdated={() => void loadCatalog()}
      />
    </div>
  );
}
