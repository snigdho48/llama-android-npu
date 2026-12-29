"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  Clock,
  Download,
  Film,
  Image as ImageIcon,
  Loader2,
  MessageSquare,
  RefreshCw,
  X,
  AlertCircle,
  Pause,
  Play,
  RotateCcw,
  Gauge,
  FolderOpen,
} from "lucide-react";
import { formatBytes, formatDuration } from "@/lib/format";

export interface DownloadEntry {
  id: string;
  repo_id?: string;
  filename: string;
  basename?: string;
  url?: string;
  status: "downloading" | "queued" | "done" | "error" | "cancelled" | string;
  downloaded: number;
  total: number;
  percent: number;
  speed_bps?: number;
  eta_s?: number | null;
  error?: string | null;
  started_at?: number;
  updated_at?: number;
  source?: "npu" | "hf" | string;
  group?: "image" | "video" | "llm" | string;
  external?: boolean;
  cancelable?: boolean;
  path?: string;
  speed_limit_bps?: number;
  speed_limit_label?: string;
  can_pause?: boolean;
  can_resume?: boolean;
  can_retry?: boolean;
  elapsed_s?: number | null;
}

const SPEED_LIMITS: { bps: number; label: string }[] = [
  { bps: 0, label: "Unlimited" },
  { bps: 512000, label: "500 KB/s" },
  { bps: 1048576, label: "1 MB/s" },
  { bps: 2097152, label: "2 MB/s" },
  { bps: 5242880, label: "5 MB/s" },
  { bps: 10485760, label: "10 MB/s" },
];

function parseCustomLimit(txt: string): number | null {
  const m = txt.trim().toLowerCase().match(/^(\d+(?:\.\d+)?)\s*(k|kb|kb\/s|m|mb|mb\/s)?$/);
  if (!m) return null;
  const n = parseFloat(m[1]);
  const u = m[2] || "k";
  return Math.round(n * (u.startsWith("m") ? 1048576 : 1024));
}

function limitLabel(bps: number): string {
  const k = SPEED_LIMITS.find((l) => l.bps === bps);
  if (k) return k.label;
  if (bps >= 1048576) return (bps / 1048576).toFixed(bps % 1048576 ? 1 : 0) + " MB/s";
  return Math.round(bps / 1024) + " KB/s";
}

interface DownloadsPayload {
  downloads: DownloadEntry[];
}

export function useDownloadsSummary(pollMs = 4000) {
  const [downloads, setDownloads] = useState<DownloadEntry[]>([]);
  const [loaded, setLoaded] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const r = await fetch("/api/downloads", { cache: "no-store" });
      if (!r.ok) return;
      const data = (await r.json()) as DownloadsPayload;
      if (Array.isArray(data?.downloads)) {
        setDownloads(data.downloads);
        setLoaded(true);
      }
    } catch {
      // ignore transient network errors
    }
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, pollMs);
    return () => clearInterval(t);
  }, [refresh, pollMs]);

  const activeCount = useMemo(
    () => downloads.filter((d) => d.status === "downloading").length,
    [downloads]
  );

  return { downloads, loaded, activeCount, refresh };
}

type FilterKey = "all" | "active" | "done" | "image" | "video";

