"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  Bot,
  ChevronRight,
  Cpu,
  GripVertical,
  Maximize2,
  Minimize2,
  Package,
  RotateCcw,
  Send,
  Sparkles,
  Wrench,
  X,
} from "lucide-react";
import { api, ChatProductItem } from "@/lib/api";

const SESSION_STORAGE_KEY = "argos_desk_chat_session_id";

export interface AssistantContextSku {
  listing_id?: number;
  dist_sku: string;
  title: string;
  effective_price: number | null;
  deal_score: number;
  stock_arequipa: number;
  stock_lima: number;
}

interface WorkspaceContextValue {
  assistantOpen: boolean;
  setAssistantOpen: (open: boolean) => void;
  toggleAssistant: () => void;
  askAboutSku: (sku: AssistantContextSku) => void;
  unreadCount: number;
  refreshUnread: () => Promise<void>;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function useWorkspace() {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error("useWorkspace debe utilizarse dentro de WorkspaceProvider");
  }
  return ctx;
}

interface ChatMessageItem {
  id: string;
  role: "assistant" | "user";
  text: string;
  timestamp: string;
  rows?: ChatProductItem[];
  sourceLabel?: string;
  usedTools?: string[];
  fallbackReason?: string | null;
}

const WELCOME_MESSAGE: ChatMessageItem = {
  id: "welcome",
  role: "assistant",
  timestamp: "Ahora",
  sourceLabel: "Asistente conectado al backend",
  text: "Pregúntame por ofertas en Arequipa o Lima, comparativas por MPN, estado de cuota Deltron o análisis de promociones por unidad.",
};

const QUICK_PROMPTS = [
  "Top ofertas unitarias en Arequipa",
  "Resumen general de stock y precios",
  "Comparar laptops Lenovo o HP disponibles",
  "Cuál es el estado actual de cuota Deltron",
];

function formatUsd(val: number | null | undefined): string {
  if (val === null || val === undefined) return "S/D";
  return `$${val.toFixed(2)}`;
}

function renderInlineMarkdown(line: string): React.ReactNode[] {
  const tokens = line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return (
        <strong key={i} className="font-semibold text-[var(--ink-primary)]">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return (
        <code
          key={i}
          className="rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1 py-0.5 font-mono text-[11px] text-[var(--ink-primary)]"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

function FormattedReply({ text }: { text: string }) {
  const lines = text.split(/\r?\n/);
  return (
    <div className="space-y-1.5">
      {lines.map((rawLine, idx) => {
        const line = rawLine.trim();
        if (!line) return <div key={idx} className="h-1" />;
        if (line.startsWith("- ") || line.startsWith("* ")) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--emerald-signal)]" />
              <span>{renderInlineMarkdown(line.slice(2))}</span>
            </div>
          );
        }
        return <p key={idx}>{renderInlineMarkdown(line)}</p>;
      })}
    </div>
  );
}

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [activeSku, setActiveSku] = useState<AssistantContextSku | null>(null);
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);

  const refreshUnread = useCallback(async () => {
    try {
      const inbox = await api.getInbox();
      setUnreadCount(inbox.unread_count);
    } catch {
      // Backend unreachable silently handled
    }
  }, []);

  useEffect(() => {
    void refreshUnread();
  }, [refreshUnread]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setAssistantOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const toggleAssistant = useCallback(() => {
    setAssistantOpen((prev) => !prev);
  }, []);

  const askAboutSku = useCallback((sku: AssistantContextSku) => {
    setActiveSku(sku);
    setPendingPrompt(`Analizar ${sku.dist_sku}: ${sku.title}`);
    setAssistantOpen(true);
  }, []);

  return (
    <WorkspaceContext.Provider
      value={{
        assistantOpen,
        setAssistantOpen,
        toggleAssistant,
        askAboutSku,
        unreadCount,
        refreshUnread,
      }}
    >
      {children}
      <AssistantDrawer
        open={assistantOpen}
        onClose={() => setAssistantOpen(false)}
        activeSku={activeSku}
        onClearSku={() => setActiveSku(null)}
        pendingPrompt={pendingPrompt}
        onConsumePendingPrompt={() => setPendingPrompt(null)}
      />
    </WorkspaceContext.Provider>
  );
}

interface AssistantDrawerProps {
  open: boolean;
  onClose: () => void;
  activeSku: AssistantContextSku | null;
  onClearSku: () => void;
  pendingPrompt: string | null;
  onConsumePendingPrompt: () => void;
}

