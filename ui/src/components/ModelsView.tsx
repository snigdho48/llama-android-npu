"use client";

import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import {
  Box,
  Check,
  Copy,
  Cpu,
  Download,
  Film,
  FolderSync,
  Image as ImageIcon,
  Loader2,
  MessageSquare,
  Play,
  Power,
  RotateCcw,
  Save,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { ActiveDownloadsBar, HFDiscoverView } from "./HFDiscoverView";
import { CopyNameButton } from "./CopyNameButton";
import { DownloadsView, useDownloadsSummary } from "./DownloadsView";
import { useTelemetry } from "./TelemetryProvider";
import { copyToClipboard, formatBytes, formatCtx, formatModelDisplay, getProcessorBadge } from "@/lib/format";
import type { ModelItem, ModelSettingField, ModelSettingsResponse } from "@/lib/types";

/** The real on-disk / identifier name(s) of a model: filename first, plus the id when it differs. */
function realModelNames(m: ModelItem): string[] {
  const names: string[] = [];
  const filename = (m.filename || "").trim();
  const id = (m.id || "").trim();
  if (filename) names.push(filename);
  if (id && id !== filename && id !== filename.replace(/\.(gguf|safetensors|bin|ckpt)$/i, "")) names.push(id);
  if (names.length === 0 && id) names.push(id);
  return names;
}

/** Full, never-truncated real model name(s) with a one-click Copy button next to each. */
function RealModelName({ m, className }: { m: ModelItem; className?: string }) {
  const names = realModelNames(m);
  return (
    <div className={"flex flex-col gap-1 min-w-0 " + (className || "")} data-nx-real-names="1">
      {names.map((n, i) => (
        <div key={n} className="flex items-start gap-1.5 min-w-0">
          <code
            className="font-mono text-[11px] leading-snug text-fg-2 break-all whitespace-normal select-text min-w-0"
            title={i === 0 ? "Real model name" : "Model id"}
            data-nx-real-name={n}
          >
            {n}
          </code>
          <CopyNameButton text={n} label={i === 0 ? "real model name" : "model id"} />
        </div>
      ))}
    </div>
  );
}

function ModelStatusBadge({ m, elapsed }: { m: ModelItem; elapsed: number | null | undefined }) {
  const isMedia = m.type === "image" || m.type === "video" || m.id.startsWith("img:") || m.id.startsWith("vid:");
  if (m.status === "loaded") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 whitespace-nowrap">
        <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
        {isMedia ? "Running" : "Loaded"}
      </span>
    );
  }
  if (m.status === "loading") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-500/15 text-amber-700 dark:text-amber-300 tabular-nums whitespace-nowrap">
        {isMedia ? "Queued" : `Loading ${elapsed?.toFixed(1) ?? "0.0"}s`}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 flex-wrap">
      {isMedia && m.selected ? (
        <span
          title="Selected for next generation (sd-cli loads on demand and auto-unloads when done)"
          className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-accent-soft text-accent whitespace-nowrap"
        >
          Selected
        </span>
      ) : (
        <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-surface-2 text-fg-2 whitespace-nowrap">
          Unloaded
        </span>
      )}
      {isMedia && !m.selected && m.ready && (
        <span
          title="Installed on phone — loads on demand via sd-cli and auto-unloads when done"
          className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 whitespace-nowrap"
        >
          Ready
        </span>
      )}
      {isMedia && !m.ready && (
        <span className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-amber-500/15 text-amber-700 dark:text-amber-300 whitespace-nowrap">
          {m.downloading ? "Downloading" : "Missing files"}
        </span>
      )}
    </span>
  );
}

