"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { usePathname, useRouter } from "next/navigation";
import {
  ArrowUpRight,
  Bell,
  Bot,
  Check,
  ChevronRight,
  Cpu,
  Eye,
  Filter,
  GripVertical,
  Maximize2,
  Minimize2,
  Package,
  Pin,
  RefreshCw,
  RotateCcw,
  Send,
  SlidersHorizontal,
  Sparkles,
  Wrench,
  X,
} from "lucide-react";
import { api, ChatActionItem, ChatProductItem } from "@/lib/api";
import { ScoreBadge } from "@/components/ScoreBadge";

const SESSION_STORAGE_KEY = "argos_desk_chat_session_id";
export const PENDING_UI_ACTION_KEY = "argos_pending_ui_action";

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
  actions?: ChatActionItem[];
  sourceLabel?: string;
  usedTools?: string[];
  toolLabels?: Record<string, string>;
  fallbackReason?: string | null;
}

const WELCOME_MESSAGE: ChatMessageItem = {
  id: "welcome",
  role: "assistant",
  timestamp: "Ahora",
  sourceLabel: "Copiloto conectado a PostgreSQL y Deltron",
  text: "Pregúntame por RAM/tarjetas gráficas, ofertas unitarias en Arequipa o Lima, comparativas por MPN, verificación de stock **en vivo** o alertas y cuotas.",
};

const QUICK_PROMPTS = [
  "Top RAM y Gráficas en Arequipa",
  "¿Qué novedades hubo hoy vs ayer?",
  "Ofertas unitarias destacadas (60+)",
  "¿Qué preferencias aprendiste de mí?",
  "Estado de alertas y cuota Deltron",
];

const TOOL_LABELS: Record<string, string> = {
  search_deals: "Búsqueda BD",
  get_product_detail: "Ficha técnica",
  get_daily_changes: "Novedades vs ayer",
  compare_products: "Comparativa",
  get_inventory_summary: "Resumen inventario",
  get_sync_and_quota_status: "Cuota Deltron",
  verify_product_live: "Consulta en vivo",
  get_alerts_and_rules: "Alertas y reglas",
  toggle_or_update_alert_rule: "Edición de regla",
  recover_product_image: "Foto WebP",
  suggest_dashboard_filter: "Filtro en portada",
  get_user_preference_profile: "Perfil aprendido",
};

function formatUsd(val: number | null | undefined): string {
  if (val === null || val === undefined) return "S/D";
  return `$${val.toFixed(2)}`;
}