function AssistantDrawer({
  open,
  onClose,
  activeSku,
  onClearSku,
  pendingPrompt,
  onConsumePendingPrompt,
}: AssistantDrawerProps) {
  const [drawerWidth, setDrawerWidth] = useState(440);
  const [expanded, setExpanded] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [openrouterStatus, setOpenrouterStatus] = useState<{
    configured: boolean;
    model: string;
  } | null>(null);

  const [messages, setMessages] = useState<ChatMessageItem[]>([WELCOME_MESSAGE]);

  const inputRef = useRef<HTMLInputElement>(null);
  const backdropRef = useRef<HTMLDivElement>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);
  const scrollEndRef = useRef<HTMLDivElement>(null);
  const draggingRef = useRef(false);
  const loadedHistoryRef = useRef(false);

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
    if (!open) return;
    api
      .getIntegrations()
      .then((res) => setOpenrouterStatus(res.openrouter))
      .catch(() => null);

    if (!loadedHistoryRef.current) {
      loadedHistoryRef.current = true;
      const savedSid = window.localStorage.getItem(SESSION_STORAGE_KEY);
      if (savedSid) {
        setSessionId(savedSid);
        api
          .getChatSession(savedSid)
          .then((sess) => {
            if (sess.messages.length > 0) {
              setMessages(
                sess.messages.map((m) => ({
                  id: `db-${m.id}`,
                  role: m.role,
                  text: m.content,
                  timestamp: new Date(m.created_at).toLocaleTimeString("es-PE", {
                    hour: "2-digit",
                    minute: "2-digit",
                  }),
                  rows: m.products,
                  usedTools: m.used_tools,
                  sourceLabel:
                    m.role === "assistant"
                      ? m.mode === "openrouter"
                        ? `OpenRouter · ${m.model || "IA"}`
                        : "Motor local PostgreSQL"
                      : undefined,
                }))
              );
            }
          })
          .catch(() => {
            window.localStorage.removeItem(SESSION_STORAGE_KEY);
            setSessionId(null);
          });
      }
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") handleSafeClose();
    };
    window.addEventListener("keydown", onKeyDown);
    const timer = window.setTimeout(() => {
      inputRef.current?.focus();
    }, 180);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open || !pendingPrompt) return;
    const text = pendingPrompt;
    onConsumePendingPrompt();
    void handleSend(text);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, pendingPrompt]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  useEffect(() => {
    const onPointerMove = (e: PointerEvent) => {
      if (!draggingRef.current) return;
      const nextWidth = Math.min(720, Math.max(360, window.innerWidth - e.clientX));
      setDrawerWidth(nextWidth);
      setExpanded(nextWidth > 560);
    };
    const onPointerUp = () => {
      draggingRef.current = false;
      document.body.style.userSelect = "";
    };
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    return () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
    };
  }, []);

  async function handleSend(rawText?: string) {
    const query = (rawText ?? input).trim();
    if (!query || busy) return;
    if (!rawText) setInput("");

    const nowLabel = new Date().toLocaleTimeString("es-PE", {
      hour: "2-digit",
      minute: "2-digit",
    });

    setMessages((prev) => [
      ...prev,
      {
        id: `u-${Date.now()}`,
        role: "user",
        text: query,
        timestamp: nowLabel,
      },
    ]);
    setBusy(true);

    try {
      const resp = await api.sendChat({
        session_id: sessionId,
        message: query,
        context_listing_id: activeSku?.listing_id ?? null,
        context_sku: activeSku?.dist_sku ?? null,
      });

      if (resp.session_id && resp.session_id !== sessionId) {
        setSessionId(resp.session_id);
        window.localStorage.setItem(SESSION_STORAGE_KEY, resp.session_id);
      }

      setMessages((prev) => [
        ...prev,
        {
          id: `a-${resp.message_id}`,
          role: "assistant",
          timestamp: new Date(resp.created_at).toLocaleTimeString("es-PE", {
            hour: "2-digit",
            minute: "2-digit",
          }),
          text: resp.reply,
          rows: resp.products,
          usedTools: resp.used_tools,
          fallbackReason: resp.fallback_reason,
          sourceLabel:
            resp.mode === "openrouter"
              ? `OpenRouter · ${resp.model}`
              : "Motor herramientas PostgreSQL",
        },
      ]);
    } catch (err: unknown) {
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: "assistant",
          timestamp: nowLabel,
          sourceLabel: "Error de consulta",
          text:
            err instanceof Error
              ? `No pude procesar la consulta: ${err.message}`
              : "Error inesperado consultando el asistente.",
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  async function handleResetConversation() {
    if (sessionId) {
      await api.deleteChatSession(sessionId).catch(() => null);
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
      setSessionId(null);
    }
    onClearSku();
    setMessages([
      {
        ...WELCOME_MESSAGE,
        id: `welcome-${Date.now()}`,
        sourceLabel: "Sesión reiniciada",
      },
    ]);
  }

  function toggleExpandWidth() {
    if (expanded) {
      setDrawerWidth(440);
      setExpanded(false);
    } else {
      setDrawerWidth(640);
      setExpanded(true);
    }
  }

  return (
    <div
      ref={backdropRef}
      data-open={open}
      aria-hidden={!open}
      className="overlay-backdrop fixed inset-0 z-50 flex justify-end bg-[#141815]/20"
      onClick={handleSafeClose}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Asistente operativo de compras"
        data-open={open}
        style={{ "--drawer-w": `${drawerWidth}px` } as React.CSSProperties}
        className="drawer-sheet-right relative flex h-full w-full flex-col border-l border-[var(--border-subtle)] bg-[var(--bg-surface)] md:w-[var(--drawer-w)]"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          aria-label="Ajustar ancho del panel del asistente"
          onPointerDown={() => {
            draggingRef.current = true;
            document.body.style.userSelect = "none";
          }}
          className="hidden md:flex absolute -left-2 top-0 bottom-0 w-3 cursor-col-resize items-center justify-center group"
        >
          <span className="flex h-10 w-3 items-center justify-center rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--ink-muted)] opacity-0 group-hover:opacity-100 transition-opacity">
            <GripVertical className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
        </button>

        {/* Drawer Header */}
        <div className="flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-5 py-3.5">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)] text-[var(--ink-primary)]">
              <Bot className="h-4 w-4" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <h2 className="text-sm font-semibold text-[var(--ink-primary)] truncate">
                Asistente de compras
              </h2>
              <div className="flex items-center gap-1.5 text-xs text-[var(--ink-muted)]">
                <span
                  className={`inline-block h-1.5 w-1.5 rounded-full ${
                    openrouterStatus?.configured
                      ? "bg-[var(--emerald-signal)]"
                      : "bg-[var(--amber-signal)]"
                  }`}
                />
                <span className="truncate font-mono text-[11px]">
                  {openrouterStatus?.configured
                    ? `OpenRouter · ${openrouterStatus.model}`
                    : "Herramientas SQL activas · Falta OPENROUTER_API_KEY"}
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => void handleResetConversation()}
              title="Nueva conversación"
              aria-label="Nueva conversación"
              className="btn-tactile rounded-md p-1.5 text-[var(--ink-muted)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)]"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={toggleExpandWidth}
              title={expanded ? "Compactar panel" : "Ampliar panel"}
              aria-label={expanded ? "Compactar panel" : "Ampliar panel"}
              className="hidden md:inline-flex btn-tactile rounded-md p-1.5 text-[var(--ink-muted)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)]"
            >
              {expanded ? (
                <Minimize2 className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Maximize2 className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
            <button
              type="button"
              onClick={handleSafeClose}
              title="Cerrar asistente (Esc)"
              aria-label="Cerrar asistente"
              className="btn-tactile rounded-md p-1.5 text-[var(--ink-muted)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Backend Status Strip */}
        <div className="border-b border-[var(--border-subtle)] bg-[var(--bg-well)] px-5 py-2 text-[11px] text-[var(--ink-secondary)] flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 min-w-0">
            <Cpu className="h-3.5 w-3.5 shrink-0 text-[var(--emerald-signal)]" aria-hidden="true" />
            <span className="truncate">
              {openrouterStatus?.configured
                ? "Tool-calling directo sobre inventario, precios históricos y cuotas."
                : "Conectado a PostgreSQL con respaldo local hasta agregar OPENROUTER_API_KEY en .env."}
            </span>
          </div>
          <span className="shrink-0 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[var(--ink-primary)]">
            {openrouterStatus?.configured ? "OpenRouter" : "Modo Local"}
          </span>
        </div>

        {/* Active SKU Pill */}
        {activeSku && (
          <div className="border-b border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-5 py-2 flex items-center justify-between gap-2 text-xs">
            <div className="min-w-0">
              <span className="font-mono font-semibold text-[var(--emerald-signal)]">
                {activeSku.dist_sku}
              </span>
              <span className="ml-2 text-[var(--ink-primary)] truncate">
                {activeSku.title}
              </span>
            </div>
            <button
              type="button"
              onClick={onClearSku}
              aria-label="Quitar SKU de contexto"
              className="shrink-0 rounded p-0.5 text-[var(--emerald-signal)] hover:bg-[var(--emerald-border)]/40"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        )}

        {/* Messages Feed */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4 bg-[var(--bg-canvas)]/50">
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
            >
              <div
                className={`max-w-[95%] rounded-lg px-3.5 py-2.5 text-[13.5px] leading-relaxed ${
                  msg.role === "user"
                    ? "bg-[var(--ink-primary)] text-white"
                    : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--ink-primary)]"
                }`}
              >
                {msg.sourceLabel && msg.role === "assistant" && (
                  <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] font-medium text-[var(--ink-muted)]">
                    <span className="inline-flex items-center gap-1.5">
                      <Sparkles className="h-3 w-3 text-[var(--emerald-signal)]" aria-hidden="true" />
                      <span>{msg.sourceLabel}</span>
                    </span>
                    {msg.usedTools && msg.usedTools.length > 0 && (
                      <span className="inline-flex items-center gap-1 font-mono text-[10px] text-[var(--ink-muted)]">
                        <Wrench className="h-2.5 w-2.5" aria-hidden="true" />
                        <span>{msg.usedTools.join(", ")}</span>
                      </span>
                    )}
                  </div>
                )}

                {msg.role === "assistant" ? (
                  <FormattedReply text={msg.text} />
                ) : (
                  <p>{msg.text}</p>
                )}

                {msg.fallbackReason && (
                  <div className="mt-2 rounded border border-[var(--amber-border)] bg-[var(--amber-soft)] px-2.5 py-1 text-[11px] text-[var(--amber-signal)]">
                    {msg.fallbackReason}
                  </div>
                )}

                {msg.rows && msg.rows.length > 0 && (
                  <div className="chat-table-scroll mt-3">
                    <table>
                      <thead>
                        <tr className="bg-[var(--bg-well)] text-[var(--ink-secondary)]">
                          <th>Producto</th>
                          <th className="text-right">Precio</th>
                          <th className="text-right">AQP / LIM</th>
                          <th className="text-right">Puntaje</th>
                        </tr>
                      </thead>
                      <tbody>
                        {msg.rows.map((r) => {
                          const thumb = r.local_image_url || r.image_url;
                          return (
                            <tr key={r.id}>
                              <td>
                                <div className="flex items-center gap-2">
                                  <div className="flex h-7 w-7 shrink-0 items-center justify-center overflow-hidden rounded border border-[var(--border-subtle)] bg-[var(--bg-well)]">
                                    {thumb ? (
                                      <img
                                        src={thumb}
                                        alt=""
                                        className="h-full w-full object-contain"
                                        loading="lazy"
                                      />
                                    ) : (
                                      <Package className="h-3.5 w-3.5 text-[var(--ink-muted)]" aria-hidden="true" />
                                    )}
                                  </div>
                                  <div className="min-w-0">
                                    <div
                                      className="max-w-[165px] truncate font-medium text-[var(--ink-primary)]"
                                      title={r.title}
                                    >
                                      {r.title}
                                    </div>
                                    <div className="font-mono text-[10px] text-[var(--ink-muted)]">
                                      {r.dist_sku}
                                    </div>
                                  </div>
                                </div>
                              </td>
                              <td className="text-right font-mono tabular-nums font-medium">
                                {formatUsd(r.effective_price)}
                              </td>
                              <td className="text-right font-mono tabular-nums text-[var(--ink-secondary)]">
                                {r.stock_arequipa}/{r.stock_lima}
                              </td>
                              <td className="text-right font-mono tabular-nums font-semibold text-[var(--emerald-signal)]">
                                {r.deal_score}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
              <span className="mt-1 px-1 text-[11px] text-[var(--ink-muted)]">
                {msg.timestamp}
              </span>
            </div>
          ))}

          {busy && (
            <div className="flex items-start">
              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2.5 text-xs text-[var(--ink-muted)]">
                Ejecutando herramientas y preparando respuesta...
              </div>
            </div>
          )}
          <div ref={scrollEndRef} />
        </div>

        {/* Quick Prompt Chips */}
        <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 pt-3 pb-2">
          <div className="mb-2 text-[11px] font-medium text-[var(--ink-muted)]">
            Consultas rápidas
          </div>
          <div className="flex flex-wrap gap-1.5">
            {QUICK_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                disabled={busy}
                onClick={() => void handleSend(prompt)}
                className="btn-tactile inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] px-2.5 py-1 text-xs text-[var(--ink-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--ink-primary)] disabled:opacity-50"
              >
                <ChevronRight className="h-3 w-3 shrink-0" aria-hidden="true" />
                <span>{prompt}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Input Form */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleSend();
          }}
          className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 flex items-center gap-2"
        >
          <input
            ref={inputRef}
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Pregunta por precios, MPN, stock en AQP o cuotas..."
            className="flex-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-sm text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || !input.trim()}
            aria-label="Enviar consulta al asistente"
            className="btn-tactile inline-flex h-9 items-center justify-center gap-1.5 rounded-md bg-[var(--ink-primary)] px-3.5 text-sm font-medium text-white hover:bg-[#262d28] disabled:opacity-40"
          >
            <Send className="h-4 w-4" aria-hidden="true" />
            <span>Enviar</span>
          </button>
        </form>
      </aside>
    </div>
  );
}
