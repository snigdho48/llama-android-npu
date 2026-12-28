"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Check, Copy, Pause, Play, Search, Trash2 } from "lucide-react";
import { useTelemetry } from "./TelemetryProvider";
import { copyToClipboard, formatBytes } from "@/lib/format";

export function LogsView() {
  const { toast } = useTelemetry();
  const [logFile, setLogFile] = useState<"router" | "worker">("router");
  const [live, setLive] = useState(true);
  const [autoScroll, setAutoScroll] = useState(true);
  const [filter, setFilter] = useState("");
  const [content, setContent] = useState("");
  const [size, setSize] = useState(0);
  const [copied, setCopied] = useState(false);

  const preRef = useRef<HTMLPreElement | null>(null);

  useEffect(() => {
    if (!live) return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(`/api/logs/stream?file=${logFile}`);
      es.addEventListener("init", (ev) => {
        try {
          const data = JSON.parse((ev as MessageEvent).data);
          setContent(data.content || "");
          setSize(data.size || 0);
        } catch {
          // ignore
        }
      });
      es.addEventListener("append", (ev) => {
        try {
          const data = JSON.parse((ev as MessageEvent).data);
          if (data.chunk) {
            setContent((prev) => (prev + data.chunk).slice(-250_000));
          }
          if (typeof data.size === "number") setSize(data.size);
        } catch {
          // ignore
        }
      });
    } catch {
      // ignore
    }
    return () => {
      if (es) es.close();
    };
  }, [logFile, live]);

  // One-shot fetch when switching file while paused
  useEffect(() => {
    if (live) return;
    fetch(`/api/logs?file=${logFile}`)
      .then((r) => r.json())
      .then((d) => {
        setContent(d.content || "");
        setSize(d.size || 0);
      })
      .catch(() => {});
  }, [logFile, live]);

  const displayed = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return content;
    return content
      .split("\n")
      .filter((line) => line.toLowerCase().includes(q))
      .join("\n");
  }, [content, filter]);

  useEffect(() => {
    if (autoScroll && preRef.current) {
      preRef.current.scrollTop = preRef.current.scrollHeight;
    }
  }, [displayed, autoScroll]);

  const handleClear = async () => {
    try {
      const res = await fetch("/api/logs/clear", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file: logFile }),
      });
      if (res.ok) {
        toast(`Cleared ${logFile === "router" ? "ai-router.log" : "llama-worker.log"}`, "info");
      }
    } catch {
      toast("Failed to clear log", "error");
    }
  };

  return (
    <div className="flex-1 min-h-0 w-full flex flex-col gap-4">
      <div className="shrink-0 flex flex-col sm:flex-row sm:items-end justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[11px] font-bold uppercase tracking-widest text-fg-3 mb-1.5">
            Live Stream
          </p>
          <h1 className="text-xl sm:text-2xl xl:text-3xl font-bold tracking-tight text-fg">
            Server Logs
          </h1>
          <p className="text-xs text-fg-2 mt-1 tabular-nums">
            Real-time SSE tail · {logFile === "router" ? "ai-router.log" : "llama-worker.log"} ({formatBytes(size)})
          </p>
        </div>

        {/* Segmented File Selector */}
        <div className="inline-flex items-center gap-1 p-1 rounded-full bg-surface-2 border border-line self-start sm:self-auto">
          {(["router", "worker"] as const).map((f) => (
            <button
              key={f}
              onClick={() => setLogFile(f)}
              className={`px-3.5 py-1.5 rounded-full text-xs font-medium transition-all cursor-pointer ${
                logFile === f
                  ? "bg-white dark:bg-neutral-800 text-fg shadow-xs"
                  : "text-neutral-500 hover:text-neutral-900 dark:hover:text-neutral-200"
              }`}
            >
              {f === "router" ? "ai-router.log" : "llama-worker.log"}
            </button>
          ))}
        </div>
      </div>

      {/* Controls */}
      <div className="flex-1 min-h-0 flex flex-col bg-surface-1 rounded-2xl border border-line overflow-hidden">
        <div className="shrink-0 px-4 py-3 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800 flex flex-wrap items-center justify-between gap-2.5">
          <div className="relative flex-1 min-w-0 sm:min-w-[180px] sm:max-w-sm">
            <Search className="w-3.5 h-3.5 text-neutral-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter log lines..."
              className="w-full pl-8 pr-3 py-1.5 rounded-full text-xs bg-surface-1 border border-line focus:outline-none focus:border-neutral-400"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setLive((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border transition-colors cursor-pointer ${
                live
                  ? "bg-emerald-500/10 border-emerald-500/25 text-emerald-600 dark:text-emerald-400"
                  : "border-line text-neutral-600 dark:text-neutral-300"
              }`}
            >
              {live ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
              {live ? "Live" : "Paused"}
            </button>

            <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-full text-xs text-neutral-600 dark:text-neutral-300 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={autoScroll}
                onChange={(e) => setAutoScroll(e.target.checked)}
                className="accent-neutral-900 dark:accent-white"
              />
              Auto-scroll
            </label>

            <button
              onClick={async () => {
                if (await copyToClipboard(displayed)) {
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1600);
                }
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border border-line hover:bg-surface-2 cursor-pointer"
            >
              {copied ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
              Copy
            </button>

            <button
              onClick={handleClear}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border border-line hover:bg-red-500/10 hover:text-red-500 hover:border-red-500/30 cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
              Clear
            </button>
          </div>
        </div>

        <pre
          ref={preRef}
          className="flex-1 min-h-0 p-4 sm:p-5 overflow-auto bg-[#0c0c0c] text-neutral-200 font-mono text-[11.5px] leading-relaxed whitespace-pre-wrap break-words"
        >
          {displayed || "(empty log)"}
        </pre>
      </div>
    </div>
  );
}