function renderInlineMarkdown(line: string): React.ReactNode[] {
  // Split inline code, bold, italic, and safe markdown links
  const tokens = line.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^)]+\)|\*[^*]+\*)/g);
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
    const linkMatch = /^\[([^\]]+)\]\((https?:\/\/[^)]+)\)$/.exec(tok);
    if (linkMatch) {
      return (
        <a
          key={i}
          href={linkMatch[2]}
          target="_blank"
          rel="noreferrer"
          className="font-medium text-[var(--emerald-signal)] underline hover:opacity-80"
        >
          {linkMatch[1]}
        </a>
      );
    }
    if (tok.startsWith("*") && tok.endsWith("*") && tok.length > 2) {
      return (
        <em key={i} className="italic">
          {tok.slice(1, -1)}
        </em>
      );
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

function splitTableCells(rowLine: string): string[] {
  const trimmed = rowLine.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
}

function isTableDelimiterRow(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|") || !trimmed.includes("-")) return false;
  const cells = splitTableCells(trimmed);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function parseTableAlignments(line: string): Array<"left" | "center" | "right"> {
  return splitTableCells(line).map((c) => {
    if (c.startsWith(":") && c.endsWith(":")) return "center";
    if (c.endsWith(":")) return "right";
    return "left";
  });
}

function preprocessMarkdown(rawText: string): string[] {
  // Collapse blank lines between Markdown table rows so malformed LLM tables render cleanly
  const lines = rawText.replace(/\r\n/g, "\n").split("\n");
  const normalized: string[] = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (
      !line.trim() &&
      normalized.length > 0 &&
      normalized[normalized.length - 1].trim().startsWith("|") &&
      i + 1 < lines.length &&
      lines[i + 1].trim().startsWith("|")
    ) {
      continue;
    }
    normalized.push(line);
  }
  return normalized;
}

function FormattedReply({ text }: { text: string }) {
  const lines = preprocessMarkdown(text);
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let blockKey = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trim();

    if (!line) {
      i++;
      continue;
    }

    // Fenced code block
    if (line.startsWith("```")) {
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length) i++;
      blocks.push(
        <pre
          key={blockKey++}
          className="overflow-x-auto rounded-md border border-[var(--border-subtle)] bg-[var(--bg-well)] p-2.5 font-mono text-[11px] text-[var(--ink-primary)]"
        >
          <code>{codeLines.join("\n")}</code>
        </pre>
      );
      continue;
    }

    // Markdown table block (header + delimiter + body rows)
    if (line.startsWith("|") && i + 1 < lines.length && isTableDelimiterRow(lines[i + 1])) {
      const headers = splitTableCells(line);
      const alignments = parseTableAlignments(lines[i + 1]);
      i += 2;
      const bodyRows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        bodyRows.push(splitTableCells(lines[i]));
        i++;
      }

      blocks.push(
        <div key={blockKey++} className="chat-table-scroll my-2">
          <table>
            <thead>
              <tr className="bg-[var(--bg-well)] text-[var(--ink-secondary)]">
                {headers.map((h, ci) => (
                  <th
                    key={ci}
                    className={
                      alignments[ci] === "right"
                        ? "text-right"
                        : alignments[ci] === "center"
                          ? "text-center"
                          : "text-left"
                    }
                  >
                    {renderInlineMarkdown(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {bodyRows.map((row, ri) => (
                <tr key={ri} className="hover:bg-[var(--bg-hover)]">
                  {headers.map((_, ci) => (
                    <td
                      key={ci}
                      className={
                        alignments[ci] === "right"
                          ? "text-right font-mono tabular-nums"
                          : alignments[ci] === "center"
                            ? "text-center"
                            : "text-left"
                      }
                    >
                      {renderInlineMarkdown(row[ci] ?? "")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Horizontal divider
    if (/^-{3,}$/.test(line)) {
      blocks.push(<hr key={blockKey++} className="border-[var(--border-subtle)] my-2" />);
      i++;
      continue;
    }

    // Headings
    const headingMatch = /^(#{1,3})\s+(.+)$/.exec(line);
    if (headingMatch) {
      const level = headingMatch[1].length;
      blocks.push(
        <div
          key={blockKey++}
          className={`font-semibold text-[var(--ink-primary)] ${
            level === 1 ? "text-sm mt-2" : "text-[13px] mt-1.5"
          }`}
        >
          {renderInlineMarkdown(headingMatch[2])}
        </div>
      );
      i++;
      continue;
    }

    // Blockquote
    if (line.startsWith("> ")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith("> ")) {
        quoteLines.push(lines[i].trim().slice(2));
        i++;
      }
      blocks.push(
        <blockquote
          key={blockKey++}
          className="border-l-2 border-[var(--emerald-signal)] bg-[var(--emerald-soft)]/50 pl-2.5 py-1 text-xs text-[var(--ink-secondary)] rounded-r"
        >
          {renderInlineMarkdown(quoteLines.join(" "))}
        </blockquote>
      );
      continue;
    }

    // Bullet list
    if (line.startsWith("- ") || line.startsWith("* ")) {
      const listItems: string[] = [];
      while (
        i < lines.length &&
        (lines[i].trim().startsWith("- ") || lines[i].trim().startsWith("* "))
      ) {
        listItems.push(lines[i].trim().slice(2));
        i++;
      }
      blocks.push(
        <ul key={blockKey++} className="space-y-1 pl-1">
          {listItems.map((itemText, li) => (
            <li key={li} className="flex items-start gap-2">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--emerald-signal)]" />
              <span>{renderInlineMarkdown(itemText)}</span>
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Numbered list
    if (/^\d+\.\s+/.test(line)) {
      const olItems: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        olItems.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
        i++;
      }
      blocks.push(
        <ol key={blockKey++} className="space-y-1 pl-4 list-decimal">
          {olItems.map((itemText, li) => (
            <li key={li} className="text-[var(--ink-primary)]">
              {renderInlineMarkdown(itemText)}
            </li>
          ))}
        </ol>
      );
      continue;
    }

    // Regular paragraph
    blocks.push(
      <p key={blockKey++} className="leading-relaxed">
        {renderInlineMarkdown(line)}
      </p>
    );
    i++;
  }

  return <div className="space-y-2">{blocks}</div>;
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
        onSelectSku={(sku) => setActiveSku(sku)}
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
  onSelectSku: (sku: AssistantContextSku) => void;
  onClearSku: () => void;
  pendingPrompt: string | null;
  onConsumePendingPrompt: () => void;
}

function AssistantDrawer({
  open,
  onClose,
  activeSku,
  onSelectSku,
  onClearSku,
  pendingPrompt,
  onConsumePendingPrompt,
}: AssistantDrawerProps) {
  const router = useRouter();
  const pathname = usePathname();
  const [drawerWidth, setDrawerWidth] = useState(460);
  const [expanded, setExpanded] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [liveBusyId, setLiveBusyId] = useState<number | null>(null);
  const [liveUpdatedIds, setLiveUpdatedIds] = useState<Record<number, boolean>>({});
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
                  actions: m.actions,
                  usedTools: m.used_tools,
                  toolLabels: m.tool_labels,
                  sourceLabel:
                    m.role === "assistant"
                      ? m.mode === "openrouter"
                        ? `OpenRouter · ${m.model || "IA"}`
                        : "Motor herramientas PostgreSQL"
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

  function dispatchOrQueueHomeAction(eventName: string, detail: Record<string, unknown>) {
    if (pathname !== "/") {
      window.sessionStorage.setItem(
        PENDING_UI_ACTION_KEY,
        JSON.stringify({ eventName, detail })
      );
      handleSafeClose();
      router.push("/");
      return;
    }
    window.dispatchEvent(new CustomEvent(eventName, { detail }));
  }

  function executeUiAction(action: ChatActionItem) {
    if (action.type === "open_sku") {
      const listingId = Number(action.payload?.listing_id);
      if (listingId) {
        handleSafeClose();
        dispatchOrQueueHomeAction("argos:open-listing", { listingId });
      }
      return;
    }
    if (action.type === "apply_filter") {
      handleSafeClose();
      dispatchOrQueueHomeAction("argos:apply-filter", action.payload || {});
      return;
    }
    if (action.type === "open_sync_modal") {
      handleSafeClose();
      dispatchOrQueueHomeAction("argos:open-sync", {});
      return;
    }
    if (action.type === "refresh_dashboard") {
      window.dispatchEvent(new CustomEvent("argos:data-updated"));
      return;
    }
    if (action.type === "navigate") {
      const href = String(action.payload?.href || "/");
      handleSafeClose();
      router.push(href);
      return;
    }
    if (action.type === "send_prompt") {
      const prompt = String(action.payload?.prompt || "");
      if (prompt) void handleSend(prompt);
    }
  }

  async function handleCardLiveCheck(product: ChatProductItem) {
    if (liveBusyId !== null) return;
    setLiveBusyId(product.id);
    try {
      const res = await api.refreshLiveSku(product.id);
      const live = res.live || {};
      const detail = await api.getListingDetail(product.id).catch(() => null);
      const updatedItem = detail?.item;

      setMessages((prev) =>
        prev.map((m) => {
          if (!m.rows) return m;
          return {
            ...m,
            rows: m.rows.map((row) =>
              row.id !== product.id
                ? row
                : {
                    ...row,
                    effective_price:
                      updatedItem?.effective_price ??
                      (typeof live.price_promo === "number" ? live.price_promo : row.effective_price),
                    price_regular:
                      updatedItem?.price_regular ??
                      (typeof live.price_regular === "number" ? live.price_regular : row.price_regular),
                    stock_arequipa:
                      updatedItem?.stock_arequipa ??
                      (typeof live.stock_arequipa === "number" ? live.stock_arequipa : row.stock_arequipa),
                    stock_lima:
                      updatedItem?.stock_lima ??
                      (typeof live.stock_lima === "number" ? live.stock_lima : row.stock_lima),
                    stock_total:
                      updatedItem?.stock_total ??
                      (typeof live.stock_total === "number" ? live.stock_total : row.stock_total),
                    deal_score: updatedItem?.deal_score ?? row.deal_score,
                  }
            ),
          };
        })
      );
      setLiveUpdatedIds((prev) => ({ ...prev, [product.id]: true }));
      void api
        .trackInteraction({
          listing_id: product.id,
          event_type: "live_verify",
          metadata: { source: "assistant_card" },
        })
        .then(() => {
          window.dispatchEvent(new CustomEvent("argos:preference-updated"));
        })
        .catch(() => null);
      window.dispatchEvent(new CustomEvent("argos:data-updated"));
    } catch (err: unknown) {
      const msgText =
        err instanceof Error ? err.message : "Error al consultar precio y stock en vivo.";
      setMessages((prev) => [
        ...prev,
        {
          id: `live-err-${Date.now()}`,
          role: "assistant",
          timestamp: new Date().toLocaleTimeString("es-PE", {
            hour: "2-digit",
            minute: "2-digit",
          }),
          sourceLabel: "Consulta en vivo",
          text: `No se pudo verificar \`${product.dist_sku}\` en vivo: ${msgText}`,
        },
      ]);
    } finally {
      setLiveBusyId(null);
    }
  }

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

      if (
        resp.used_tools?.some((t) =>
          ["verify_product_live", "recover_product_image", "toggle_or_update_alert_rule"].includes(t)
        )
      ) {
        window.dispatchEvent(new CustomEvent("argos:data-updated"));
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
          actions: resp.actions,
          usedTools: resp.used_tools,
          toolLabels: resp.tool_labels,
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
      setDrawerWidth(460);
      setExpanded(false);
    } else {
      setDrawerWidth(660);
      setExpanded(true);
    }
  }

  return (
    <div
      ref={backdropRef}
      data-open={open}
      aria-hidden={!open}
      className="overlay-backdrop fixed inset-0 z-50 flex justify-end bg-[#141815]/25"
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
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[var(--emerald-border)] bg-[var(--emerald-soft)] text-[var(--emerald-signal)]">
              <Bot className="h-4 w-4" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <h2 className="text-sm font-semibold text-[var(--ink-primary)] truncate">
                Copiloto Argos Desk
              </h2>
              <div className="flex items-center gap-1.5 text-xs text-[var(--ink-muted)]">
                <span
                  className={`inline-block h-1.5 w-1.5 rounded-full ${
                    openrouterStatus?.configured
                      ? "bg-[var(--emerald-signal)] animate-live-dot"
                      : "bg-[var(--amber-signal)]"
                  }`}
                />
                <span className="truncate font-mono text-[11px]">
                  {openrouterStatus?.configured
                    ? `OpenRouter · ${openrouterStatus.model}`
                    : "Herramientas SQL activas · Modo Local"}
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
                ? "11 herramientas activas: búsqueda, en vivo, perfil aprendido y alertas."
                : "Motor local con herramientas SQL y aprendizaje activos."}
            </span>
          </div>
          <span className="shrink-0 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[var(--ink-primary)]">
            {openrouterStatus?.configured ? "OpenRouter" : "Modo Local"}
          </span>
        </div>

        {/* Active SKU Pill */}
        {activeSku && (
          <div className="border-b border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-5 py-2 flex items-center justify-between gap-2 text-xs">
            <div className="min-w-0 flex items-center gap-2">
              <Pin className="h-3.5 w-3.5 shrink-0 text-[var(--emerald-signal)]" aria-hidden="true" />
              <span className="font-mono font-semibold text-[var(--emerald-signal)]">
                {activeSku.dist_sku}
              </span>
              <span className="text-[var(--ink-primary)] truncate">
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
        <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4 bg-[var(--bg-canvas)]/60">
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
            >
              <div
                className={`w-full max-w-[96%] rounded-xl px-3.5 py-3 text-[13.5px] leading-relaxed ${
                  msg.role === "user"
                    ? "bg-[var(--ink-primary)] text-white ml-auto w-auto"
                    : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-sm"
                }`}
              >
                {msg.sourceLabel && msg.role === "assistant" && (
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-1.5 border-b border-[var(--border-subtle)] pb-1.5 text-[11px]">
                    <span className="inline-flex items-center gap-1.5 font-medium text-[var(--ink-secondary)]">
                      <Sparkles className="h-3 w-3 text-[var(--emerald-signal)]" aria-hidden="true" />
                      <span>{msg.sourceLabel}</span>
                    </span>
                    {msg.usedTools && msg.usedTools.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1">
                        {msg.usedTools.map((toolName) => (
                          <span
                            key={toolName}
                            className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--ink-secondary)]"
                          >
                            <Wrench className="h-2.5 w-2.5 text-[var(--emerald-signal)]" aria-hidden="true" />
                            <span>{msg.toolLabels?.[toolName] || TOOL_LABELS[toolName] || toolName}</span>
                          </span>
                        ))}
                      </div>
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

                {/* Interactive Tool-Backed Product Mini-Cards */}
                {msg.rows && msg.rows.length > 0 && (
                  <div className="mt-3 space-y-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                      Productos encontrados ({msg.rows.length})
                    </div>
                    {msg.rows.map((r) => {
                      const thumb = r.local_image_url || r.image_url;
                      const isLiveBusy = liveBusyId === r.id;
                      const wasLiveUpdated = Boolean(liveUpdatedIds[r.id]);
                      const hasDisc =
                        r.price_regular !== null &&
                        r.effective_price !== null &&
                        r.price_regular > r.effective_price + 0.01;

                      return (
                        <div
                          key={r.id}
                          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-well)]/45 p-2.5 space-y-2 transition-colors hover:border-[var(--border-strong)]"
                        >
                          <div className="flex items-start gap-2.5">
                            <button
                              type="button"
                              onClick={() => executeUiAction({ type: "open_sku", label: "", payload: { listing_id: r.id } })}
                              className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-md border border-[var(--border-subtle)] bg-white p-1"
                              title="Ver ficha completa"
                            >
                              {thumb ? (
                                <img
                                  src={thumb}
                                  alt={r.title}
                                  className="h-full w-full object-contain"
                                  loading="lazy"
                                />
                              ) : (
                                <Package className="h-4 w-4 text-[var(--ink-muted)]" aria-hidden="true" />
                              )}
                            </button>

                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center justify-between gap-1">
                                <div className="flex items-center gap-1 min-w-0">
                                  <ScoreBadge score={r.deal_score} compact />
                                  {typeof r.preference_score === "number" && r.preference_score >= 25 && (
                                    <span
                                      className="rounded border border-[#0f766e]/25 bg-[#f0fdfa] px-1 py-0.2 font-mono text-[10px] font-semibold text-[#115e59] tabular-nums"
                                      title="Afinidad aprendida por tu historial de navegación"
                                    >
                                      Afinidad {Math.round(r.preference_score)}%
                                    </span>
                                  )}
                                  {r.is_high_priority && (
                                    <span className="rounded border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-1 py-0.2 text-[10px] font-semibold text-[var(--emerald-signal)]">
                                      RAM/GPU
                                    </span>
                                  )}
                                  {wasLiveUpdated && (
                                    <span className="inline-flex items-center gap-0.5 rounded bg-[var(--emerald-signal)] px-1.5 py-0.2 text-[10px] font-medium text-white">
                                      <Check className="h-2.5 w-2.5" aria-hidden="true" />
                                      En vivo
                                    </span>
                                  )}
                                </div>
                                <div className="font-mono text-xs font-bold tabular-nums text-[var(--ink-primary)]">
                                  {formatUsd(r.effective_price)}
                                  {hasDisc && (
                                    <span className="ml-1 text-[10px] font-normal text-[var(--ink-muted)] line-through">
                                      {formatUsd(r.price_regular)}
                                    </span>
                                  )}
                                </div>
                              </div>

                              <button
                                type="button"
                                onClick={() => executeUiAction({ type: "open_sku", label: "", payload: { listing_id: r.id } })}
                                className="mt-0.5 block w-full truncate text-left text-xs font-semibold text-[var(--ink-primary)] hover:text-[var(--emerald-signal)]"
                                title={r.title}
                              >
                                {r.title}
                              </button>

                              <div className="mt-0.5 flex flex-wrap items-center justify-between gap-1 font-mono text-[10px] text-[var(--ink-muted)]">
                                <span>
                                  {r.dist_sku}
                                  {r.part_number ? ` · ${r.part_number}` : ""}
                                </span>
                                <span className="tabular-nums text-[var(--ink-secondary)]">
                                  <span className="text-[var(--hub-aqp-ink)]">
                                    AQP <strong>{r.stock_arequipa}</strong>
                                  </span>
                                  {" · "}
                                  <span className="text-[var(--hub-lima-ink)]">
                                    Lima <strong>{r.stock_lima}</strong>
                                  </span>
                                </span>
                              </div>
                            </div>
                          </div>

                          {/* Card Tool Action Row */}
                          <div className="flex flex-wrap items-center gap-1.5 border-t border-[var(--border-subtle)] pt-1.5">
                            <button
                              type="button"
                              onClick={() => executeUiAction({ type: "open_sku", label: "", payload: { listing_id: r.id } })}
                              className="btn-tactile inline-flex items-center gap-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-hover)]"
                            >
                              <Eye className="h-3 w-3 text-[var(--emerald-signal)]" aria-hidden="true" />
                              <span>Ver ficha</span>
                            </button>

                            <button
                              type="button"
                              disabled={isLiveBusy}
                              onClick={() => void handleCardLiveCheck(r)}
                              className="btn-tactile inline-flex items-center gap-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-hover)] disabled:opacity-50"
                            >
                              <RefreshCw className={`h-3 w-3 ${isLiveBusy ? "animate-spin" : ""}`} aria-hidden="true" />
                              <span>{isLiveBusy ? "Consultando..." : "En vivo"}</span>
                            </button>

                            <button
                              type="button"
                              onClick={() => {
                                void api
                                  .trackInteraction({
                                    listing_id: r.id,
                                    event_type: "chat_pin",
                                    metadata: { source: "assistant_card" },
                                  })
                                  .then(() => {
                                    window.dispatchEvent(new CustomEvent("argos:preference-updated"));
                                  })
                                  .catch(() => null);
                                onSelectSku({
                                  listing_id: r.id,
                                  dist_sku: r.dist_sku,
                                  title: r.title,
                                  effective_price: r.effective_price,
                                  deal_score: r.deal_score,
                                  stock_arequipa: r.stock_arequipa,
                                  stock_lima: r.stock_lima,
                                });
                              }}
                              className="btn-tactile inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                            >
                              <Pin className="h-3 w-3" aria-hidden="true" />
                              <span>Fijar</span>
                            </button>

                            {r.url && (
                              <a
                                href={r.url}
                                target="_blank"
                                rel="noreferrer"
                                onClick={() => {
                                  void api
                                    .trackInteraction({
                                      listing_id: r.id,
                                      event_type: "external_click",
                                      metadata: { source: "assistant_card" },
                                    })
                                    .then(() => {
                                      window.dispatchEvent(new CustomEvent("argos:preference-updated"));
                                    })
                                    .catch(() => null);
                                }}
                                className="btn-tactile ml-auto inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                              >
                                <span>Portal</span>
                                <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                              </a>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Turn Tool Actions */}
                {msg.actions && msg.actions.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5 border-t border-[var(--border-subtle)] pt-2">
                    {msg.actions.map((act, ai) => (
                      <button
                        key={`${act.type}-${ai}`}
                        type="button"
                        onClick={() => executeUiAction(act)}
                        className="btn-tactile inline-flex items-center gap-1 rounded-md border border-[var(--emerald-border)] bg-[var(--emerald-soft)] px-2.5 py-1 text-[11px] font-semibold text-[var(--emerald-signal)] hover:bg-[#dbf0e6]"
                      >
                        {act.type === "apply_filter" ? (
                          <Filter className="h-3 w-3" aria-hidden="true" />
                        ) : act.type === "navigate" ? (
                          <Bell className="h-3 w-3" aria-hidden="true" />
                        ) : act.type === "open_sync_modal" ? (
                          <SlidersHorizontal className="h-3 w-3" aria-hidden="true" />
                        ) : (
                          <Sparkles className="h-3 w-3" aria-hidden="true" />
                        )}
                        <span>{act.label}</span>
                      </button>
                    ))}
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
              <div className="inline-flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2.5 text-xs text-[var(--ink-secondary)]">
                <RefreshCw className="h-3.5 w-3.5 animate-spin text-[var(--emerald-signal)]" aria-hidden="true" />
                <span>Ejecutando herramientas y analizando inventario...</span>
              </div>
            </div>
          )}
          <div ref={scrollEndRef} />
        </div>

        {/* Quick Prompt Chips */}
        <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 pt-2.5 pb-2">
          <div className="mb-1.5 text-[11px] font-medium text-[var(--ink-muted)]">
            Consultas y acciones rápidas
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
            placeholder="Pregunta precios, RAM/GPU, verifica en vivo o filtra la portada..."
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
