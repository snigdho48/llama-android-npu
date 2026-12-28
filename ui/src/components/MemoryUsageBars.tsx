"use client";

import React from "react";
import type { MemoryInfo } from "@/lib/types";

type Row = {
  key: string;
  label: string;
  used: number | null; // bytes
  total: number | null; // bytes
  inactive?: boolean;
  title: string;
};

const MB = 1024 * 1024;

function gb(bytes: number | null): string {
  if (bytes == null || !Number.isFinite(bytes)) return "—";
  return (bytes / (1024 * 1024 * 1024)).toFixed(1);
}

function pctOf(used: number | null, total: number | null): number {
  if (used == null || total == null || total <= 0) return 0;
  return Math.min(100, Math.max(0, (used / total) * 100));
}

function barColor(key: string, pct: number): string {
  if (key === "ram") return pct >= 88 ? "bg-rose-500" : pct >= 72 ? "bg-amber-500" : "bg-emerald-500";
  if (key === "ufs") return pct >= 85 ? "bg-rose-500" : "bg-sky-500";
  return pct >= 85 ? "bg-rose-500" : "bg-violet-500";
}

export function memoryRows(mem: MemoryInfo | undefined | null): Row[] {
  const devs = mem?.swap_devices ?? [];
  const ufsDevs = devs.filter((d) => d.kind !== "zram" && !d.path.includes("zram"));
  const zramDevs = devs.filter((d) => d.kind === "zram" || d.path.includes("zram"));

  let ufsTotal: number | null = null;
  let ufsUsed: number | null = null;
  let ufsActive: boolean | undefined = mem?.ufs_swap_active;
  if (mem?.ufs_swap_total_mb != null) {
    ufsTotal = mem.ufs_swap_total_mb * MB;
    ufsUsed = (mem.ufs_swap_used_mb ?? 0) * MB;
  } else if (devs.length > 0) {
    ufsTotal = ufsDevs.reduce((a, d) => a + d.total, 0);
    ufsUsed = ufsDevs.reduce((a, d) => a + d.used, 0);
  }
  if (ufsActive == null && devs.length > 0) ufsActive = ufsDevs.length > 0;

  let zTotal: number | null = null;
  let zUsed: number | null = null;
  if (mem?.zram_total_mb != null) {
    zTotal = mem.zram_total_mb * MB;
    zUsed = (mem.zram_used_mb ?? 0) * MB;
  } else if (zramDevs.length > 0) {
    zTotal = zramDevs.reduce((a, d) => a + d.total, 0);
    zUsed = zramDevs.reduce((a, d) => a + d.used, 0);
  }

  return [
    {
      key: "ram",
      label: "RAM",
      used: mem ? mem.used : null,
      total: mem ? mem.total : null,
      title: "System RAM used by the whole phone, including Android and other apps",
    },
    {
      key: "ufs",
      label: "UFS Swap",
      used: ufsUsed,
      total: ufsTotal,
      inactive: mem ? ufsActive === false : false,
      title: "UFS storage swapfile (/data/local/swapfile)",
    },
    {
      key: "zram",
      label: "zram",
      used: zUsed,
      total: zTotal,
      title: "Compressed RAM swap (zram)",
    },
  ];
}

/**
 * RAM / UFS Swap / zram usage bars.
 * variant "inline": compact stacked rows for the Active Model header.
 * variant "card": slightly larger rows for the Dashboard RAM & Swap card.
 */
export function MemoryUsageBars({
  mem,
  variant = "card",
  className = "",
}: {
  mem: MemoryInfo | undefined | null;
  variant?: "inline" | "card";
  className?: string;
}) {
  const rows = memoryRows(mem);
  const inline = variant === "inline";
  return (
    <div
      data-nx-memory-bars={variant}
      className={`flex flex-col min-w-0 ${inline ? "gap-1.5 w-full sm:w-[22rem]" : "gap-2.5 w-full"} ${className}`}
    >
      {rows.map((r) => {
        const pct = pctOf(r.used, r.total);
        const hasData = r.used != null && r.total != null;
        return (
          <div
            key={r.key}
            data-nx-mem-row={r.key}
            title={r.title}
            className="grid grid-cols-[4.25rem_minmax(2.5rem,1fr)_auto] items-center gap-2 sm:gap-2.5 min-w-0"
          >
            <span
              className={`font-semibold uppercase tracking-wider text-fg-3 whitespace-nowrap ${
                inline ? "text-[10px] sm:text-[11px]" : "text-[11px]"
              }`}
            >
              {r.label}
            </span>
            <div
              className={`w-full rounded-full bg-neutral-200 dark:bg-neutral-800 overflow-hidden ${
                inline ? "h-1.5" : "h-2"
              }`}
            >
              {!r.inactive && (
                <div
                  className={`h-full rounded-full transition-all duration-500 ${barColor(r.key, pct)}`}
                  style={{ width: `${hasData && pct > 0 ? Math.max(1.5, pct) : 0}%` }}
                />
              )}
            </div>
            <span
              className={`font-medium tabular-nums whitespace-nowrap text-right ${
                inline ? "text-[11px]" : "text-xs"
              } ${r.inactive ? "text-amber-500" : "text-fg-2"}`}
            >
              {r.inactive
                ? "Inactive"
                : hasData
                  ? `${gb(r.used)} / ${gb(r.total)} GB (${pct.toFixed(0)}%)`
                  : "—"}
            </span>
          </div>
        );
      })}
    </div>
  );
}
