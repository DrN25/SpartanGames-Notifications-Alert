"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Bell,
  Boxes,
  MessageSquareText,
  TrendingDown,
} from "lucide-react";
import { useWorkspace } from "@/components/AssistantDrawer";

const NAV_ITEMS = [
  { href: "/", label: "Oportunidades", shortLabel: "Oportunidades", icon: TrendingDown },
  { href: "/catalog", label: "Catálogo e histórico", shortLabel: "Catálogo", icon: Boxes },
  { href: "/alerts", label: "Alertas y reglas", shortLabel: "Alertas", icon: Bell },
];

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { toggleAssistant, unreadCount } = useWorkspace();

  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg-canvas)] text-[var(--ink-primary)]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-[var(--ink-primary)] focus:px-3 focus:py-2 focus:text-xs focus:font-medium focus:text-white"
      >
        Ir al contenido principal
      </a>

      <header className="sticky top-0 z-30 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-6">
          {/* Brand Lockup */}
          <Link href="/" className="flex items-center gap-2.5 min-w-0 group">
            <img
              src="/icon.svg"
              alt="Argos Desk"
              width={28}
              height={28}
              className="h-7 w-7 shrink-0 rounded-md"
            />
            <div className="flex items-baseline gap-2">
              <span className="text-[15px] font-bold tracking-tight text-[var(--ink-primary)]">
                Argos Desk
              </span>
              <span className="hidden sm:inline-block border-l border-[var(--border-subtle)] pl-2 text-xs text-[var(--ink-muted)]">
                Monitor mayorista TI Perú
              </span>
            </div>
          </Link>

          {/* Right Action: Assistant Drawer Toggle */}
          <div className="flex items-center gap-2 sm:order-3">
            <button
              type="button"
              onClick={toggleAssistant}
              className="btn-tactile inline-flex items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs sm:text-[13px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-well)]"
            >
              <MessageSquareText
                className="h-4 w-4 text-[var(--emerald-signal)]"
                aria-hidden="true"
              />
              <span>Asistente IA</span>
              <kbd className="hidden lg:inline-block rounded border border-[var(--border-subtle)] bg-[var(--bg-well)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--ink-muted)]">
                Ctrl K
              </kbd>
            </button>
          </div>

          {/* Primary Navigation */}
          <nav
            aria-label="Navegación principal"
            className="flex w-full sm:w-auto sm:order-2 items-center gap-1 overflow-x-auto pb-0.5 sm:pb-0"
          >
            {NAV_ITEMS.map(({ href, label, shortLabel, icon: Icon }) => {
              const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
              return (
                <Link
                  key={href}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={`btn-tactile inline-flex shrink-0 items-center gap-1.5 rounded-md px-2.5 sm:px-3 py-1.5 text-[13px] font-medium ${
                    active
                      ? "bg-[var(--ink-primary)] text-white"
                      : "text-[var(--ink-secondary)] hover:bg-[var(--bg-well)] hover:text-[var(--ink-primary)]"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span className="sm:hidden">{shortLabel}</span>
                  <span className="hidden sm:inline">{label}</span>
                  {href === "/alerts" && unreadCount > 0 && (
                    <span
                      className={`ml-0.5 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full px-1 font-mono text-[11px] font-semibold tabular-nums ${
                        active
                          ? "bg-white text-[var(--ink-primary)]"
                          : "bg-[var(--emerald-soft)] text-[var(--emerald-signal)] border border-[var(--emerald-border)]"
                      }`}
                    >
                      {unreadCount}
                    </span>
                  )}
                </Link>
              );
            })}
          </nav>
        </div>
      </header>

      <main
        id="main-content"
        className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6"
      >
        {children}
      </main>

      <footer className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] py-3">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-4 sm:px-6 text-xs text-[var(--ink-muted)]">
          <span>
            Argos Desk · Deltron e Ingram Micro Perú · Precios referenciales mayoristas en USD sin IGV salvo indicación
          </span>
          <span className="font-mono text-[11px]">
            Hubs prioritarios: Arequipa y Lima
          </span>
        </div>
      </footer>
    </div>
  );
}