function ModelActions({
  m,
  onLoad,
  onUnload,
  onConfigure,
  onDelete,
  compact,
}: {
  m: ModelItem;
  onLoad: (id: string) => void;
  onUnload: (id?: string) => void;
  onConfigure: (m: ModelItem) => void;
  onDelete: (m: ModelItem) => void;
  compact?: boolean;
}) {
  const busy = m.status === "loaded" || m.status === "loading";
  const isMedia = m.type === "image" || m.type === "video" || m.id.startsWith("img:") || m.id.startsWith("vid:");
  const mediaActive = isMedia && (Boolean(m.selected) || busy);
  const showUnload = isMedia ? mediaActive : busy;

  return (
    <>
      {showUnload ? (
        <button
          onClick={() => onUnload(m.id)}
          title={isMedia ? (busy ? "Stop this model's running generation" : "Clear selection") : "Unload model and free RAM"}
          className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-line hover:bg-danger/10 hover:text-danger hover:border-danger/30 transition-colors cursor-pointer"
        >
          <Power className="w-3.5 h-3.5" />
          {m.status === "loading" ? "Cancel" : "Unload"}
        </button>
      ) : (
        <button
          onClick={() => onLoad(m.id)}
          disabled={isMedia && m.ready === false}
          title={isMedia ? "Select for next generation and free LLM RAM" : "Load model into RAM"}
          className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold bg-accent text-on-accent hover:bg-accent-hover disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
        >
          <Play className="w-3.5 h-3.5 fill-current" />
          Load
        </button>
      )}
      <Link
        href={"/admin/chat/?model=" + encodeURIComponent(m.id)}
        className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-line text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
      >
        <MessageSquare className="w-3.5 h-3.5" />
        Chat
      </Link>
      <button
        onClick={() => onConfigure(m)}
        aria-label={"Configure " + m.id}
        className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-line text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors cursor-pointer"
      >
        <SlidersHorizontal className="w-3.5 h-3.5" />
        <span className={compact ? "hidden xl:inline" : ""}>Configure</span>
      </button>
      <button
        onClick={() => onDelete(m)}
        aria-label={"Delete " + m.id}
        title="Delete model file"
        className="inline-flex items-center justify-center p-2 rounded-xl text-xs font-medium border border-line text-fg-3 hover:bg-danger/10 hover:text-danger hover:border-danger/30 transition-colors cursor-pointer"
      >
        <Trash2 className="w-3.5 h-3.5" />
      </button>
    </>
  );
}

const SETTING_FIELDS: {
  key: string;
  label: string;
  hint: string;
  type: "select" | "number";
  options?: { value: string; label: string }[];
  min?: number;
  max?: number;
  step?: number;
}[] = [
  {
    key: "device",
    label: "Compute Backend",
    hint: "HTP0 uses the Hexagon v79 NPU (fastest & coolest)",
    type: "select",
    options: [
      { value: "HTP0", label: "HTP0 — Hexagon NPU" },
      { value: "GPUOpenCL", label: "GPUOpenCL — Adreno GPU" },
      { value: "CPU", label: "CPU — Snapdragon Cores" },
    ],
  },
  { key: "ctx-size", label: "Context Length", hint: "256 – 262,144 tokens", type: "number", min: 256, max: 262144, step: 1024 },
  { key: "n-gpu-layers", label: "Offload Layers (-ngl)", hint: "99 offloads all layers to NPU/GPU", type: "number", min: 0, max: 999, step: 1 },
  { key: "ubatch-size", label: "Micro-Batch (-ub)", hint: "1 – 8192 (1024 optimal for HTP0)", type: "number", min: 1, max: 8192, step: 128 },
  { key: "cache-ram", label: "KV Cache RAM (MiB)", hint: "Prompt cache budget in MiB", type: "number", min: 0, max: 16384, step: 256 },
  { key: "threads", label: "CPU Threads", hint: "1 – 8 threads", type: "number", min: 1, max: 8, step: 1 },
];

type ModelsTab = "installed" | "discover" | "downloads";
type CategoryFilter = "all" | "llm" | "image" | "video";

