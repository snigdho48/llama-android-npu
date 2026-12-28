"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowUpRight,
  Cpu,
  Gauge,
  HardDrive,
  Loader2,
  MessageSquare,
  Play,
  Power,
  RefreshCw,
  RotateCcw,
  Thermometer,
  Zap,
} from "lucide-react";
import { useTelemetry } from "./TelemetryProvider";
import { MemoryUsageBars } from "./MemoryUsageBars";
import { LiveTelemetryChart, ThroughputChart } from "./RealtimeCharts";
import { formatBytes, formatCtx, formatDuration, formatModelDisplay, formatNumber, getProcessorBadge, relativeTime, shortModelName } from "@/lib/format";

export function DashboardView() {
  const [cancelingReq, setCancelingReq] = useState<string | null>(null);
  const cancelLiveRequest = async (requestId: string) => {
    setCancelingReq(requestId);
    try {
      await fetch("/api/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-NX-UI": "1" },
        body: JSON.stringify({ request_id: requestId }),
      });
    } catch {
      // ignore; telemetry refresh will show the real state
    } finally {
      setTimeout(() => setCancelingReq(null), 1500);
    }
  };
  const { status, models, history, recentRequests, sessionStats, loadModel, unloadModel, clearStats, restartRouter } =
    useTelemetry();
  const [confirmClear, setConfirmClear] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const mem = status?.memory;

  const activeModelObj = models.find((m) => m.id === status?.loaded_model || m.id === status?.loading_model);
  const timings = status?.last_timings;

  const handleUnload = async () => {
    setBusyAction("unload");
    await unloadModel();
    setBusyAction(null);
  };

  const handleRestart = async () => {
    setBusyAction("restart");
    await restartRouter();
    setTimeout(() => setBusyAction(null), 2000);
  };

  return (
    <div className="w-full space-y-5 sm:space-y-6">
      {/* oMLX Serving Status Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-widest text-fg-3 mb-1.5">
            Serving Status
          </p>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-fg">
            System Overview
          </h1>
          <p className="text-xs text-fg-2 mt-1">
            {status?.soc || "Snapdragon 8 Elite (SM8750) · Hexagon NPU"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!confirmClear ? (
            <button
              onClick={() => setConfirmClear(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium text-neutral-600 dark:text-neutral-300 border border-line hover:bg-surface-2 transition-colors cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Clear Stats
            </button>
          ) : (
            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-red-500/10 border border-red-500/20 text-xs">
              <span className="text-red-600 dark:text-red-400 font-medium">Reset session?</span>
              <button
                onClick={async () => {
                  await clearStats();
                  setConfirmClear(false);
                }}
                className="px-2 py-0.5 rounded-full bg-red-500 text-white font-medium hover:bg-red-600 cursor-pointer"
              >
                Yes
              </button>
              <button
                onClick={() => setConfirmClear(false)}
                className="px-2 py-0.5 rounded-full text-neutral-500 hover:text-neutral-900 dark:hover:text-white cursor-pointer"
              >
                No
              </button>
            </div>
          )}

          <button
            onClick={handleRestart}
            disabled={busyAction === "restart"}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium text-neutral-600 dark:text-neutral-300 border border-line hover:bg-surface-2 transition-colors cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busyAction === "restart" ? "animate-spin" : ""}`} />
            Restart
          </button>
        </div>
      </div>

      {/* oMLX Signature Block: Active Models + Memory Pressure Header */}
      <section className="bg-surface-1 rounded-2xl border border-line overflow-hidden">
        <div className="px-5 py-4 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Activity className="w-4 h-4 text-neutral-500" />
            <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
              Active Model
            </span>
            {status?.active_requests ? (
              <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-sky-500/15 text-sky-600 dark:text-sky-400">
                {status.active_requests} active req
              </span>
            ) : null}
          </div>

          {/* System memory usage: RAM + UFS swap + zram (whole phone, not this model) */}
          <MemoryUsageBars mem={mem} variant="inline" />
        </div>

        <div className="p-5">
          {status?.loading_model ? (
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-4 rounded-xl border border-amber-500/25 bg-amber-500/5">
              <div className="flex items-center gap-3.5 min-w-0">
                <div className="w-10 h-10 rounded-xl bg-amber-500/15 text-amber-500 flex items-center justify-center shrink-0">
                  <Loader2 className="w-5 h-5 animate-spin" />
                </div>
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <p className="font-semibold text-sm truncate">{status.loading_model}</p>
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-amber-500/15 text-amber-600 dark:text-amber-400 tabular-nums">
                      Loading · {status.loading_elapsed?.toFixed(1) ?? "0.0"}s
                    </span>
                  </div>
                  <p className="text-xs text-fg-2 mt-0.5">
                    Initializing llama-server on {activeModelObj?.device || "HTP0"} · Context{" "}
                    {formatCtx(activeModelObj?.ctx_size)}
                  </p>
                </div>
              </div>
              <button
                onClick={handleUnload}
                className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-medium border border-neutral-200 dark:border-neutral-700 hover:bg-surface-2 transition-colors cursor-pointer shrink-0"
              >
                <Power className="w-3.5 h-3.5" />
                Cancel
              </button>
            </div>
          ) : status?.loaded_model ? (
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
              <div className="flex items-start sm:items-center gap-3.5 min-w-0">
                <div className="w-11 h-11 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-500 flex items-center justify-center shrink-0">
                  <Cpu className="w-5 h-5" />
                </div>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-semibold text-base tracking-tight truncate">{status.loaded_model}</h2>
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                      Loaded
                    </span>
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-mono font-medium bg-surface-2 text-fg-2">
                      {activeModelObj?.device || "HTP0"}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-2 mt-1.5 tabular-nums">
                    <span>RSS {formatBytes(status.worker_rss)}</span>
                    <span>Ctx {formatCtx(activeModelObj?.ctx_size)}</span>
                    <span>Quant {activeModelObj?.quant || "GGUF"}</span>
                    {status.load_seconds != null && <span>Loaded in {status.load_seconds}s</span>}
                    <span>Idle {formatDuration(status.idle_seconds)}</span>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <Link
                  href="/admin/chat/"
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-accent text-on-accent hover:bg-accent-hover transition-opacity"
                >
                  <MessageSquare className="w-3.5 h-3.5" />
                  Open Chat
                </Link>
                <button
                  onClick={handleUnload}
                  disabled={busyAction === "unload"}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-medium border border-line text-neutral-700 dark:text-neutral-200 hover:bg-red-500/10 hover:text-red-600 dark:hover:text-red-400 hover:border-red-500/30 transition-colors cursor-pointer disabled:opacity-50"
                >
                  <Power className="w-3.5 h-3.5" />
                  Unload
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-medium text-fg">
                    No model loaded — memory is completely free
                  </p>
                  <p className="text-xs text-fg-2 mt-0.5">
                    Pick a model below to load onto Hexagon NPU, or send any OpenAI API request for auto-load.
                  </p>
                </div>
                <Link
                  href="/admin/models/"
                  className="inline-flex items-center gap-1 text-xs font-medium text-fg-2 hover:text-fg shrink-0"
                >
                  Manage all ({models.length})
                  <ArrowUpRight className="w-3.5 h-3.5" />
                </Link>
              </div>

              {models.length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                  {models.filter((m) => !m.type || m.type === "llm").slice(0, 6).map((m) => {
                    const info = formatModelDisplay(m);
                    const proc = getProcessorBadge(m);
                    return (
                      <div
                        key={m.id}
                        className="flex items-center justify-between gap-3 p-3.5 rounded-xl border border-line bg-surface-2/35 hover:border-line-strong hover:bg-surface-2/70 transition-colors"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <p className="text-xs font-semibold text-fg truncate">{info.name}</p>
                            {info.paramSize && (
                              <span className="px-1.5 py-0.5 rounded bg-surface-2 text-fg-2 font-mono text-[10px]">
                                {info.paramSize}
                              </span>
                            )}
                            <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${proc.pillClass}`}>
                              {proc.label}
                            </span>
                            {info.uncensored && (
                              <span className="px-1.5 py-0.5 rounded bg-warning/15 text-warning text-[10px] font-medium">
                                Uncensored
                              </span>
                            )}
                          </div>
                          <p className="text-[11px] text-fg-3 mt-1 tabular-nums font-mono">
                            {info.quant || m.quant} · {formatBytes(m.size)}
                          </p>
                        </div>
                        <button
                          onClick={() => loadModel(m.id)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-semibold bg-accent text-on-accent hover:bg-accent-hover transition-colors shrink-0 cursor-pointer"
                        >
                          <Play className="w-3 h-3 fill-current" />
                          Load
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      </section>

      {/* Live Telemetry KPI Cards */}
      <section className="grid grid-cols-1 min-[420px]:grid-cols-2 xl:grid-cols-3 gap-3 sm:gap-4">
        {/* 1. Generation Speed + Sparkline */}
        <div className="bg-surface-1 rounded-2xl border border-line p-4 sm:p-5">
          <div className="flex items-center justify-between text-fg-2 mb-2.5">
            <span className="text-[11px] font-bold uppercase tracking-wider">Gen Speed</span>
            <Zap className="w-4 h-4 text-emerald-500" />
          </div>
          <div className="flex items-end justify-between gap-2">
            <div className="text-2xl sm:text-3xl font-bold tracking-tight tabular-nums">
              {timings?.gen_tps != null ? timings.gen_tps.toFixed(1) : "—"}
              <span className="text-xs font-normal text-neutral-400 ml-1">tok/s</span>
            </div>
            {status?.toks_series && status.toks_series.length >= 2 && (
              <svg viewBox="0 0 84 26" className="w-20 h-6 overflow-visible shrink-0" aria-label="Token rate sparkline">
                {(() => {
                  const pts = status.toks_series.slice(-16);
                  const vals = pts.map((p) => p.gen_tps);
                  const minV = Math.min(...vals);
                  const maxV = Math.max(...vals);
                  const span = Math.max(0.5, maxV - minV);
                  const d = pts
                    .map((p, idx) => {
                      const x = (idx / Math.max(1, pts.length - 1)) * 84;
                      const y = 24 - ((p.gen_tps - minV) / span) * 20;
                      return (idx === 0 ? "M" : "L") + x.toFixed(1) + "," + y.toFixed(1);
                    })
                    .join(" ");
                  return <path d={d} fill="none" stroke="currentColor" strokeWidth="2" className="text-emerald-500" strokeLinecap="round" strokeLinejoin="round" />;
                })()}
              </svg>
            )}
          </div>
          <p className="text-xs text-fg-2 mt-1.5 tabular-nums">
            Rolling avg: {sessionStats?.avg_gen_tps != null ? `${sessionStats.avg_gen_tps.toFixed(1)} tok/s` : "—"}
          </p>
        </div>

        {/* 2. Prefill & TTFT */}
        <div className="bg-surface-1 rounded-2xl border border-line p-4 sm:p-5">
          <div className="flex items-center justify-between text-fg-2 mb-2.5">
            <span className="text-[11px] font-bold uppercase tracking-wider">Prefill &amp; TTFT</span>
            <Activity className="w-4 h-4 text-sky-500" />
          </div>
          <div className="text-2xl sm:text-3xl font-bold tracking-tight tabular-nums">
            {timings?.prompt_tps != null ? timings.prompt_tps.toFixed(1) : "—"}
            <span className="text-xs font-normal text-neutral-400 ml-1">tok/s</span>
          </div>
          <p className="text-xs text-fg-2 mt-1.5 tabular-nums">
            TTFT: {timings?.ttft_ms != null ? `${Math.round(timings.ttft_ms)} ms` : sessionStats?.last_ttft_ms != null ? `${Math.round(sessionStats.last_ttft_ms)} ms` : "—"}
            {sessionStats?.avg_latency_s != null ? ` · Avg ${sessionStats.avg_latency_s.toFixed(1)}s` : ""}
          </p>
        </div>

        {/* 3. Session & Tokens */}
        <div className="bg-surface-1 rounded-2xl border border-line p-4 sm:p-5">
          <div className="flex items-center justify-between text-fg-2 mb-2.5">
            <span className="text-[11px] font-bold uppercase tracking-wider">Session &amp; Tokens</span>
            <Gauge className="w-4 h-4 text-violet-500" />
          </div>
          <div className="text-2xl sm:text-3xl font-bold tracking-tight tabular-nums">
            {formatNumber(sessionStats?.total_requests ?? 0)}
            <span className="text-xs font-normal text-neutral-400 ml-1">reqs</span>
            {status?.active_downloads ? (
              <span className="ml-2 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-500/15 text-amber-600 dark:text-amber-400 align-middle">
                {status.active_downloads} DL
              </span>
            ) : null}
          </div>
          <p className="text-xs text-fg-2 mt-1.5 tabular-nums">
            {formatNumber(sessionStats?.total_prompt_tokens ?? 0)} in · {formatNumber(sessionStats?.total_gen_tokens ?? 0)} out · Up {formatDuration(status?.router_uptime)}
          </p>
        </div>

        {/* 4. RAM & Swap Breakdown */}
        <div className="bg-surface-1 rounded-2xl border border-line p-4 sm:p-5">
          <div className="flex items-center justify-between text-fg-2 mb-2.5">
            <span className="text-[11px] font-bold uppercase tracking-wider">RAM &amp; Swap</span>
            <HardDrive className="w-4 h-4" />
          </div>
          <div className="text-2xl sm:text-3xl font-bold tracking-tight tabular-nums">
            {mem ? formatBytes(mem.used) : "—"}
            <span className="text-xs font-normal text-neutral-400 ml-1">/ {mem ? formatBytes(mem.total) : "—"}</span>
          </div>
          <div className="text-[11px] text-fg-2 mt-1 mb-3 tabular-nums">
            Free {mem ? formatBytes(mem.available) : "—"}
          </div>
          <MemoryUsageBars mem={mem} variant="card" />
        </div>

        {/* 5. CPU & Adreno 830 GPU */}
        <div className="bg-surface-1 rounded-2xl border border-line p-4 sm:p-5">
          <div className="flex items-center justify-between text-fg-2 mb-2.5">
            <span className="text-[11px] font-bold uppercase tracking-wider">CPU &amp; Adreno GPU</span>
            <Cpu className="w-4 h-4" />
          </div>
          <div className="text-2xl sm:text-3xl font-bold tracking-tight tabular-nums">
            {status?.cpu_percent != null ? `${status.cpu_percent.toFixed(0)}%` : "—"}
            <span className="text-xs font-normal text-neutral-400 ml-1.5">
              GPU {status?.gpu_busy_pct != null ? `${status.gpu_busy_pct.toFixed(0)}%` : "—"}
            </span>
          </div>
          <p className="text-xs text-fg-2 mt-1.5 tabular-nums">
            {status?.cpu_cores ?? "—"} cores · Load {status?.loadavg ?? "—"}
            {status?.gpu_freq_mhz != null ? ` · ${status.gpu_freq_mhz} MHz` : ""}
          </p>
        </div>

        {/* 6. Thermals & Storage */}
        <div className="bg-surface-1 rounded-2xl border border-line p-4 sm:p-5">
          <div className="flex items-center justify-between text-fg-2 mb-2.5">
            <span className="text-[11px] font-bold uppercase tracking-wider">Thermals &amp; Storage</span>
            <Thermometer className="w-4 h-4 text-amber-500" />
          </div>
          <div className="text-2xl sm:text-3xl font-bold tracking-tight tabular-nums">
            {status?.soc_temp_c != null ? `${status.soc_temp_c.toFixed(0)}°C` : "—"}
            {status?.battery_temp_c != null && (
              <span className="text-xs font-medium text-neutral-400 ml-2">
                Bat {status.battery_temp_c.toFixed(0)}°C{status.battery_percent != null ? ` (${status.battery_percent}%)` : ""}
              </span>
            )}
          </div>
          <p className="text-xs text-fg-2 mt-1.5 tabular-nums">
            Storage free: {status?.storage?.free ? formatBytes(status.storage.free) : "—"}
          </p>
        </div>
      </section>

      {/* Live Charts */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <LiveTelemetryChart history={history} />
        <ThroughputChart requests={recentRequests} />
      </section>

      {/* Recent Requests Table */}
      <section className="bg-surface-1 rounded-2xl border border-line overflow-hidden">
        <div className="px-5 py-3.5 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800 flex items-center justify-between">
          <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
            Recent Requests
          </span>
          <span className="text-xs text-neutral-400 tabular-nums">{recentRequests.length} recorded</span>
        </div>
        {recentRequests.length === 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead>
                <tr className="border-b border-neutral-200/80 dark:border-neutral-800 text-[11px] uppercase tracking-wider text-neutral-400">
                  <th className="px-5 py-3 font-semibold">Model</th>
                  <th className="px-3 py-3 font-semibold">Mode</th>
                  <th className="px-3 py-3 font-semibold">Status</th>
                  <th className="px-3 py-3 font-semibold">TTFT</th>
                  <th className="px-3 py-3 font-semibold">Prompt</th>
                  <th className="px-3 py-3 font-semibold">Gen</th>
                  <th className="px-3 py-3 font-semibold">Tokens</th>
                  <th className="px-3 py-3 font-semibold">Latency</th>
                  <th className="px-5 py-3 font-semibold text-right">Time</th>
                </tr>
              </thead>
            </table>
            <div className="px-5 py-10 text-center text-xs text-fg-2">
              No inference requests yet in this session.
            </div>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead>
                <tr className="border-b border-neutral-200/80 dark:border-neutral-800 text-[11px] uppercase tracking-wider text-neutral-400">
                  <th className="px-5 py-3 font-semibold">Model</th>
                  <th className="px-3 py-3 font-semibold">Mode</th>
                  <th className="px-3 py-3 font-semibold">Status</th>
                  <th className="px-3 py-3 font-semibold">TTFT</th>
                  <th className="px-3 py-3 font-semibold">Prompt</th>
                  <th className="px-3 py-3 font-semibold">Gen</th>
                  <th className="px-3 py-3 font-semibold">Tokens</th>
                  <th className="px-3 py-3 font-semibold">Latency</th>
                  <th className="px-5 py-3 font-semibold text-right">Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100 dark:divide-neutral-800/70 tabular-nums">
                {recentRequests.slice(0, 15).map((r) => {
                  const d = formatModelDisplay(r.model);
                  const isImg = r.mode === "image" || (r.model || "").startsWith("img:");
                  const isVid = r.mode === "video" || (r.model || "").startsWith("vid:");
                  const state =
                    r.state ||
                    (r.live ? "processing" : r.status === 499 ? "canceled" : (r.status ?? 200) >= 400 ? "failed" : "completed");
                  const isLive = state === "processing" || state === "queued";
                  const pill: Record<string, string> = {
                    processing: "bg-amber-500/15 text-amber-600 dark:text-amber-400",
                    queued: "bg-neutral-500/15 text-neutral-600 dark:text-neutral-300",
                    completed: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400",
                    canceled: "bg-slate-500/15 text-slate-500 dark:text-slate-400",
                    failed: "bg-rose-500/15 text-rose-600 dark:text-rose-400",
                  };
                  const label: Record<string, string> = {
                    processing: "Processing",
                    queued: "Queued",
                    completed: "Completed",
                    canceled: "Canceled",
                    failed: "Failed",
                  };
                  return (
                    <tr key={r.id} className="hover:bg-neutral-50/60 dark:hover:bg-neutral-900/40">
                      <td className="px-5 py-3 font-medium text-fg max-w-[200px] truncate">
                        <span>{d.name}</span>
                        {d.paramSize && (
                          <span className="ml-1.5 px-1 py-0.5 rounded bg-surface-2 text-[10px] font-mono text-neutral-500">
                            {d.paramSize}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <span
                          className={
                            "px-1.5 py-0.5 rounded text-[10px] font-semibold " +
                            (isImg
                              ? "bg-fuchsia-500/15 text-fuchsia-600 dark:text-fuchsia-400"
                              : isVid
                                ? "bg-violet-500/15 text-violet-600 dark:text-violet-400"
                                : "bg-sky-500/15 text-sky-600 dark:text-sky-400")
                          }
                        >
                          {isImg ? "Image" : isVid ? "Video" : "Text"}
                        </span>
                      </td>
                      <td className="px-3 py-3 whitespace-nowrap">
                        <span className="inline-flex items-center gap-1.5">
                          <span
                            className={
                              "inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold " +
                              (pill[state] || pill.completed)
                            }
                          >
                            {state === "processing" && (
                              <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
                            )}
                            {label[state] || state}
                          </span>
                          {isLive && r.request_id && (
                            <button
                              onClick={() => cancelLiveRequest(String(r.request_id))}
                              disabled={cancelingReq === String(r.request_id)}
                              title="Cancel this request"
                              className="px-1.5 py-0.5 rounded border border-line text-[10px] font-medium text-fg-2 hover:text-rose-500 hover:border-rose-500/40 disabled:opacity-50 cursor-pointer"
                            >
                              {cancelingReq === String(r.request_id) ? "Canceling…" : "Cancel"}
                            </button>
                          )}
                        </span>
                      </td>
                      <td className="px-3 py-3 text-fg-2">
                        {r.ttft_ms != null ? `${Math.round(r.ttft_ms)}ms` : "—"}
                      </td>
                      <td className="px-3 py-3 text-fg-2">
                        {r.prompt_tps != null ? `${r.prompt_tps.toFixed(1)} t/s` : "—"}
                      </td>
                      <td className="px-3 py-3 font-semibold text-emerald-600 dark:text-emerald-400">
                        {r.gen_tps != null ? `${r.gen_tps.toFixed(1)} t/s` : "—"}
                      </td>
                      <td className="px-3 py-3 text-fg-2">
                        {r.prompt_tokens != null || r.gen_tokens != null ? `${r.prompt_tokens ?? 0} → ${r.gen_tokens ?? 0}` : "—"}
                      </td>
                      <td className="px-3 py-3 text-fg-2">{r.duration_s != null ? `${r.duration_s}s` : "—"}</td>
                      <td className="px-5 py-3 text-right text-neutral-400">{relativeTime(r.ts)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
