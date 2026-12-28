"use client";

import React from "react";
import type { RecentRequest, TelemetryPoint } from "@/lib/types";
import { shortModelName } from "@/lib/format";

export function LiveTelemetryChart({ history }: { history: TelemetryPoint[] }) {
  const w = 520;
  const h = 150;
  const pad = { top: 14, right: 10, bottom: 22, left: 34 };
  const iw = w - pad.left - pad.right;
  const ih = h - pad.top - pad.bottom;

  const pts = history.length > 1 ? history : [...history, ...(history.length ? [history[0]] : [])];
  const n = Math.max(2, pts.length);

  const toX = (i: number) => pad.left + (i / (n - 1)) * iw;
  const toY = (pct: number) => pad.top + ih - (Math.max(0, Math.min(100, pct)) / 100) * ih;

  const ramPath =
    pts.length > 0
      ? pts.map((p, i) => `${i === 0 ? "M" : "L"}${toX(i).toFixed(1)},${toY(p.ram_pct).toFixed(1)}`).join(" ")
      : "";
  const ramArea =
    pts.length > 0
      ? `${ramPath} L${toX(pts.length - 1).toFixed(1)},${(pad.top + ih).toFixed(1)} L${pad.left.toFixed(1)},${(pad.top + ih).toFixed(1)} Z`
      : "";

  const cpuPath =
    pts.length > 0
      ? pts.map((p, i) => `${i === 0 ? "M" : "L"}${toX(i).toFixed(1)},${toY(p.cpu_pct || 0).toFixed(1)}`).join(" ")
      : "";

  const latest = history[history.length - 1];

  return (
    <div className="bg-surface-1 rounded-2xl border border-line overflow-hidden">
      <div className="px-5 py-3.5 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
            Live Memory &amp; CPU
          </span>
          <span className="text-[11px] text-neutral-400">60s window</span>
        </div>
        <div className="flex items-center gap-3 text-xs tabular-nums">
          <span className="flex items-center gap-1.5 text-neutral-700 dark:text-neutral-200 font-medium">
            <span className="w-2 h-2 rounded-full bg-emerald-500" />
            RAM {latest ? `${latest.ram_pct.toFixed(0)}%` : "—"}
          </span>
          <span className="flex items-center gap-1.5 text-fg-2 font-medium">
            <span className="w-2 h-2 rounded-full bg-sky-500" />
            CPU {latest ? `${(latest.cpu_pct ?? 0).toFixed(0)}%` : "—"}
          </span>
        </div>
      </div>
      <div className="p-4">
        <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-36 overflow-visible">
          <defs>
            <linearGradient id="ramGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#10b981" stopOpacity="0.28" />
              <stop offset="100%" stopColor="#10b981" stopOpacity="0.01" />
            </linearGradient>
          </defs>
          {[0, 25, 50, 75, 100].map((v) => {
            const y = toY(v);
            return (
              <g key={v}>
                <line
                  x1={pad.left}
                  x2={w - pad.right}
                  y1={y}
                  y2={y}
                  className="stroke-neutral-200/70 dark:stroke-neutral-800/80"
                  strokeWidth="1"
                  strokeDasharray={v === 0 ? undefined : "3 3"}
                />
                <text
                  x={pad.left - 6}
                  y={y + 3.5}
                  textAnchor="end"
                  className="fill-neutral-400 dark:fill-neutral-500 text-[10px] tabular-nums"
                >
                  {v}%
                </text>
              </g>
            );
          })}
          {ramArea && <path d={ramArea} fill="url(#ramGrad)" />}
          {ramPath && (
            <path d={ramPath} fill="none" stroke="#10b981" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
          )}
          {cpuPath && (
            <path
              d={cpuPath}
              fill="none"
              stroke="#0ea5e9"
              strokeWidth="1.5"
              strokeOpacity="0.85"
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          )}
          <text x={pad.left} y={h - 4} className="fill-neutral-400 text-[10px]">
            -60s
          </text>
          <text x={w - pad.right} y={h - 4} textAnchor="end" className="fill-neutral-400 text-[10px]">
            Now
          </text>
        </svg>
      </div>
    </div>
  );
}

export function ThroughputChart({ requests }: { requests: RecentRequest[] }) {
  const items = [...requests].filter((r) => r.gen_tps != null).slice(0, 14).reverse();
  const maxTps = Math.max(20, ...items.map((i) => i.gen_tps || 0)) * 1.15;

  return (
    <div className="bg-surface-1 rounded-2xl border border-line overflow-hidden flex flex-col">
      <div className="px-5 py-3.5 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
            Generation Speed
          </span>
          <span className="text-[11px] text-neutral-400">recent completions</span>
        </div>
        <span className="text-xs font-medium text-neutral-600 dark:text-neutral-300 tabular-nums">
          {items.length > 0 ? `Peak ${Math.max(...items.map((i) => i.gen_tps || 0)).toFixed(1)} tok/s` : "Waiting for traffic"}
        </span>
      </div>
      <div className="p-4 flex-1 flex flex-col justify-end min-h-[176px]">
        {items.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center text-center py-6">
            <p className="text-xs font-medium text-fg-2">No completions recorded this session</p>
            <p className="text-[11px] text-fg-3 mt-1">
              Send a message in Chat or call /v1/chat/completions to chart live tok/s
            </p>
          </div>
        ) : (
          <div className="flex items-end gap-2 h-32 pt-4">
            {items.map((r) => {
              const tps = r.gen_tps || 0;
              const pct = Math.max(8, Math.round((tps / maxTps) * 100));
              return (
                <div
                  key={r.id}
                  className="flex-1 flex flex-col items-center justify-end gap-1.5 h-full group min-w-0"
                  title={`${shortModelName(r.model)}: ${tps.toFixed(1)} tok/s (${r.gen_tokens ?? 0} tok)`}
                >
                  <span className="text-[10px] font-medium text-fg-2 tabular-nums opacity-80 group-hover:opacity-100">
                    {tps.toFixed(0)}
                  </span>
                  <div className="w-full max-w-[32px] flex-1 flex items-end">
                    <div
                      className="w-full rounded-t-lg bg-neutral-900 dark:bg-neutral-100 group-hover:bg-emerald-500 dark:group-hover:bg-emerald-400 transition-all duration-300"
                      style={{ height: `${pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
