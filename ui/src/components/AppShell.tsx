"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  Box,
  Cpu,
  Loader2,
  MessageSquare,
  Moon,
  Settings,
  Sun,
  Terminal,
  X,
} from "lucide-react";
import { useTelemetry } from "./TelemetryProvider";
import { shortModelName } from "@/lib/format";

const NAV_ITEMS = [
  { key: "chat", label: "Chat", href: "/admin/chat/", match: ["/admin/chat", "/admin/chat/", "/chat", "/chat/"], icon: MessageSquare },
  { key: "status", label: "Dashboard", href: "/admin/", match: ["/", "/admin", "/admin/"], icon: Activity },
  { key: "models", label: "Models", href: "/admin/models/", match: ["/admin/models", "/admin/models/"], icon: Box },
  { key: "logs", label: "Logs", href: "/admin/logs/", match: ["/admin/logs", "/admin/logs/"], icon: Terminal },
  { key: "settings", label: "Settings", href: "/admin/settings/", match: ["/admin/settings", "/admin/settings/"], icon: Settings },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const { status, connected, theme, toggleTheme, toasts, dismissToast, clearError } = useTelemetry();

  const isChatRoute = pathname.startsWith("/admin/chat") || pathname.startsWith("/chat");

  const activeKey =
    NAV_ITEMS.find((item) => item.match.includes(pathname))?.key ||
    (pathname.startsWith("/admin/models")
      ? "models"
      : pathname.startsWith("/admin/chat")
      ? "chat"
      : pathname.startsWith("/admin/logs")
      ? "logs"
      : pathname.startsWith("/admin/settings")
      ? "settings"
      : "status");

  // Full-screen mobile-first chat without bottom nav or outer shell header
  if (isChatRoute) {
    return (
      <div className="h-[100dvh] w-full bg-canvas text-fg overflow-hidden">
        {children}
        {/* Global Toasts */}
        {toasts.length > 0 && (
          <div className="fixed bottom-20 right-4 z-50 flex flex-col gap-2 max-w-sm pointer-events-none">
            {toasts.map((t) => (
              <div
                key={t.id}
                className={`pointer-events-auto flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl border text-xs font-medium shadow-lg backdrop-blur-md ${
                  t.tone === "error"
                    ? "bg-overlay border-danger/40 text-danger"
                    : t.tone === "success"
                    ? "bg-overlay border-success/40 text-success"
                    : "bg-overlay border-line-strong text-fg"
                }`}
              >
                <span className="flex-1">{t.message}</span>
                <button
                  onClick={() => dismissToast(t.id)}
                  className="p-0.5 rounded hover:bg-surface-2 text-fg-3 hover:text-fg"
                  aria-label="Dismiss"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="min-h-[100dvh] w-full bg-canvas text-fg flex flex-col lg:flex-row">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex lg:flex-col lg:w-60 border-r border-line bg-surface-1 fixed inset-y-0 left-0 h-[100dvh] z-30">
        <div className="h-14 px-4 flex items-center justify-between border-b border-line">
          <Link href="/admin/chat/" className="flex items-center gap-2.5 group">
            <div className="w-7 h-7 rounded-lg bg-accent flex items-center justify-center text-on-accent shadow-sm">
              <Cpu className="w-4 h-4" />
            </div>
            <div className="leading-tight">
              <div className="text-sm font-semibold tracking-tight text-fg">NX·AI</div>
              <div className="text-[10px] font-mono text-fg-3">Hexagon NPU</div>
            </div>
          </Link>
          <span
            className={`w-2 h-2 rounded-full ${connected ? "bg-success" : "bg-danger"}`}
            title={connected ? "Connected to router" : "Disconnected"}
          />
        </div>

        <nav className="flex-1 p-3 space-y-1 overflow-y-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeKey === item.key;
            return (
              <Link
                key={item.key}
                href={item.href}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-xl text-sm font-medium transition-colors ${
                  active
                    ? "bg-accent-soft text-accent"
                    : "text-fg-2 hover:text-fg hover:bg-surface-2"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" strokeWidth={1.75} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="p-3 border-t border-line space-y-2">
          <div className="px-3 py-2 rounded-xl bg-surface-2/80 border border-line text-xs">
            <div className="flex items-center justify-between text-fg-3 mb-0.5">
              <span>Active model</span>
              <span className="font-mono text-[10px]">:{status?.port || 8100}</span>
            </div>
            <div className="font-medium text-fg truncate flex items-center gap-1.5">
              {status?.loading_model ? (
                <>
                  <Loader2 className="w-3 h-3 animate-spin text-warning shrink-0" />
                  <span className="truncate">{shortModelName(status.loading_model)}</span>
                </>
              ) : status?.loaded_model ? (
                <>
                  <span className="w-1.5 h-1.5 rounded-full bg-success shrink-0" />
                  <span className="truncate">{shortModelName(status.loaded_model)}</span>
                </>
              ) : (
                <span className="text-fg-3">Idle (on-demand)</span>
              )}
            </div>
          </div>

          <button
            onClick={toggleTheme}
            className="w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
          >
            <span>{theme === "dark" ? "AMOLED Black" : "Warm Paper"}</span>
            {theme === "dark" ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
          </button>
        </div>
      </aside>

      {/* Mobile Top Bar for non-chat pages */}
      <header className="lg:hidden sticky top-0 z-30 h-13 px-3 flex items-center justify-between border-b border-line bg-surface-1/95 backdrop-blur-md">
        <Link href="/admin/chat/" className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-lg bg-accent flex items-center justify-center text-on-accent">
            <Cpu className="w-4 h-4" />
          </div>
          <span className="text-sm font-semibold tracking-tight">NX·AI</span>
        </Link>

        <nav className="flex items-center gap-0.5 overflow-x-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeKey === item.key;
            return (
              <Link
                key={item.key}
                href={item.href}
                className={`flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors whitespace-nowrap ${
                  active
                    ? "bg-accent-soft text-accent"
                    : "text-fg-2 hover:text-fg hover:bg-surface-2"
                }`}
              >
                <Icon className="w-3.5 h-3.5" strokeWidth={1.75} />
                <span className="hidden sm:inline">{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <button
          onClick={toggleTheme}
          className="p-2 rounded-lg text-fg-2 hover:text-fg hover:bg-surface-2"
          aria-label="Toggle theme"
        >
          {theme === "dark" ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </button>
      </header>

      {/* Main content */}
      <main className="flex-1 min-w-0 flex flex-col lg:pl-60">
        {status?.last_error && (
          <div className="mx-4 mt-4 px-4 py-3 rounded-xl border border-danger/30 bg-danger/10 text-danger text-xs flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
            <div className="flex-1 min-w-0">
              <div className="font-semibold">
                Worker error{status.last_error_model ? ` (${shortModelName(status.last_error_model)})` : ""}
              </div>
              <div className="opacity-90 break-words mt-0.5">{status.last_error}</div>
            </div>
            <button
              onClick={() => clearError()}
              className="p-1 rounded hover:bg-danger/15 shrink-0"
              aria-label="Dismiss error"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        <div className="flex-1 w-full max-w-6xl mx-auto px-4 sm:px-6 py-5">
          {children}
        </div>
      </main>

      {/* Global Toasts */}
      {toasts.length > 0 && (
        <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm pointer-events-none">
          {toasts.map((t) => (
            <div
              key={t.id}
              className={`pointer-events-auto flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl border text-xs font-medium shadow-lg backdrop-blur-md ${
                t.tone === "error"
                  ? "bg-overlay border-danger/40 text-danger"
                  : t.tone === "success"
                  ? "bg-overlay border-success/40 text-success"
                  : "bg-overlay border-line-strong text-fg"
              }`}
            >
              <span className="flex-1">{t.message}</span>
              <button
                onClick={() => dismissToast(t.id)}
                className="p-0.5 rounded hover:bg-surface-2 text-fg-3 hover:text-fg"
                aria-label="Dismiss"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