export function DownloadsView({ onDownloadsChange }: { onDownloadsChange?: (list: DownloadEntry[]) => void }) {
  const [downloads, setDownloads] = useState<DownloadEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterKey>("all");
  const [cancelingId, setCancelingId] = useState<string | null>(null);
  const [maxConcurrent, setMaxConcurrent] = useState<number>(2);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const editingRef = useRef(false);
  // Speed limit the user just picked, per download id. Kept while the request is in flight and
  // for a few seconds afterwards so polling cannot make the selector jump back or go blank.
  const [pendingLimits, setPendingLimits] = useState<Record<string, { bps: number; until: number }>>({});
  const [downloadDir, setDownloadDir] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const load = () =>
      fetch("/api/storage", { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          if (alive && d && typeof d.models_dir === "string") setDownloadDir(d.models_dir);
        })
        .catch(() => {});
    load();
    const id = setInterval(load, 8000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, []);

  const loadConfig = useCallback(async () => {
    try {
      const r = await fetch("/api/downloads/config", { cache: "no-store" });
      if (!r.ok) return;
      const c = await r.json();
      if (typeof c?.max_concurrent === "number" && !editingRef.current) setMaxConcurrent(c.max_concurrent);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    loadConfig();
    const id = setInterval(loadConfig, 4000);
    return () => clearInterval(id);
  }, [loadConfig]);

  const postJson = async (path: string, body: Record<string, unknown>) => {
    const r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j?.error || "HTTP " + r.status);
    return j;
  };

  const runAction = async (id: string, path: string, body: Record<string, unknown>) => {
    setBusyId(id);
    setActionError(null);
    try {
      await postJson(path, body);
      await poll();
    } catch (e) {
      setActionError(path.split("/").pop() + ": " + (e instanceof Error ? e.message : String(e)));
    } finally {
      setBusyId(null);
    }
  };

  const changeMaxConcurrent = async (v: number) => {
    setMaxConcurrent(v);
    try {
      const c = await postJson("/api/downloads/config", { max_concurrent: v });
      if (typeof c?.max_concurrent === "number") setMaxConcurrent(c.max_concurrent);
    } catch (e) {
      setActionError("Max concurrent: " + (e instanceof Error ? e.message : String(e)));
      loadConfig();
    }
  };

  const changeLimit = async (d: DownloadEntry, raw: string) => {
    let bps: number | null;
    if (raw === "custom") {
      const txt = window.prompt(
        "Custom speed limit for this download (e.g. 750 KB/s or 3 MB/s). Plain numbers are KB/s.",
        ""
      );
      bps = txt ? parseCustomLimit(txt) : null;
      if (bps === null) return;
    } else {
      bps = Number(raw);
    }
    const chosen = Number.isFinite(bps) && (bps as number) > 0 ? (bps as number) : 0;
    setPendingLimits((m) => ({ ...m, [d.id]: { bps: chosen, until: Number.POSITIVE_INFINITY } }));
    try {
      await runAction(d.id, "/api/downloads/limit", { id: d.id, speed_limit_bps: chosen });
    } finally {
      setPendingLimits((m) => ({ ...m, [d.id]: { bps: chosen, until: Date.now() + 6000 } }));
    }
  };

  const effectiveLimit = (d: DownloadEntry): number => {
    const p = pendingLimits[d.id];
    if (p && Date.now() < p.until) return p.bps;
    const raw = Number(d.speed_limit_bps);
    return Number.isFinite(raw) && raw > 0 ? raw : 0; // default Unlimited
  };

  const poll = useCallback(async () => {
    try {
      const r = await fetch("/api/downloads", { cache: "no-store" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = (await r.json()) as DownloadsPayload;
      const list = Array.isArray(data?.downloads) ? data.downloads : [];
      setDownloads(list);
      onDownloadsChange?.(list);
      setError(null);
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, [onDownloadsChange]);

  useEffect(() => {
    poll();
    const id = setInterval(poll, 1000);
    return () => clearInterval(id);
  }, [poll]);

  const handleCancel = async (id: string) => {
    setCancelingId(id);
    try {
      await fetch("/api/hf/download/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      });
      await poll();
    } catch {
      // ignore
    } finally {
      setCancelingId(null);
    }
  };

  const counts = useMemo(() => {
    let active = 0;
    let queued = 0;
    let paused = 0;
    let done = 0;
    let failed = 0;
    let totalBytes = 0;
    let downloadedBytes = 0;
    let image = 0;
    let video = 0;
    for (const d of downloads) {
      if (d.status === "downloading") active++;
      else if (d.status === "queued") queued++;
      else if (d.status === "paused") paused++;
      else if (d.status === "done") done++;
      else if (d.status === "error" || d.status === "cancelled") failed++;
      if (d.group === "image") image++;
      if (d.group === "video") video++;
      totalBytes += Number(d.total) || 0;
      downloadedBytes += Number(d.downloaded) || 0;
    }
    return { active, queued, paused, done, failed, totalBytes, downloadedBytes, image, video };
  }, [downloads]);

  const filtered = useMemo(() => {
    const order = (s: string) =>
      s === "downloading" ? 0 : s === "paused" ? 1 : s === "queued" ? 2 : s === "error" ? 3 : s === "done" ? 4 : 5;
    return downloads
      .filter((d) => {
        if (filter === "active") return d.status === "downloading" || d.status === "queued" || d.status === "paused";
        if (filter === "done") return d.status === "done";
        if (filter === "image") return d.group === "image";
        if (filter === "video") return d.group === "video";
        return true;
      })
      .sort((a, b) => order(a.status) - order(b.status));
  }, [downloads, filter]);

  return (
    <div className="space-y-4 nx-fade-up" data-nx-native-downloads="1">
      {/* Summary bar */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className="rounded-2xl border border-line bg-surface-1 p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-fg-3">Total Files</div>
          <div className="mt-1 text-xl font-bold text-fg tabular-nums">{downloads.length}</div>
          <div className="text-[11px] text-fg-3 tabular-nums mt-0.5">
            {formatBytes(counts.downloadedBytes)} / {formatBytes(counts.totalBytes)}
          </div>
        </div>
        <div className="rounded-2xl border border-line bg-surface-1 p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-fg-3">Completed</div>
          <div className="mt-1 text-xl font-bold text-success tabular-nums">{counts.done}</div>
          <div className="text-[11px] text-fg-3 mt-0.5">Verified on phone</div>
        </div>
        <div className="rounded-2xl border border-line bg-surface-1 p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-fg-3">Active / Queued</div>
          <div className="mt-1 text-xl font-bold text-info tabular-nums">
            {counts.active} <span className="text-sm font-medium text-fg-3">/ {counts.queued}</span>
          </div>
          <div className="text-[11px] text-fg-3 mt-0.5">Updates every 1s</div>
        </div>
        <div className="rounded-2xl border border-line bg-surface-1 p-3.5 flex flex-col justify-between">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-fg-3">Status</div>
          <div className="mt-1 flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-fg-2">
              {counts.active > 0 ? "Downloading…" : counts.failed > 0 ? `${counts.failed} issue(s)` : "All caught up"}
            </span>
            <button
              onClick={poll}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-line bg-surface-2 text-[11px] font-medium text-fg-2 hover:text-fg hover:bg-surface-3 transition-colors cursor-pointer"
            >
              <RefreshCw className="w-3 h-3" />
              Refresh
            </button>
          </div>
        </div>
      </div>

      {/* Filter pills */}
      <div className="flex items-center gap-1.5 flex-wrap">
        {(
          [
            { key: "all", label: `All (${downloads.length})` },
            { key: "active", label: `Active (${counts.active + counts.queued + counts.paused})` },
            { key: "done", label: `Completed (${counts.done})` },
            { key: "image", label: `Image (${counts.image})` },
            { key: "video", label: `Video (${counts.video})` },
          ] as { key: FilterKey; label: string }[]
        ).map((tab) => (
          <button
            key={tab.key}
            onClick={() => setFilter(tab.key)}
            className={`px-3 py-1.5 rounded-xl text-xs font-medium transition-colors cursor-pointer ${
              filter === tab.key
                ? "bg-accent text-on-accent shadow-xs"
                : "bg-surface-1 border border-line text-fg-2 hover:text-fg hover:bg-surface-2"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Download queue settings */}
      <div
        className="flex flex-wrap items-center gap-2 rounded-2xl border border-line bg-surface-1 px-3.5 py-2.5"
        data-nx-dl-native="1"
      >
        <Gauge className="w-3.5 h-3.5 text-fg-3" />
        <label className="flex items-center gap-2 text-xs font-medium text-fg-2">
          <span>Max concurrent downloads</span>
          <select
            aria-label="Max concurrent downloads"
            value={String(maxConcurrent)}
            onFocus={() => (editingRef.current = true)}
            onBlur={() => (editingRef.current = false)}
            onChange={(e) => changeMaxConcurrent(Number(e.target.value))}
            className="px-2 py-1 rounded-lg border border-line bg-surface-2 text-xs text-fg cursor-pointer"
          >
            <option value="1">1</option>
            <option value="2">2</option>
            <option value="3">3</option>
            <option value="4">4</option>
            <option value="0">Unlimited</option>
          </select>
        </label>
        <span className="text-[11px] text-fg-3">Each download has its own speed limit below.</span>
        <a
          href="/admin/settings/#download-location"
          data-nx-download-location="1"
          title="Global model download location (change in Settings)"
          className="inline-flex items-center gap-1.5 max-w-full min-w-0 px-2.5 py-1 rounded-full border border-line bg-surface-2 text-[11px] text-fg-2 hover:text-fg hover:border-accent transition-colors sm:ml-auto"
        >
          <FolderOpen className="w-3 h-3 shrink-0 text-fg-3" />
          <span className="shrink-0">Saving to</span>
          <span className="font-mono truncate">{downloadDir || "…"}</span>
        </a>
        {actionError && <span className="text-[11px] text-danger">{actionError}</span>}
      </div>

      {error && (
        <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-xs text-danger flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>Could not load downloads: {error}</span>
        </div>
      )}

      {loading && downloads.length === 0 ? (
        <div className="rounded-2xl border border-line bg-surface-1 p-10 text-center text-fg-3 text-sm flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin text-accent" />
          Loading downloads…
        </div>
      ) : filtered.length === 0 ? (
        <div className="rounded-2xl border border-line bg-surface-1 p-10 text-center text-fg-3 text-sm">
          <Download className="w-7 h-7 mx-auto mb-2 opacity-40" />
          No downloads match this filter.
        </div>
      ) : (
        <div className="space-y-2.5">
          {filtered.map((d) => {
            const pct = Math.max(0, Math.min(100, Number(d.percent) || 0));
            const isDl = d.status === "downloading";
            const isDone = d.status === "done";
            const isErr = d.status === "error" || d.status === "cancelled";
            const GroupIcon = d.group === "image" ? ImageIcon : d.group === "video" ? Film : MessageSquare;

            return (
              <div
                key={d.id}
                className="rounded-2xl border border-line bg-surface-1 p-4 hover:border-line-strong transition-colors"
              >
                <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2.5">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-mono text-xs sm:text-sm font-semibold text-fg break-all">
                        {d.basename || d.filename}
                      </span>
                      {d.source === "npu" ? (
                        <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25">
                          NPU
                        </span>
                      ) : (
                        <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-info/15 text-info border border-info/25">
                          Hugging Face
                        </span>
                      )}
                      {d.group && (
                        <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-surface-2 text-fg-2 capitalize">
                          <GroupIcon className="w-2.5 h-2.5" />
                          {d.group}
                        </span>
                      )}
                    </div>
                    {d.repo_id && (
                      <div className="text-[11px] text-fg-3 mt-1 truncate font-mono">{d.repo_id}</div>
                    )}
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {isDone && (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Completed
                      </span>
                    )}
                    {isDl && (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-sky-500/15 text-sky-700 dark:text-sky-300">
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        Downloading
                      </span>
                    )}
                    {d.status === "paused" && (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-purple-500/15 text-purple-600 dark:text-purple-300">
                        <Pause className="w-3.5 h-3.5" />
                        Paused
                      </span>
                    )}
                    {d.status === "queued" && (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-amber-500/15 text-amber-700 dark:text-amber-300">
                        <Clock className="w-3.5 h-3.5" />
                        Queued
                      </span>
                    )}
                    {isErr && (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-danger/15 text-danger capitalize">
                        <AlertCircle className="w-3.5 h-3.5" />
                        {d.status}
                      </span>
                    )}
                    {d.cancelable && (isDl || d.status === "queued") && (
                      <button
                        onClick={() => handleCancel(d.id)}
                        disabled={cancelingId === d.id}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-danger/30 text-danger text-[11px] font-medium hover:bg-danger/10 transition-colors cursor-pointer disabled:opacity-50"
                      >
                        <X className="w-3 h-3" />
                        Cancel
                      </button>
                    )}
                  </div>
                </div>

                {/* Progress bar */}
                <div className="mt-3 h-2 w-full rounded-full bg-surface-2 overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      isDone
                        ? "bg-emerald-500"
                        : isErr
                        ? "bg-danger"
                        : d.status === "queued"
                        ? "bg-amber-400"
                        : "bg-sky-500"
                    }`}
                    style={{ width: `${pct}%` }}
                  />
                </div>

                {/* Telemetry row */}
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-fg-2 tabular-nums">
                  <span>
                    {formatBytes(d.downloaded)} / {d.total ? formatBytes(d.total) : "?"}
                  </span>
                  <div className="flex items-center gap-3">
                    {isDl && (
                      <span className="font-mono text-fg">
                        {d.speed_bps != null && d.speed_bps > 0 ? formatBytes(d.speed_bps) + "/s" : "— /s"}
                      </span>
                    )}
                    {isDl && (
                      <span className="text-fg-3">
                        {d.eta_s != null && d.eta_s > 0 ? "ETA " + formatDuration(d.eta_s) : "ETA —"}
                      </span>
                    )}
                    {(isDl || d.status === "paused" || d.status === "queued") && d.elapsed_s != null && d.elapsed_s >= 0 && (
                      <span className="text-fg-3">{formatDuration(d.elapsed_s)} elapsed</span>
                    )}
                    <span className="font-mono font-semibold text-fg">{pct.toFixed(1)}%</span>
                  </div>
                </div>

                {d.error && (
                  <div className="mt-2 text-[11px] text-danger font-mono break-all">{d.error}</div>
                )}

                {(() => {
                  const st = d.status;
                  const isPaused = st === "paused";
                  const showPause = (st === "downloading" || st === "queued") ? (d.source === "npu" ? !!d.can_pause : true) : !!d.can_pause;
                  const showResume = isPaused || !!d.can_resume;
                  const showRetry = d.can_retry ?? (st === "error" || st === "failed");
                  const showLimit = showPause || showResume || showRetry || isPaused || st === "downloading" || st === "queued";
                  if (!showLimit) return null;
                  const cur = effectiveLimit(d);
                  const known = SPEED_LIMITS.some((l) => l.bps === cur);
                  const busy = busyId === d.id;
                  const btn =
                    "inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[11px] font-medium transition-colors cursor-pointer disabled:opacity-50";
                  return (
                    <div className="nx-dlc-row mt-2.5 pt-2.5 border-t border-line flex flex-wrap items-center gap-2">
                      {isPaused && (
                        <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-purple-500/15 text-purple-600 dark:text-purple-300">
                          Paused
                        </span>
                      )}
                      {showPause && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => runAction(d.id, "/api/downloads/pause", { id: d.id })}
                          className={btn + " border-sky-500/40 text-sky-600 dark:text-sky-300 hover:bg-sky-500/10"}
                        >
                          <Pause className="w-3 h-3" />
                          Pause
                        </button>
                      )}
                      {showResume && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => runAction(d.id, "/api/downloads/resume", { id: d.id })}
                          className={btn + " border-emerald-500/40 text-emerald-600 dark:text-emerald-300 hover:bg-emerald-500/10"}
                        >
                          <Play className="w-3 h-3" />
                          Resume
                        </button>
                      )}
                      {showRetry && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => runAction(d.id, "/api/downloads/retry", { id: d.id })}
                          className={btn + " border-amber-500/40 text-amber-600 dark:text-amber-300 hover:bg-amber-500/10"}
                        >
                          <RotateCcw className="w-3 h-3" />
                          Retry
                        </button>
                      )}
                      <label className="inline-flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-fg-3">
                        Speed limit
                        <select
                          aria-label={"Speed limit for " + (d.basename || d.filename)}
                          value={String(cur)}
                          disabled={busy}
                          onChange={(e) => changeLimit(d, e.target.value)}
                          className="nx-dlc-sel px-2 py-1 rounded-lg border border-line bg-surface-2 text-[11px] font-medium normal-case tracking-normal text-fg cursor-pointer"
                        >
                          {SPEED_LIMITS.map((l) => (
                            <option key={l.bps} value={String(l.bps)}>
                              {l.label}
                            </option>
                          ))}
                          {!known && (
                            <option value={String(cur)}>
                              {"Custom: " + (d.speed_limit_label && Number(d.speed_limit_bps) === cur ? d.speed_limit_label : limitLabel(cur))}
                            </option>
                          )}
                          <option value="custom">Custom…</option>
                        </select>
                      </label>
                    </div>
                  );
                })()}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