export function ModelsView() {
  const { models, status, loadModel, unloadModel, deleteModel, rescanModels, downloads, cancelDownload, toast } = useTelemetry();
  const { downloads: allDownloads, loaded: dlLoaded, activeCount: dlActiveCount } = useDownloadsSummary(4000);

  const [tab, setTab] = useState<ModelsTab>("installed");
  const [category, setCategory] = useState<CategoryFilter>("all");
  const [npuOnly, setNpuOnly] = useState(false);
  const [query, setQuery] = useState("");
  const [rescanning, setRescanning] = useState(false);
  const [editingModel, setEditingModel] = useState<ModelItem | null>(null);
  const [drawerData, setDrawerData] = useState<ModelSettingsResponse | null>(null);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  // Sync tab with URL hash (#downloads, #discover)
  useEffect(() => {
    const syncHash = () => {
      const h = (window.location.hash || "").toLowerCase();
      if (h === "#downloads") setTab("downloads");
      else if (h === "#discover") setTab("discover");
    };
    syncHash();
    window.addEventListener("hashchange", syncHash);
    return () => window.removeEventListener("hashchange", syncHash);
  }, []);

  const switchTab = (next: ModelsTab) => {
    setTab(next);
    try {
      const nextHash = next === "installed" ? "" : `#${next}`;
      if (window.location.hash !== nextHash) {
        window.history.replaceState(null, "", nextHash || window.location.pathname + window.location.search);
      }
    } catch {
      // ignore
    }
  };

  const editingIsMedia = Boolean(
    editingModel && (editingModel.type === "image" || editingModel.type === "video" || editingModel.id.startsWith("img:") || editingModel.id.startsWith("vid:"))
  );
  const drawerFields: ModelSettingField[] =
    drawerData?.media && drawerData.fields && drawerData.fields.length ? drawerData.fields : SETTING_FIELDS;

  const counts = useMemo(() => {
    let llm = 0;
    let image = 0;
    let video = 0;
    let npu = 0;
    let imageNpu = 0;
    for (const m of models) {
      const t = m.type || "llm";
      if (t === "image") image++;
      else if (t === "video") video++;
      else llm++;
      if (getProcessorBadge(m).isNpu) {
        npu++;
        if (t === "image") imageNpu++;
      }
    }
    return { llm, image, video, npu, imageNpu };
  }, [models]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const typeRank = (m: ModelItem) => (m.type === "image" ? 1 : m.type === "video" ? 2 : 0);
    return models
      .filter((m) => {
        const t = m.type || "llm";
        if (category !== "all" && t !== category) return false;
        if (npuOnly && !getProcessorBadge(m).isNpu) return false;
        if (!q) return true;
        const info = formatModelDisplay(m);
        const proc = getProcessorBadge(m);
        return (
          m.id.toLowerCase().includes(q) ||
          (m.name || "").toLowerCase().includes(q) ||
          info.name.toLowerCase().includes(q) ||
          m.quant.toLowerCase().includes(q) ||
          m.device.toLowerCase().includes(q) ||
          proc.label.toLowerCase().includes(q)
        );
      })
      .sort((a, b) => {
        const ta = typeRank(a);
        const tb = typeRank(b);
        if (ta !== tb) return ta - tb;
        // Put Hexagon NPU models FIRST within Image and Video sections
        const na = getProcessorBadge(a).isNpu ? 0 : 1;
        const nb = getProcessorBadge(b).isNpu ? 0 : 1;
        return na - nb;
      });
  }, [models, category, npuOnly, query]);

  const totalStorage = useMemo(() => models.reduce((acc, m) => acc + m.size, 0), [models]);

  const openDrawer = async (model: ModelItem) => {
    setEditingModel(model);
    setDrawerLoading(true);
    setDrawerData(null);
    try {
      const res = await fetch(`/api/models/settings?model=${encodeURIComponent(model.id)}`);
      const data: ModelSettingsResponse = await res.json();
      if (!res.ok) {
        toast("Failed to load model settings", "error");
        setEditingModel(null);
        return;
      }
      setDrawerData(data);
      const next: Record<string, string> = {};
      const fields: ModelSettingField[] = data.media && data.fields && data.fields.length ? data.fields : SETTING_FIELDS;
      for (const f of fields) {
        const v = data.settings[f.key];
        next[f.key] = v === null || v === undefined ? "" : String(v);
      }
      setFormValues(next);
    } catch {
      toast("Failed to fetch model settings", "error");
      setEditingModel(null);
    } finally {
      setDrawerLoading(false);
    }
  };

  const handleSave = async (andReload = false) => {
    if (!editingModel) return;
    setSaving(true);
    try {
      const res = await fetch("/api/models/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: editingModel.id, settings: formValues }),
      });
      const data = await res.json();
      if (!res.ok) {
        toast(data.error || "Could not save settings", "error");
        return;
      }
      toast(editingIsMedia ? `Saved generation settings for ${editingModel.id}` : `Saved models.ini for ${editingModel.id}`, "success");
      if (andReload) {
        await unloadModel();
        await loadModel(editingModel.id);
      }
      setEditingModel(null);
    } catch (e) {
      toast(`Save failed: ${String(e)}`, "error");
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    if (!editingModel) return;
    setSaving(true);
    try {
      const res = await fetch("/api/models/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: editingModel.id, reset: true }),
      });
      if (!res.ok) {
        toast("Reset failed", "error");
        return;
      }
      toast(editingIsMedia ? `Reset ${editingModel.id} to its built-in defaults` : `Reset ${editingModel.id} to global defaults`, "info");
      await openDrawer(editingModel);
    } finally {
      setSaving(false);
    }
  };

  // Configure modal: Escape closes it; lock background scrolling while it is open.
  const configOpen = editingModel !== null;
  useEffect(() => {
    if (!configOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setEditingModel(null);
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
  }, [configOpen]);

  return (
    <div className="w-full space-y-5 sm:space-y-6 nx-fade-up" data-nx-native-downloads="1" data-nx-native-npu="1">
      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-widest text-fg-3 mb-1.5">
            Local Models
          </p>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-fg">
            Model Library
          </h1>
          <p className="text-xs text-fg-2 mt-1 tabular-nums">
            {models.length} models ({counts.llm} text · {counts.image} image · {counts.video} video) · {formatBytes(totalStorage)}
          </p>
        </div>

        {/* 3-Tab Switcher: Installed / Discover / Downloads */}
        <div className="inline-flex items-center gap-1 p-1 rounded-2xl bg-surface-2 border border-line self-start lg:self-auto flex-wrap">
          <button
            onClick={() => switchTab("installed")}
            className={
              "px-3.5 py-2 rounded-xl text-xs font-medium transition-all cursor-pointer " +
              (tab === "installed"
                ? "bg-surface-1 text-fg shadow-xs border border-line"
                : "text-fg-2 hover:text-fg")
            }
          >
            Installed ({models.length})
          </button>
          <button
            onClick={() => switchTab("discover")}
            className={
              "inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-medium transition-all cursor-pointer " +
              (tab === "discover"
                ? "bg-surface-1 text-fg shadow-xs border border-line"
                : "text-fg-2 hover:text-fg")
            }
          >
            <Search className="w-3.5 h-3.5" />
            Discover (Hugging Face)
          </button>
          <button
            onClick={() => switchTab("downloads")}
            className={
              "inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-medium transition-all cursor-pointer " +
              (tab === "downloads"
                ? "bg-surface-1 text-fg shadow-xs border border-line"
                : "text-fg-2 hover:text-fg")
            }
          >
            <Download className="w-3.5 h-3.5" />
            <span>Downloads{dlLoaded ? ` (${allDownloads.length})` : ""}</span>
            {dlActiveCount > 0 && (
              <span className="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-sky-500/20 text-sky-600 dark:text-sky-300 tabular-nums">
                {dlActiveCount} active
              </span>
            )}
          </button>
        </div>
      </div>

      {tab !== "downloads" && <ActiveDownloadsBar downloads={downloads} onCancel={cancelDownload} />}

      {tab === "discover" ? (
        <HFDiscoverView />
      ) : tab === "downloads" ? (
        <DownloadsView />
      ) : (
        <>
          {/* Filter bar: Category pills + NPU toggle + Search + Rescan */}
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="flex items-center gap-1.5 flex-wrap">
              {(
                [
                  { key: "all", label: `All (${models.length})`, icon: Box },
                  { key: "llm", label: `Text (${counts.llm})`, icon: MessageSquare },
                  { key: "image", label: `Image (${counts.image})`, icon: ImageIcon },
                  { key: "video", label: `Video (${counts.video})`, icon: Film },
                ] as { key: CategoryFilter; label: string; icon: React.ComponentType<{ className?: string }> }[]
              ).map((c) => {
                const Icon = c.icon;
                const active = category === c.key;
                return (
                  <button
                    key={c.key}
                    onClick={() => setCategory(c.key)}
                    className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium transition-colors cursor-pointer ${
                      active
                        ? "bg-accent text-on-accent shadow-xs"
                        : "bg-surface-1 border border-line text-fg-2 hover:text-fg hover:bg-surface-2"
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    {c.label}
                  </button>
                );
              })}

              <button
                onClick={() => setNpuOnly((v) => !v)}
                title="Show only Hexagon NPU (HTP v79) models"
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold transition-colors cursor-pointer ${
                  npuOnly
                    ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 border border-emerald-500/40"
                    : "bg-surface-1 border border-line text-fg-2 hover:text-emerald-600 dark:hover:text-emerald-300 hover:border-emerald-500/30"
                }`}
              >
                <Sparkles className="w-3.5 h-3.5" />
                Hexagon NPU ({counts.npu})
              </button>
            </div>

            <div className="flex items-center gap-2">
              <div className="relative flex-1 md:w-56">
                <Search className="w-3.5 h-3.5 text-fg-3 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Filter models..."
                  className="w-full pl-8 pr-3 py-1.5 rounded-xl text-xs bg-surface-1 text-fg placeholder:text-fg-3 border border-line focus:outline-none focus:border-accent"
                />
              </div>
              <button
                onClick={async () => {
                  setRescanning(true);
                  await rescanModels();
                  setRescanning(false);
                }}
                disabled={rescanning}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-medium bg-surface-1 border border-line text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors cursor-pointer shrink-0"
              >
                <FolderSync className={`w-3.5 h-3.5 ${rescanning ? "animate-spin" : ""}`} />
                Rescan
              </button>
            </div>
          </div>

          {/* Models List */}
          <div className="bg-surface-1 rounded-2xl border border-line overflow-hidden">
            {filtered.length === 0 ? (
              <div className="p-12 text-center">
                <Box className="w-8 h-8 text-fg-3 mx-auto mb-3" />
                <p className="text-sm font-medium text-fg-2">
                  {models.length === 0 ? "No models found" : "No models match your filter"}
                </p>
                <p className="text-xs text-fg-3 mt-1">
                  Try clearing the search or filter pills above, or click Rescan.
                </p>
              </div>
            ) : (
              <>
                {/* Desktop / tablet: full-width table */}
                <div className="hidden md:block overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-line text-[11px] uppercase tracking-wider text-fg-3 bg-surface-2/40">
                        <th className="px-5 py-3 font-semibold">Model</th>
                        <th className="px-3 py-3 font-semibold">Status</th>
                        <th className="px-3 py-3 font-semibold">Processor</th>
                        <th className="px-3 py-3 font-semibold">Quant</th>
                        <th className="px-3 py-3 font-semibold">Size</th>
                        <th className="px-3 py-3 font-semibold hidden lg:table-cell">Est. RAM</th>
                        <th className="px-3 py-3 font-semibold">Ctx</th>
                        <th className="px-5 py-3 font-semibold text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line tabular-nums">
                      {filtered.map((m) => {
                        const isLoaded = m.status === "loaded";
                        const isLoading = m.status === "loading";
                        const info = formatModelDisplay(m);
                        const proc = getProcessorBadge(m);
                        const Icon = m.type === "image" ? ImageIcon : m.type === "video" ? Film : Cpu;
                        return (
                          <tr key={m.id} className="hover:bg-surface-2/45 transition-colors">
                            <td className="px-5 py-3.5">
                              <div className="flex items-center gap-3 min-w-0">
                                <div
                                  className={"w-8 h-8 rounded-xl flex items-center justify-center shrink-0 border " + (
                                    isLoaded
                                      ? "bg-emerald-500/15 border-emerald-500/30 text-emerald-600 dark:text-emerald-400"
                                      : isLoading
                                      ? "bg-amber-500/15 border-amber-500/30 text-amber-600 dark:text-amber-400"
                                      : proc.isNpu && m.type === "image"
                                      ? "bg-emerald-500/10 border-emerald-500/25 text-emerald-600 dark:text-emerald-400"
                                      : "bg-surface-2 border-line text-fg-3")}
                                >
                                  {isLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Icon className="w-4 h-4" />}
                                </div>
                                <div className="min-w-0">
                                  <div className="flex items-center gap-1.5 flex-wrap">
                                    <p className="font-semibold text-sm text-fg whitespace-nowrap">{info.name}</p>
                                    {(m.param_size || info.paramSize) && (
                                      <span className="px-1.5 py-0.5 rounded-md bg-surface-2 text-fg-2 font-mono text-[10px]">
                                        {m.param_size || info.paramSize}
                                      </span>
                                    )}
                                    {(m.uncensored || info.uncensored) && (
                                      <span className="px-1.5 py-0.5 rounded-md bg-warning/15 text-warning text-[10px] font-medium">
                                        Uncensored
                                      </span>
                                    )}
                                    {m.type === "image" && (
                                      <span className="px-1.5 py-0.5 rounded-md bg-accent-soft text-accent text-[10px] font-medium">
                                        Image
                                      </span>
                                    )}
                                    {m.type === "video" && (
                                      <span className="px-1.5 py-0.5 rounded-md bg-info/15 text-info text-[10px] font-medium">
                                        Video
                                      </span>
                                    )}
                                  </div>
                                  {m.configured && (
                                    <span className="text-[11px] text-info font-medium">Custom preset</span>
                                  )}
                                  <RealModelName m={m} className="mt-1 max-w-[420px]" />
                                </div>
                              </div>
                            </td>
                            <td className="px-3 py-3.5"><ModelStatusBadge m={m} elapsed={status?.loading_elapsed} /></td>
                            <td className="px-3 py-3.5 whitespace-nowrap">
                              <span
                                title={proc.fullDevice}
                                className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-semibold ${proc.pillClass}`}
                              >
                                {proc.label}
                              </span>
                            </td>
                            <td className="px-3 py-3.5">
                              <span className="px-1.5 py-0.5 rounded-md bg-surface-2 font-mono text-[11px] text-fg-2">{m.quant}</span>
                            </td>
                            <td className="px-3 py-3.5 text-fg-2 whitespace-nowrap">{formatBytes(m.size)}</td>
                            <td className="px-3 py-3.5 text-fg-2 whitespace-nowrap hidden lg:table-cell">{formatBytes(m.ram_estimate)}</td>
                            <td className="px-3 py-3.5 text-fg-2 whitespace-nowrap">{formatCtx(m.ctx_size)}</td>
                            <td className="px-5 py-3.5">
                              <div className="flex items-center justify-end gap-2 whitespace-nowrap">
                                <ModelActions
                                  m={m}
                                  onLoad={loadModel}
                                  onUnload={unloadModel}
                                  onConfigure={openDrawer}
                                  onDelete={(item) => { if (window.confirm("Delete " + item.filename + " from phone storage?")) deleteModel(item.id); }}
                                  compact
                                />
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {/* Mobile: stacked cards */}
                <div className="md:hidden divide-y divide-line">
                  {filtered.map((m) => {
                    const isLoaded = m.status === "loaded";
                    const isLoading = m.status === "loading";
                    const info = formatModelDisplay(m);
                    const proc = getProcessorBadge(m);
                    const Icon = m.type === "image" ? ImageIcon : m.type === "video" ? Film : Cpu;
                    return (
                      <div key={m.id} className="p-4 flex flex-col gap-3">
                        <div className="flex items-start gap-3 min-w-0">
                          <div
                            className={"w-10 h-10 rounded-xl flex items-center justify-center shrink-0 border " + (
                              isLoaded
                                ? "bg-emerald-500/15 border-emerald-500/30 text-emerald-600 dark:text-emerald-400"
                                : isLoading
                                ? "bg-amber-500/15 border-amber-500/30 text-amber-600 dark:text-amber-400"
                                : "bg-surface-2 border-line text-fg-3")}
                          >
                            {isLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Icon className="w-4 h-4" />}
                          </div>
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <h3 className="font-semibold text-sm text-fg">{info.name}</h3>
                              <span
                                title={proc.fullDevice}
                                className={`inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-semibold ${proc.pillClass}`}
                              >
                                {proc.label}
                              </span>
                              {(m.param_size || info.paramSize) && (
                                <span className="px-1.5 py-0.5 rounded-md bg-surface-2 text-fg-2 font-mono text-[10px]">
                                  {m.param_size || info.paramSize}
                                </span>
                              )}
                              {(m.uncensored || info.uncensored) && (
                                <span className="px-1.5 py-0.5 rounded-md bg-warning/15 text-warning text-[10px] font-medium">
                                  Uncensored
                                </span>
                              )}
                              {m.type === "image" && (
                                <span className="px-1.5 py-0.5 rounded-md bg-accent-soft text-accent text-[10px] font-medium">
                                  Image
                                </span>
                              )}
                              {m.type === "video" && (
                                <span className="px-1.5 py-0.5 rounded-md bg-info/15 text-info text-[10px] font-medium">
                                  Video
                                </span>
                              )}
                              <ModelStatusBadge m={m} elapsed={status?.loading_elapsed} />
                            </div>
                            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1.5 text-xs text-fg-2 tabular-nums">
                              <span className="px-1.5 py-0.5 rounded-md bg-surface-2 font-mono text-[11px] text-fg-2">{m.quant}</span>
                              <span>Size {formatBytes(m.size)}</span>
                              <span>RAM {formatBytes(m.ram_estimate)}</span>
                              <span>Ctx {formatCtx(m.ctx_size)}</span>
                              {m.configured && <span className="text-[11px] text-info font-medium">Custom preset</span>}
                            </div>
                            <RealModelName m={m} className="mt-1.5" />
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 [&>*:not(:last-child)]:flex-1">
                          <ModelActions
                            m={m}
                            onLoad={loadModel}
                            onUnload={unloadModel}
                            onConfigure={openDrawer}
                            onDelete={(item) => { if (window.confirm("Delete " + item.filename + " from phone storage?")) deleteModel(item.id); }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </>
      )}

      {/* Model Settings Modal (portaled to <body>: the page wrapper's animation transform would
          otherwise become the containing block for position:fixed and stretch the dialog) */}
      {editingModel && typeof document !== "undefined" && createPortal(
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/70 backdrop-blur-xs"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget && !saving) setEditingModel(null);
          }}
          data-nx-config-overlay="1"
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="nx-config-title"
            data-nx-config-modal="1"
            className="relative w-full max-w-lg max-h-[85dvh] sm:max-h-[88dvh] flex flex-col overflow-hidden rounded-2xl border border-line bg-surface-1 shadow-2xl nx-pop"
          >
            <div className="shrink-0 px-4 sm:px-5 py-3.5 border-b border-line flex items-start justify-between gap-3 bg-surface-1">
              <div className="min-w-0 flex-1">
                <p className="text-[11px] font-bold uppercase tracking-wider text-fg-3">
                  {editingIsMedia ? "Generation Settings" : "Model Preset"}
                </p>
                <h2 id="nx-config-title" className="text-sm font-semibold text-fg break-words mt-0.5">
                  {formatModelDisplay(editingModel).name}
                </h2>
                <RealModelName m={editingModel} className="mt-1.5" />
              </div>
              <button
                onClick={() => setEditingModel(null)}
                aria-label="Close"
                title="Close (Esc)"
                className="shrink-0 p-1.5 rounded-lg text-fg-2 hover:text-fg hover:bg-surface-2 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain p-4 sm:p-5 space-y-4" data-nx-config-body="1">
              {drawerLoading ? (
                <div className="py-12 flex items-center justify-center">
                  <Loader2 className="w-5 h-5 animate-spin text-accent" />
                </div>
              ) : (
                <>
                  {editingIsMedia && (
                    <p className="text-[11px] text-fg-2 px-3 py-2 rounded-xl bg-surface-2 border border-line">
                      Defaults used for the next {drawerData?.kind === "video" ? "video" : "image"} generation with this model.
                      Values sent explicitly by a request take priority.
                    </p>
                  )}
                  {drawerFields.map((field) => {
                    const source = drawerData?.sources?.[field.key];
                    return (
                      <div key={field.key} className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <label className="text-xs font-semibold text-fg">{field.label}</label>
                          {source && (
                            <span
                              className={`text-[10px] px-1.5 py-0.5 rounded font-medium ${
                                source === "model" ? "bg-info/15 text-info" : "bg-surface-2 text-fg-3"
                              }`}
                            >
                              {source === "model" ? "override" : "default"}
                            </span>
                          )}
                        </div>
                        {field.type === "select" ? (
                          <select
                            value={formValues[field.key] ?? ""}
                            onChange={(e) => setFormValues((prev) => ({ ...prev, [field.key]: e.target.value }))}
                            className="w-full px-3 py-2 rounded-xl text-xs bg-surface-2 text-fg border border-line focus:outline-none focus:border-accent"
                          >
                            {field.options?.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <input
                            type="number"
                            min={field.min}
                            max={field.max}
                            step={field.step}
                            value={formValues[field.key] ?? ""}
                            onChange={(e) => setFormValues((prev) => ({ ...prev, [field.key]: e.target.value }))}
                            className="w-full px-3 py-2 rounded-xl text-xs tabular-nums bg-surface-2 text-fg border border-line focus:outline-none focus:border-accent"
                          />
                        )}
                        <p className="text-[11px] text-fg-3">{field.hint}</p>
                      </div>
                    );
                  })}
                </>
              )}
            </div>

            <div className="shrink-0 px-4 sm:px-5 py-3 border-t border-line flex flex-wrap items-center justify-between gap-2 bg-surface-2/40" data-nx-config-footer="1">
              <button
                onClick={handleReset}
                disabled={saving || drawerLoading}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium text-fg-2 hover:text-fg cursor-pointer disabled:opacity-50"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Reset
              </button>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setEditingModel(null)}
                  disabled={saving}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-line text-fg-2 hover:text-fg hover:bg-surface-2 cursor-pointer disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  onClick={() => handleSave(false)}
                  disabled={saving || drawerLoading}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold border border-line text-fg hover:bg-surface-2 cursor-pointer disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" />
                  Save
                </button>
                {editingModel.status === "loaded" && (
                  <button
                    onClick={() => handleSave(true)}
                    disabled={saving || drawerLoading}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold bg-accent text-on-accent hover:bg-accent-hover cursor-pointer disabled:opacity-50"
                  >
                    Save &amp; Reload
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
