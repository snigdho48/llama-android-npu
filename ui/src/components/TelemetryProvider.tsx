"use client";

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type {
  DownloadJob,
  ModelItem,
  RecentRequest,
  SessionStats,
  StatusPayload,
  TelemetryBundle,
  TelemetryPoint,
} from "@/lib/types";

export interface ToastItem {
  id: number;
  message: string;
  tone: "info" | "success" | "error";
}

interface TelemetryContextValue {
  status: StatusPayload | null;
  models: ModelItem[];
  history: TelemetryPoint[];
  recentRequests: RecentRequest[];
  sessionStats: SessionStats | null;
  downloads: DownloadJob[];
  connected: boolean;
  theme: "dark" | "light";
  toggleTheme: () => void;
  toast: (message: string, tone?: "info" | "success" | "error") => void;
  toasts: ToastItem[];
  dismissToast: (id: number) => void;
  loadModel: (id: string) => Promise<boolean>;
  unloadModel: (id?: string) => Promise<boolean>;
  deleteModel: (id: string) => Promise<boolean>;
  cancelDownload: (id: string) => Promise<void>;
  rescanModels: () => Promise<void>;
  clearStats: () => Promise<void>;
  clearError: () => Promise<void>;
  restartRouter: () => Promise<void>;
  refreshNow: () => Promise<void>;
}

const TelemetryContext = createContext<TelemetryContextValue | null>(null);

