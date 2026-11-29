"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  BellRing,
  Check,
  CheckCheck,
  MessageSquare,
  Save,
  Send,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { api, AlertRule, SentAlert, SyncStatusResponse } from "@/lib/api";
import { ScoreBadge } from "@/components/ScoreBadge";
import { ProductDetailModal } from "@/components/ProductDetailModal";
import { useWorkspace } from "@/components/AssistantDrawer";

export default function AlertsPage() {
  const { refreshUnread } = useWorkspace();

  const [alerts, setAlerts] = useState<SentAlert[]>([]);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [syncStatus, setSyncStatus] = useState<SyncStatusResponse | null>(null);
  const [integrations, setIntegrations] = useState<{
    openrouter: { configured: boolean; model: string };
    whatsapp: { configured: boolean; recipient_configured: boolean };
  } | null>(null);

  const [loading, setLoading] = useState(true);
  const [savingRuleId, setSavingRuleId] = useState<number | null>(null);
  const [savedBanner, setSavedBanner] = useState<string | null>(null);

  // WhatsApp test panel
  const [waMessage, setWaMessage] = useState(
    "Prueba operativa Argos Desk: alerta de prueba desde panel local."
  );
  const [waRecipient, setWaRecipient] = useState("");
  const [waBusy, setWaBusy] = useState(false);
  const [waResult, setWaResult] = useState<{
    sent: boolean;
    status: string;
    preview?: string;
    error?: unknown;
  } | null>(null);

  const [selectedListingId, setSelectedListingId] = useState<number | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [inbox, rulesRes, integ, sync] = await Promise.all([
        api.getInbox(),
        api.getRules(),
        api.getIntegrations(),
        api.getSyncStatus(),
      ]);
      setAlerts(inbox.items);
      setRules(rulesRes);
      setIntegrations(integ);
      setSyncStatus(sync);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleMarkRead(id: number) {
    await api.markRead(id);
    setAlerts((prev) =>
      prev.map((a) => (a.id === id ? { ...a, is_read: true } : a))
    );
    await refreshUnread();
  }

  function updateLocalRule(id: number, patch: Partial<AlertRule>) {
    setRules((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }

  async function handleSaveRule(rule: AlertRule) {
    setSavingRuleId(rule.id);
    setSavedBanner(null);
    try {
      await api.updateRule(rule.id, {
        name: rule.name,
        min_deal_score: rule.min_deal_score,
        require_arequipa_or_lima: rule.require_arequipa_or_lima,
        unit_deals_only: rule.unit_deals_only,
        channel: rule.channel,
        cooldown_hours: rule.cooldown_hours,
        is_active: rule.is_active,
      });
      setSavedBanner(`Regla "${rule.name}" guardada correctamente.`);
    } finally {
      setSavingRuleId(null);
    }
  }

  async function handleWhatsAppTest(e: React.FormEvent) {
    e.preventDefault();
    if (!waMessage.trim() || waBusy) return;
    setWaBusy(true);
    setWaResult(null);
    try {
      const res = await api.testWhatsApp(waMessage.trim(), waRecipient.trim() || undefined);
      setWaResult(res);
    } catch (err: unknown) {
      setWaResult({
        sent: false,
        status: err instanceof Error ? err.message : "Error en prueba WhatsApp",
      });
    } finally {
      setWaBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-[var(--ink-primary)]">
          Alertas, reglas y canales
        </h1>
        <p className="mt-1 text-sm text-[var(--ink-secondary)]">
          Bandeja de notificaciones disparadas, umbrales de puntuación y estado de integraciones externas.
        </p>
      </div>

      {/* Integrations Status Strip */}
      <section aria-label="Estado de integraciones" className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="ledger-frame p-4">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-[var(--ink-primary)]">Deltron API</span>
            <span
              className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-medium ${
                syncStatus?.deltron.configured
                  ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
                  : "border-[var(--amber-border)] bg-[var(--amber-soft)] text-[var(--amber-signal)]"
              }`}
            >
              {syncStatus?.deltron.configured ? "Activo" : "Sin clave"}
            </span>
          </div>
          <div className="mt-2 font-mono text-xs tabular-nums text-[var(--ink-muted)]">
            {syncStatus
              ? `Cuota catálogo: ${syncStatus.deltron.quota.used_24h}/${syncStatus.deltron.quota.limit_24h} hoy`
              : "Consultando estado..."}
          </div>
        </div>

        <div className="ledger-frame p-4">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-[var(--ink-primary)]">Ingram Micro</span>
            <span
              className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-medium ${
                syncStatus?.ingram.configured
                  ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
                  : "border-[var(--amber-border)] bg-[var(--amber-soft)] text-[var(--amber-signal)]"
              }`}
            >
              {syncStatus?.ingram.configured ? "Credenciales listas" : "Pendiente"}
            </span>
          </div>
          <div className="mt-2 font-mono text-xs text-[var(--ink-muted)]">
            {syncStatus
              ? `Entorno: ${syncStatus.ingram.env} · Cta ${syncStatus.ingram.customer_number || "pendiente"}`
              : "Consultando estado..."}
          </div>
        </div>

        <div className="ledger-frame p-4">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-[var(--ink-primary)]">OpenRouter IA</span>
            <span
              className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-medium ${
                integrations?.openrouter.configured
                  ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-muted)]"
              }`}
            >
              {integrations?.openrouter.configured ? "Configurado" : "Opcional"}
            </span>
          </div>
          <div className="mt-2 truncate font-mono text-xs text-[var(--ink-muted)]">
            {integrations?.openrouter.model || "Modelo sin definir"}
          </div>
        </div>

        <div className="ledger-frame p-4">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-[var(--ink-primary)]">WhatsApp Cloud</span>
            <span
              className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-medium ${
                integrations?.whatsapp.configured
                  ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-muted)]"
              }`}
            >
              {integrations?.whatsapp.configured ? "Conectado" : "Modo vista previa"}
            </span>
          </div>
          <div className="mt-2 text-xs text-[var(--ink-muted)]">
            {integrations?.whatsapp.recipient_configured
              ? "Destinatario configurado en .env"
              : "Sin número destino en .env"}
          </div>
        </div>
      </section>

      {savedBanner && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-4 py-2.5 text-xs font-medium text-[var(--emerald-signal)]"
        >
          <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{savedBanner}</span>
        </div>
      )}

      {/* Two-column Operational Workspace */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Alert Inbox */}
        <section aria-label="Bandeja de alertas" className="lg:col-span-7 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="inline-flex items-center gap-2 text-sm font-semibold text-[var(--ink-primary)]">
              <BellRing className="h-4 w-4 text-[var(--emerald-signal)]" aria-hidden="true" />
              <span>Bandeja de alertas ({alerts.length})</span>
            </h2>
          </div>

          {loading ? (
            <div className="ledger-frame p-8 text-center text-xs text-[var(--ink-muted)]">
              Cargando alertas...
            </div>
          ) : alerts.length === 0 ? (
            <div className="ledger-frame p-8 text-center text-xs text-[var(--ink-muted)]">
              Aún no se han generado alertas bajo las reglas actuales.
            </div>
          ) : (
            <div className="space-y-2.5">
              {alerts.map((alert) => (
                <article
                  key={alert.id}
                  className={`ledger-frame p-4 space-y-2.5 ${
                    alert.is_read ? "opacity-80" : "border-[var(--border-strong)]"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <ScoreBadge score={alert.deal_score} compact />
                      <span className="font-mono text-[11px] uppercase text-[var(--ink-muted)]">
                        {alert.channel}
                      </span>
                      {!alert.is_read && (
                        <span className="rounded bg-[var(--emerald-soft)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--emerald-signal)]">
                          Nueva
                        </span>
                      )}
                    </div>
                    <span className="font-mono text-[11px] text-[var(--ink-muted)]">
                      {new Date(alert.created_at).toLocaleString("es-PE", {
                        day: "2-digit",
                        month: "short",
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </span>
                  </div>

                  <div className="flex items-start justify-between gap-3">
                    <button
                      type="button"
                      onClick={() => setSelectedListingId(alert.listing_id)}
                      className="text-left text-sm font-semibold text-[var(--ink-primary)] hover:text-[var(--emerald-signal)]"
                    >
                      {alert.title}
                    </button>
                    {alert.effective_price !== null && (
                      <span className="shrink-0 font-mono text-sm font-bold tabular-nums text-[var(--ink-primary)]">
                        ${alert.effective_price.toFixed(2)}
                      </span>
                    )}
                  </div>

                  <p className="text-xs leading-relaxed text-[var(--ink-secondary)] whitespace-pre-line">
                    {alert.message_body}
                  </p>

                  {alert.llm_insight && (
                    <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-3 py-2 text-xs text-[var(--ink-secondary)]">
                      <div className="mb-0.5 inline-flex items-center gap-1 font-medium text-[var(--ink-primary)]">
                        <Sparkles className="h-3 w-3 text-[var(--emerald-signal)]" aria-hidden="true" />
                        <span>Nota analítica IA</span>
                      </div>
                      <p>{alert.llm_insight}</p>
                    </div>
                  )}

                  <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-2 text-xs">
                    <button
                      type="button"
                      onClick={() => setSelectedListingId(alert.listing_id)}
                      className="font-medium text-[var(--ink-primary)] hover:text-[var(--emerald-signal)]"
                    >
                      Ver ficha del producto
                    </button>

                    {!alert.is_read ? (
                      <button
                        type="button"
                        onClick={() => void handleMarkRead(alert.id)}
                        className="btn-tactile inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] px-2 py-1 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)]"
                      >
                        <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Marcar leída</span>
                      </button>
                    ) : (
                      <span className="text-[11px] text-[var(--ink-muted)]">
                        Leída
                      </span>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>

        {/* Right: Rule Editor & WhatsApp Test */}
        <aside className="lg:col-span-5 space-y-5">
          {/* Rules */}
          <section aria-label="Reglas de disparo" className="space-y-3">
            <h2 className="inline-flex items-center gap-2 text-sm font-semibold text-[var(--ink-primary)]">
              <ShieldCheck className="h-4 w-4 text-[var(--ink-primary)]" aria-hidden="true" />
              <span>Reglas de alerta</span>
            </h2>

            {rules.map((rule) => (
              <div key={rule.id} className="ledger-frame p-4 space-y-3 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <input
                    type="text"
                    value={rule.name}
                    onChange={(e) =>
                      updateLocalRule(rule.id, { name: e.target.value })
                    }
                    aria-label="Nombre de la regla"
                    className="flex-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-sm font-semibold text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:outline-none"
                  />
                  <button
                    type="button"
                    role="switch"
                    aria-checked={rule.is_active}
                    onClick={() =>
                      updateLocalRule(rule.id, { is_active: !rule.is_active })
                    }
                    className={`btn-tactile rounded-md border px-2.5 py-1.5 font-medium ${
                      rule.is_active
                        ? "border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-muted)]"
                    }`}
                  >
                    {rule.is_active ? "Activa" : "Pausada"}
                  </button>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <label className="space-y-1">
                    <span className="block text-[var(--ink-muted)]">Puntaje mínimo</span>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      value={rule.min_deal_score}
                      onChange={(e) =>
                        updateLocalRule(rule.id, {
                          min_deal_score: Number(e.target.value || 0),
                        })
                      }
                      className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 font-mono text-[var(--ink-primary)]"
                    />
                  </label>

                  <label className="space-y-1">
                    <span className="block text-[var(--ink-muted)]">Enfriamiento (horas)</span>
                    <input
                      type="number"
                      min={1}
                      max={168}
                      value={rule.cooldown_hours}
                      onChange={(e) =>
                        updateLocalRule(rule.id, {
                          cooldown_hours: Number(e.target.value || 1),
                        })
                      }
                      className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 font-mono text-[var(--ink-primary)]"
                    />
                  </label>
                </div>

                <label className="block space-y-1">
                  <span className="block text-[var(--ink-muted)]">Canal de entrega</span>
                  <select
                    value={rule.channel}
                    onChange={(e) =>
                      updateLocalRule(rule.id, {
                        channel: e.target.value as AlertRule["channel"],
                      })
                    }
                    className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[var(--ink-primary)]"
                  >
                    <option value="both">Bandeja web + WhatsApp</option>
                    <option value="in_app">Solo bandeja web</option>
                    <option value="whatsapp">Solo WhatsApp</option>
                  </select>
                </label>

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    role="switch"
                    aria-checked={rule.require_arequipa_or_lima}
                    onClick={() =>
                      updateLocalRule(rule.id, {
                        require_arequipa_or_lima: !rule.require_arequipa_or_lima,
                      })
                    }
                    className={`btn-tactile inline-flex items-center gap-1 rounded border px-2 py-1 ${
                      rule.require_arequipa_or_lima
                        ? "border-[var(--ink-primary)] bg-[var(--bg-well)] text-[var(--ink-primary)] font-medium"
                        : "border-[var(--border-subtle)] text-[var(--ink-muted)]"
                    }`}
                  >
                    {rule.require_arequipa_or_lima && <Check className="h-3 w-3" aria-hidden="true" />}
                    <span>Solo Arequipa o Lima</span>
                  </button>

                  <button
                    type="button"
                    role="switch"
                    aria-checked={rule.unit_deals_only}
                    onClick={() =>
                      updateLocalRule(rule.id, {
                        unit_deals_only: !rule.unit_deals_only,
                      })
                    }
                    className={`btn-tactile inline-flex items-center gap-1 rounded border px-2 py-1 ${
                      rule.unit_deals_only
                        ? "border-[var(--ink-primary)] bg-[var(--bg-well)] text-[var(--ink-primary)] font-medium"
                        : "border-[var(--border-subtle)] text-[var(--ink-muted)]"
                    }`}
                  >
                    {rule.unit_deals_only && <Check className="h-3 w-3" aria-hidden="true" />}
                    <span>Promos desde 1 unidad</span>
                  </button>
                </div>

                <div className="flex justify-end border-t border-[var(--border-subtle)] pt-3">
                  <button
                    type="button"
                    disabled={savingRuleId === rule.id}
                    onClick={() => void handleSaveRule(rule)}
                    className="btn-tactile inline-flex items-center gap-1.5 rounded-md bg-[var(--ink-primary)] px-3 py-1.5 font-medium text-white hover:bg-[#262d28] disabled:opacity-50"
                  >
                    <Save className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{savingRuleId === rule.id ? "Guardando..." : "Guardar regla"}</span>
                  </button>
                </div>
              </div>
            ))}
          </section>

          {/* WhatsApp Preview / Test Box */}
          <section aria-label="Prueba de canal WhatsApp" className="ledger-frame p-4 space-y-3">
            <h2 className="inline-flex items-center gap-2 text-sm font-semibold text-[var(--ink-primary)]">
              <MessageSquare className="h-4 w-4 text-[var(--emerald-signal)]" aria-hidden="true" />
              <span>Simulación y prueba WhatsApp</span>
            </h2>

            <form onSubmit={(e) => void handleWhatsAppTest(e)} className="space-y-3 text-xs">
              <label className="block space-y-1">
                <span className="block text-[var(--ink-muted)]">Número destino (opcional)</span>
                <input
                  type="text"
                  value={waRecipient}
                  onChange={(e) => setWaRecipient(e.target.value)}
                  placeholder="Ej. 51999999999 (usa .env si se deja vacío)"
                  className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 font-mono text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)]"
                />
              </label>

              <label className="block space-y-1">
                <span className="block text-[var(--ink-muted)]">Mensaje de prueba</span>
                <textarea
                  rows={3}
                  value={waMessage}
                  onChange={(e) => setWaMessage(e.target.value)}
                  className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:outline-none"
                />
              </label>

              <button
                type="submit"
                disabled={waBusy}
                className="btn-tactile inline-flex w-full items-center justify-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)] disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{waBusy ? "Enviando prueba..." : "Probar envío WhatsApp"}</span>
              </button>
            </form>

            {waResult && (
              <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] p-3 font-mono text-[11px] text-[var(--ink-secondary)]">
                <div>Estado: {waResult.status}</div>
                {waResult.preview && (
                  <div className="mt-1 whitespace-pre-wrap text-[var(--ink-primary)]">
                    {waResult.preview}
                  </div>
                )}
              </div>
            )}
          </section>
        </aside>
      </div>

      <ProductDetailModal
        listingId={selectedListingId}
        onClose={() => setSelectedListingId(null)}
        onUpdated={() => void loadAll()}
      />
    </div>
  );
}
