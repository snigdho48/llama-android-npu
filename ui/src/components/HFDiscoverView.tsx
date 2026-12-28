"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  CheckCircle2,
  Download,
  ExternalLink,
  Heart,
  Link2,
  Loader2,
  Lock,
  Search,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import { useTelemetry } from "./TelemetryProvider";
import { CopyNameButton } from "./CopyNameButton";
import { formatBytes, formatDuration, formatNumber } from "@/lib/format";
import type { DownloadJob, HFModelDetail, HFSearchItem } from "@/lib/types";

const QUICK_CHIPS = ["Qwen3.5", "Gemma 4", "Llama 3.2", "Heretic", "DeepSeek", "Q4_0"];

export function ActiveDownloadsBar({
  downloads,
  onCancel,
}: {
  downloads: DownloadJob[];
  onCancel: (id: string) => void;
}) {
  const visible = downloads.filter((d) => d.status === "downloading" || Date.now() / 1000 - d.updated_at < 60);
  if (visible.length === 0) return null;

  return (
    <div className="space-y-2">
      {visible.map((d) => {
        const pct = d.total > 0 ? Math.min(100, Math.round((d.downloaded / d.total) * 100)) : 0;
        const isActive = d.status === "downloading";
        return (
          <div
            key={d.id}
            className="bg-surface-1 rounded-2xl border border-line p-4 space-y-2.5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                {isActive ? (
                  <Loader2 className="w-4 h-4 text-sky-500 animate-spin shrink-0" />
                ) : d.status === "done" ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                ) : (
                  <X className="w-4 h-4 text-red-500 shrink-0" />
                )}
                <div className="min-w-0">
                  <p className="text-xs font-semibold truncate">{d.basename}</p>
                  {d.repo_id && <p className="text-[11px] text-neutral-500 truncate">{d.repo_id}</p>}
                </div>
              </div>

              <div className="flex items-center gap-2.5 text-xs tabular-nums">
                {isActive ? (
                  <>
                    <span className="text-fg-2">
                      {formatBytes(d.downloaded)}
                      {d.total > 0 ? " / " + formatBytes(d.total) : ""}
                    </span>
                    {d.speed_bps > 0 && (
                      <span className="font-mono text-sky-600 dark:text-sky-400">
                        {(d.speed_bps / (1024 * 1024)).toFixed(1)} MB/s
                      </span>
                    )}
                    {d.eta_s != null && <span className="text-neutral-400">ETA {formatDuration(d.eta_s)}</span>}
                    <button
                      onClick={() => onCancel(d.id)}
                      className="px-2.5 py-1 rounded-lg text-[11px] font-medium border border-line hover:bg-red-500/10 hover:text-red-500 cursor-pointer"
                    >
                      Cancel
                    </button>
                  </>
                ) : d.status === "done" ? (
                  <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                    Installed ({formatBytes(d.downloaded)})
                  </span>
                ) : d.status === "canceled" ? (
                  <span className="text-neutral-400">Canceled</span>
                ) : (
                  <span className="text-red-500">{d.error || "Download failed"}</span>
                )}
              </div>
            </div>

            {isActive && (
              <div className="w-full h-1.5 rounded-full bg-neutral-200 dark:bg-neutral-800 overflow-hidden">
                <div
                  className="h-full rounded-full bg-sky-500 transition-all duration-300"
                  style={{ width: (pct > 0 ? pct : 4) + "%" }}
                />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function HFDiscoverView() {
  const { models, downloads, toast } = useTelemetry();
  const [query, setQuery] = useState("Qwen3.5");
  const [sort, setSort] = useState<"downloads" | "likes" | "lastModified">("downloads");
  const [results, setResults] = useState<HFSearchItem[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [pageSize, setPageSize] = useState<24 | 48 | 96>(24);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  // The query/sort/page size that produced the currently shown results (used by Load more).
  const activeSearch = useRef<{ q: string; sort: string; limit: number }>({ q: "Qwen3.5", sort: "downloads", limit: 24 });
  const searchSeq = useRef(0);

  const [directInput, setDirectInput] = useState("");
  const [directBusy, setDirectBusy] = useState(false);

  // Model Details Drawer
  const [selectedRepo, setSelectedRepo] = useState<string | null>(null);
  const [detail, setDetail] = useState<HFModelDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [showReadme, setShowReadme] = useState(false);

  // Variant modal: Escape closes it; lock background scrolling while it is open.
  const detailsOpen = selectedRepo !== null;
  useEffect(() => {
    if (!detailsOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelectedRepo(null);
    };
    window.addEventListener("keydown", onKey);
    const body = document.body;
    const html = document.documentElement;
    const prevBody = body.style.overflow;
    const prevHtml = html.style.overflow;
    body.style.overflow = "hidden";
    html.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      body.style.overflow = prevBody;
      html.style.overflow = prevHtml;
    };
  }, [detailsOpen]);

  const runSearch = useCallback(
    async (qText: string, sortBy: "downloads" | "likes" | "lastModified", limit: number = pageSize) => {
      const seq = ++searchSeq.current;
      setSearching(true);
      setSearchError(null);
      setLoadMoreError(null);
      setLoadingMore(false);
      activeSearch.current = { q: qText, sort: sortBy, limit };
      try {
        const sp = new URLSearchParams({ q: qText, sort: sortBy, limit: String(limit) });
        const res = await fetch("/api/hf/search?" + sp.toString());
        const data = await res.json();
        if (seq !== searchSeq.current) return;
        if (!res.ok) {
          setSearchError(data.error || "Search failed");
          setResults([]);
          setNextCursor(null);
          setHasMore(false);
          return;
        }
        const list: HFSearchItem[] = data.results || data.models || [];
        const seen = new Set<string>();
        setResults(list.filter((m) => (seen.has(m.id) ? false : (seen.add(m.id), true))));
        setNextCursor(data.next_cursor || null);
        setHasMore(Boolean(data.has_more && data.next_cursor));
      } catch (e) {
        if (seq !== searchSeq.current) return;
        setSearchError("Network error: " + String(e));
      } finally {
        if (seq === searchSeq.current) setSearching(false);
      }
    },
    [pageSize]
  );

  const loadMore = useCallback(async () => {
    if (!nextCursor || loadingMore || searching) return;
    const seq = searchSeq.current;
    const { q, sort: sortBy, limit } = activeSearch.current;
    setLoadingMore(true);
    setLoadMoreError(null);
    try {
      const sp = new URLSearchParams({ q, sort: sortBy, limit: String(limit), cursor: nextCursor });
      const res = await fetch("/api/hf/search?" + sp.toString());
      const data = await res.json();
      if (seq !== searchSeq.current) return;
      if (!res.ok) {
        setLoadMoreError(data.error || "Could not load more results");
        return;
      }
      const list: HFSearchItem[] = data.results || data.models || [];
      setResults((prev) => {
        const seen = new Set(prev.map((m) => m.id));
        const fresh = list.filter((m) => (seen.has(m.id) ? false : (seen.add(m.id), true)));
        return fresh.length ? [...prev, ...fresh] : prev;
      });
      const nc: string | null = data.next_cursor || null;
      setNextCursor(nc);
      setHasMore(Boolean(data.has_more && nc && nc !== nextCursor));
    } catch (e) {
      if (seq === searchSeq.current) setLoadMoreError("Network error: " + String(e));
    } finally {
      if (seq === searchSeq.current) setLoadingMore(false);
    }
  }, [nextCursor, loadingMore, searching]);

  useEffect(() => {
    runSearch(query, sort);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sort]);

  const openDetails = async (repoId: string) => {
    setSelectedRepo(repoId);
    setDetail(null);
    setDetailError(null);
    setDetailLoading(true);
    setShowReadme(false);
    try {
      const res = await fetch("/api/hf/model?repo=" + encodeURIComponent(repoId));
      const data = await res.json();
      if (!res.ok) {
        setDetailError(data.error || "Could not load model details");
        return;
      }
      setDetail(data);
    } catch (e) {
      setDetailError("Failed to fetch model details: " + String(e));
    } finally {
      setDetailLoading(false);
    }
  };

  const startDownload = async (payload: { repo_id?: string; filename?: string; url?: string }) => {
    try {
      const res = await fetch("/api/hf/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        toast(data.error || "Download failed to start", "error");
        return;
      }
      toast("Downloading " + (data.download?.basename || payload.filename || "model") + "…", "info");
    } catch (e) {
      toast("Download error: " + String(e), "error");
    }
  };

  const handleDirectAction = async () => {
    const val = directInput.trim();
    if (!val) return;
    if (/^https?:\/\//i.test(val) && val.toLowerCase().includes(".gguf")) {
      setDirectBusy(true);
      await startDownload({ url: val });
      setDirectInput("");
      setDirectBusy(false);
      return;
    }
    const repoMatch = val.replace(/^https?:\/\/huggingface\.co\//i, "").replace(/\/tree\/.*$/, "").replace(/\/blob\/.*$/, "").trim();
    if (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repoMatch)) {
      await openDetails(repoMatch);
      return;
    }
    setQuery(val);
    await runSearch(val, sort);
  };

  const installedSet = new Set(models.map((m) => m.filename.toLowerCase()));
  const activeDlNames = new Set(downloads.filter((d) => d.status === "downloading").map((d) => d.basename.toLowerCase()));

  return (
    <div className="space-y-5">
      {/* Search + Direct Repo/URL Bar */}
      <div className="bg-surface-1 rounded-2xl border border-line p-4 sm:p-5 space-y-4">
        <div className="flex flex-col lg:flex-row gap-3">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              runSearch(query, sort);
            }}
            className="flex-1 flex items-center gap-2"
          >
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search Hugging Face GGUF models (e.g. Qwen3.5, Gemma 4, owner/repo)..."
                className="w-full pl-10 pr-3 py-2.5 rounded-xl text-xs sm:text-sm bg-surface-2 border border-line focus:outline-none focus:border-neutral-500"
              />
            </div>
            <button
              type="submit"
              disabled={searching}
              className="px-4 py-2.5 rounded-xl text-xs font-semibold bg-neutral-900 dark:bg-white text-white dark:text-neutral-950 hover:opacity-90 disabled:opacity-50 cursor-pointer shrink-0"
            >
              {searching ? <Loader2 className="w-4 h-4 animate-spin" /> : "Search"}
            </button>
          </form>

          {/* Direct Repo ID or GGUF URL */}
          <div className="flex items-center gap-2 lg:w-[380px]">
            <div className="relative flex-1">
              <Link2 className="w-3.5 h-3.5 text-neutral-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={directInput}
                onChange={(e) => setDirectInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    handleDirectAction();
                  }
                }}
                placeholder="owner/repo or direct .gguf URL"
                className="w-full pl-8 pr-3 py-2.5 rounded-xl text-xs bg-surface-2 border border-line focus:outline-none focus:border-neutral-500"
              />
            </div>
            <button
              onClick={handleDirectAction}
              disabled={directBusy || !directInput.trim()}
              className="px-3.5 py-2.5 rounded-xl text-xs font-medium border border-line hover:bg-surface-2 disabled:opacity-40 cursor-pointer shrink-0"
            >
              Open
            </button>
          </div>
        </div>

        {/* Quick Filter Chips & Sort */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {QUICK_CHIPS.map((chip) => (
              <button
                key={chip}
                onClick={() => {
                  setQuery(chip);
                  runSearch(chip, sort);
                }}
                className={
                  "px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors cursor-pointer " +
                  (query.toLowerCase() === chip.toLowerCase()
                    ? "bg-neutral-900 dark:bg-white text-white dark:text-neutral-950 border-transparent"
                    : "border-line text-fg-2 hover:text-neutral-950 dark:hover:text-white")
                }
              >
                {chip}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex items-center gap-1.5 text-[11px] text-neutral-500">
            <span className="hidden sm:inline">Per page</span>
            <select
              value={pageSize}
              onChange={(e) => {
                const n = Number(e.target.value) as 24 | 48 | 96;
                setPageSize(n);
                runSearch(query, sort, n);
              }}
              className="px-2 py-1 rounded-full bg-surface-2 border border-neutral-200/70 dark:border-neutral-800 text-[11px] font-medium text-fg-2 focus:outline-none cursor-pointer"
            >
              <option value={24}>24</option>
              <option value={48}>48</option>
              <option value={96}>96</option>
            </select>
          </label>
          <div className="inline-flex items-center gap-1 p-1 rounded-full bg-surface-2 border border-neutral-200/70 dark:border-neutral-800 text-[11px]">
            {(
              [
                ["downloads", "Most Downloaded"],
                ["likes", "Most Liked"],
                ["lastModified", "Recent"],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                onClick={() => setSort(k)}
                className={
                  "px-2.5 py-1 rounded-full font-medium transition-colors cursor-pointer " +
                  (sort === k
                    ? "bg-white dark:bg-neutral-800 text-neutral-950 dark:text-white shadow-xs"
                    : "text-neutral-500 hover:text-neutral-900 dark:hover:text-neutral-200")
                }
              >
                {label}
              </button>
            ))}
          </div>
          </div>
        </div>
      </div>

      {/* Results Grid */}
      {searchError && (
        <div className="p-4 rounded-2xl border border-red-500/30 bg-red-500/10 text-xs text-red-600 dark:text-red-300">
          {searchError}
        </div>
      )}

      {searching && results.length === 0 ? (
        <div className="py-16 flex flex-col items-center justify-center gap-2 text-xs text-neutral-500">
          <Loader2 className="w-5 h-5 animate-spin" />
          Searching Hugging Face GGUF repositories…
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
          {results.map((item) => (
            <button
              key={item.id}
              onClick={() => openDetails(item.id)}
              className="text-left p-4 rounded-2xl bg-surface-1 border border-line hover:border-neutral-400 dark:hover:border-neutral-600 transition-all flex flex-col justify-between gap-3 cursor-pointer group"
            >
              <div className="space-y-2 min-w-0">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-[11px] text-neutral-400 truncate">{item.author}</p>
                    <h3 className="text-sm font-semibold text-neutral-950 dark:text-white break-all group-hover:underline">
                      {item.id.includes("/") ? item.id.split("/").slice(1).join("/") : item.id}
                    </h3>
                  </div>
                  {item.gated && (
                    <span
                      title="Gated model (requires HF token in Settings)"
                      className="p-1.5 rounded-lg bg-amber-500/10 text-amber-500 shrink-0"
                    >
                      <Lock className="w-3.5 h-3.5" />
                    </span>
                  )}
                </div>

                <div className="flex flex-wrap gap-1">
                  {item.pipeline_tag && (
                    <span className="px-2 py-0.5 rounded-md text-[10px] font-medium bg-surface-2 text-neutral-600 dark:text-neutral-300">
                      {item.pipeline_tag}
                    </span>
                  )}
                  {item.tags
                    .filter((t) => !t.startsWith("region:") && !t.startsWith("arxiv:") && !t.startsWith("base_model:"))
                    .slice(0, 3)
                    .map((tag) => (
                      <span
                        key={tag}
                        className="px-2 py-0.5 rounded-md text-[10px] bg-neutral-100/70 dark:bg-neutral-900 text-fg-2 truncate max-w-[120px]"
                      >
                        {tag}
                      </span>
                    ))}
                </div>
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-neutral-100 dark:border-neutral-800/80 text-[11px] text-neutral-500 tabular-nums">
                <div className="flex items-center gap-3">
                  <span className="inline-flex items-center gap-1">
                    <Download className="w-3 h-3" />
                    {formatNumber(item.downloads)}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Heart className="w-3 h-3" />
                    {formatNumber(item.likes)}
                  </span>
                </div>
                <span className="text-fg-2 font-medium">View files →</span>
              </div>
            </button>
          ))}
        </div>
      )}

      {/* Pagination: loaded count + Load more */}
      {results.length > 0 && !(searching && results.length === 0) && (
        <div className="flex flex-col items-center gap-2.5 pt-1 pb-2">
          <p className="text-[11px] text-neutral-500 tabular-nums">
            {results.length} model{results.length === 1 ? "" : "s"} loaded
            {activeSearch.current.q ? " for “" + activeSearch.current.q + "”" : ""}
          </p>
          {loadMoreError && (
            <p className="text-[11px] text-red-600 dark:text-red-300">{loadMoreError}</p>
          )}
          {hasMore ? (
            <button
              onClick={loadMore}
              disabled={loadingMore || searching}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-xs font-semibold border border-line bg-surface-1 hover:border-neutral-400 dark:hover:border-neutral-600 disabled:opacity-50 cursor-pointer"
            >
              {loadingMore ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  Loading more…
                </>
              ) : (
                "Load more"
              )}
            </button>
          ) : (
            <p className="text-[11px] text-neutral-400">No more results</p>
          )}
        </div>
      )}

      {/* Model variant / download modal (portaled to <body>: the page wrapper's animation transform would
          otherwise become the containing block for position:fixed and stretch the dialog) */}
      {selectedRepo && typeof document !== "undefined" && createPortal(
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/70 backdrop-blur-xs"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setSelectedRepo(null);
          }}
          data-nx-download-overlay="1"
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="nx-download-title"
            data-nx-download-modal="1"
            className="relative w-full max-w-lg sm:max-w-xl max-h-[85dvh] sm:max-h-[88dvh] flex flex-col overflow-hidden rounded-2xl border border-line bg-surface-1 shadow-2xl nx-pop"
          >
            <div className="shrink-0 px-4 sm:px-5 py-3.5 border-b border-line flex items-start justify-between gap-3 bg-surface-1">
              <div className="min-w-0 flex-1">
                <p className="text-[11px] font-bold uppercase tracking-wider text-neutral-400">Hugging Face Model · Choose a variant</p>
                <div className="flex items-start gap-1.5 mt-0.5 min-w-0">
                  <h2
                    id="nx-download-title"
                    className="text-sm font-semibold font-mono break-all whitespace-normal select-text min-w-0"
                    data-nx-repo-name={selectedRepo}
                  >
                    {selectedRepo}
                  </h2>
                  <CopyNameButton text={selectedRepo} label="repository name" />
                  <a
                    href={"https://huggingface.co/" + selectedRepo}
                    target="_blank"
                    rel="noreferrer"
                    className="text-neutral-400 hover:text-neutral-900 dark:hover:text-white shrink-0 p-0.5"
                    title="Open on Hugging Face"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                </div>
              </div>
              <button
                onClick={() => setSelectedRepo(null)}
                aria-label="Close"
                title="Close (Esc)"
                className="shrink-0 p-1.5 rounded-lg hover:bg-surface-2 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain p-4 sm:p-5 space-y-5" data-nx-download-body="1">
              {detailLoading ? (
                <div className="py-16 flex flex-col items-center justify-center gap-2 text-xs text-neutral-500">
                  <Loader2 className="w-5 h-5 animate-spin" />
                  Fetching GGUF files &amp; model card…
                </div>
              ) : detailError ? (
                <div className="p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-xs text-red-500">
                  {detailError}
                </div>
              ) : detail ? (
                <>
                  {/* Meta pills */}
                  <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-2 text-neutral-700 dark:text-neutral-200">
                      <Download className="w-3.5 h-3.5" /> {formatNumber(detail.downloads)}
                    </span>
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-2 text-neutral-700 dark:text-neutral-200">
                      <Heart className="w-3.5 h-3.5" /> {formatNumber(detail.likes)}
                    </span>
                    {detail.license && (
                      <span className="px-2.5 py-1 rounded-full bg-surface-2 text-neutral-600 dark:text-neutral-300">
                        License: {detail.license}
                      </span>
                    )}
                    {detail.gated && (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-400">
                        <Lock className="w-3 h-3" /> Gated
                      </span>
                    )}
                  </div>

                  {/* GGUF Files List */}
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-neutral-500">
                        GGUF Files ({detail.files.length})
                      </h3>
                      <span className="text-[11px] text-emerald-600 dark:text-emerald-400 inline-flex items-center gap-1">
                        <Zap className="w-3 h-3" /> Q4_0 runs fastest on Hexagon NPU
                      </span>
                    </div>

                    {detail.files.length === 0 ? (
                      <p className="text-xs text-neutral-500 py-4">No .gguf files found in this repository.</p>
                    ) : (
                      <div className="divide-y divide-neutral-200/70 dark:divide-neutral-800 rounded-2xl border border-line overflow-hidden">
                        {detail.files.map((f) => {
                          const isInstalled = f.installed || installedSet.has(f.filename.toLowerCase());
                          const isDownloading = activeDlNames.has(f.filename.toLowerCase());
                          return (
                            <div
                              key={f.path}
                              className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-surface-1"
                            >
                              <div className="min-w-0 space-y-1">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <p className="text-xs font-semibold font-mono break-all whitespace-normal select-text min-w-0" data-nx-variant-name={f.path || f.filename}>{f.path || f.filename}</p>
                                  <CopyNameButton text={f.path || f.filename} label="variant filename" />
                                  <span className="px-1.5 py-0.5 rounded bg-surface-2 font-mono text-[10px]">
                                    {f.quant}
                                  </span>
                                  {f.npu_optimal && (
                                    <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 text-[10px] font-semibold">
                                      <Sparkles className="w-2.5 h-2.5" /> NPU Fast
                                    </span>
                                  )}
                                </div>
                                <p className="text-[11px] text-neutral-500 tabular-nums">
                                  Size {formatBytes(f.size)} · Est. RAM {formatBytes(f.ram_estimate)}
                                </p>
                              </div>

                              <div className="shrink-0">
                                {isInstalled ? (
                                  <span className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-medium bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                                    <CheckCircle2 className="w-3.5 h-3.5" /> Installed
                                  </span>
                                ) : isDownloading ? (
                                  <span className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-medium bg-sky-500/10 text-sky-500">
                                    <Loader2 className="w-3.5 h-3.5 animate-spin" /> Downloading
                                  </span>
                                ) : (
                                  <button
                                    onClick={() => startDownload({ repo_id: detail.id, filename: f.path })}
                                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-neutral-900 dark:bg-white text-white dark:text-neutral-950 hover:opacity-90 cursor-pointer"
                                  >
                                    <Download className="w-3.5 h-3.5" />
                                    Download
                                  </button>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* README Card */}
                  {detail.readme && (
                    <div className="rounded-2xl border border-line overflow-hidden">
                      <button
                        onClick={() => setShowReadme((v) => !v)}
                        className="w-full px-4 py-3 bg-neutral-50/80 dark:bg-neutral-900/60 flex items-center justify-between text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300 cursor-pointer"
                      >
                        <span>Model Card (README)</span>
                        <span className="text-[11px] font-medium normal-case text-neutral-400">
                          {showReadme ? "Hide" : "Expand"}
                        </span>
                      </button>
                      {showReadme && (
                        <div className="p-4 text-xs md-body max-h-[420px] overflow-y-auto text-fg-2">
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>{detail.readme}</ReactMarkdown>
                        </div>
                      )}
                    </div>
                  )}
                </>
              ) : null}
            </div>

            <div className="shrink-0 px-4 sm:px-5 py-3 border-t border-line flex items-center justify-end bg-surface-2/40" data-nx-download-footer="1">
              <button
                onClick={() => setSelectedRepo(null)}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-medium border border-line text-fg-2 hover:text-fg hover:bg-surface-2 cursor-pointer"
              >
                Close
              </button>
            </div>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