export function TelemetryProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<StatusPayload | null>(null);
  const [models, setModels] = useState<ModelItem[]>([]);
  const [history, setHistory] = useState<TelemetryPoint[]>([]);
  const [recentRequests, setRecentRequests] = useState<RecentRequest[]>([]);
  const [sessionStats, setSessionStats] = useState<SessionStats | null>(null);
  const [downloads, setDownloads] = useState<DownloadJob[]>([]);
  const [connected, setConnected] = useState(false);
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const toastSeq = useRef(0);

  // Initialize theme (default dark)
  useEffect(() => {
    try {
      const qp = new URLSearchParams(window.location.search).get("theme");
      const saved = localStorage.getItem("nx-ai-theme");
      const initial = qp === "light" || qp === "dark" ? qp : saved === "light" ? "light" : "dark";
      setTheme(initial);
      document.documentElement.classList.toggle("dark", initial === "dark");
      document.documentElement.setAttribute("data-theme", initial);
    } catch {
      document.documentElement.classList.add("dark");
      document.documentElement.setAttribute("data-theme", "dark");
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => {
      const next = prev === "dark" ? "light" : "dark";
      try {
        localStorage.setItem("nx-ai-theme", next);
      } catch {
        // ignore
      }
      document.documentElement.classList.toggle("dark", next === "dark");
      document.documentElement.setAttribute("data-theme", next);
      return next;
    });
  }, []);

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const toast = useCallback((message: string, tone: "info" | "success" | "error" = "info") => {
    const id = ++toastSeq.current;
    setToasts((prev) => [...prev.slice(-3), { id, message, tone }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, tone === "error" ? 6000 : 3200);
  }, []);

  const applyBundle = useCallback((data: TelemetryBundle) => {
    if (data.status) setStatus(data.status);
    if (data.models) setModels(data.models);
    if (data.history) setHistory(data.history);
    if (data.recent_requests) setRecentRequests(data.recent_requests);
    if (data.session_stats) setSessionStats(data.session_stats);
    if (data.downloads) setDownloads(data.downloads);
  }, []);

  const refreshNow = useCallback(async () => {
    try {
      const res = await fetch("/api/telemetry", { cache: "no-store" });
      if (res.ok) {
        const data: TelemetryBundle = await res.json();
        applyBundle(data);
      }
    } catch {
      // ignore
    }
  }, [applyBundle]);

  // Persistent SSE connection to /api/events with automatic reconnect
  useEffect(() => {
    let es: EventSource | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let closed = false;

    const connect = () => {
      if (closed) return;
      try {
        es = new EventSource("/api/events");
        es.onopen = () => {
          setConnected(true);
        };
        es.addEventListener("telemetry", (ev) => {
          try {
            const data: TelemetryBundle = JSON.parse((ev as MessageEvent).data);
            setConnected(true);
            applyBundle(data);
          } catch {
            // ignore malformed frame
          }
        });
        es.onerror = () => {
          setConnected(false);
          if (es) {
            es.close();
            es = null;
          }
          if (!closed) {
            reconnectTimer = setTimeout(connect, 2000);
          }
        };
      } catch {
        setConnected(false);
        reconnectTimer = setTimeout(connect, 2500);
      }
    };

    refreshNow();
    connect();

    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (es) es.close();
    };
  }, [applyBundle, refreshNow]);

  const loadModel = useCallback(
    async (id: string) => {
      try {
        const res = await fetch("/api/models/load", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ model: id }),
        });
        const data = await res.json();
        if (!res.ok) {
          toast(data.error || "Failed to load model", "error");
          return false;
        }
        toast(data.message || (data.status === "loaded" ? `${id} is ready` : `Loading ${id}...`), "info");
        return true;
      } catch (e) {
        toast(`Load request failed: ${String(e)}`, "error");
        return false;
      }
    },
    [toast]
  );

  const deleteModel = useCallback(
    async (id: string) => {
      try {
        const res = await fetch("/api/models/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ model: id }),
        });
        const data = await res.json();
        if (!res.ok) {
          toast(data.error || "Failed to delete model", "error");
          return false;
        }
        toast("Deleted " + id, "success");
        return true;
      } catch (e) {
        toast("Delete failed: " + String(e), "error");
        return false;
      }
    },
    [toast]
  );

  const cancelDownload = useCallback(
    async (id: string) => {
      try {
        await fetch("/api/hf/download/cancel", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id }),
        });
        toast("Download canceled", "info");
      } catch {
        toast("Failed to cancel download", "error");
      }
    },
    [toast]
  );

  const unloadModel = useCallback(async (id?: string) => {
    try {
      const targetId = typeof id === "string" && id.length > 0 ? id : undefined;
      const res = await fetch("/api/unload", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(targetId ? { model: targetId } : {}),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        toast(data.error || "Failed to unload model", "error");
        return false;
      }
      toast(data.message || "Model unloaded — RAM freed", "success");
      return true;
    } catch (e) {
      toast(`Unload failed: ${String(e)}`, "error");
      return false;
    }
  }, [toast]);

  const rescanModels = useCallback(async () => {
    try {
      const res = await fetch("/api/models/rescan", { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        toast(data.error || "Rescan failed", "error");
        return;
      }
      const added = data.added?.length || 0;
      const removed = data.removed?.length || 0;
      if (added || removed) {
        toast(`Found ${data.count} models (+${added} / -${removed})`, "success");
      } else {
        toast(`Scanned folder — ${data.count} models up to date`, "info");
      }
    } catch (e) {
      toast(`Rescan failed: ${String(e)}`, "error");
    }
  }, [toast]);

  const clearStats = useCallback(async () => {
    try {
      const res = await fetch("/api/stats/clear", { method: "POST" });
      if (res.ok) toast("Session stats cleared", "info");
    } catch {
      toast("Failed to clear stats", "error");
    }
  }, [toast]);

  const clearError = useCallback(async () => {
    try {
      await fetch("/api/errors/clear", { method: "POST" });
    } catch {
      // ignore
    }
  }, []);

  const restartRouter = useCallback(async () => {
    try {
      const res = await fetch("/api/restart", { method: "POST" });
      if (res.ok) toast("Restarting AI router...", "info");
    } catch {
      toast("Restart signal sent", "info");
    }
  }, [toast]);

  return (
    <TelemetryContext.Provider
      value={{
        status,
        models,
        history,
        recentRequests,
        sessionStats,
        downloads,
        connected,
        theme,
        toggleTheme,
        toast,
        toasts,
        dismissToast,
        loadModel,
        unloadModel,
        deleteModel,
        cancelDownload,
        rescanModels,
        clearStats,
        clearError,
        restartRouter,
        refreshNow,
      }}
    >
      {children}
    </TelemetryContext.Provider>
  );
}

export function useTelemetry() {
  const ctx = useContext(TelemetryContext);
  if (!ctx) throw new Error("useTelemetry must be used within TelemetryProvider");
  return ctx;
}
