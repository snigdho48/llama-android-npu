"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Activity,
  ArrowDown,
  ArrowUp,
  Bot,
  Box,
  Brain,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  Edit3,
  ExternalLink,
  Eye,
  FileSpreadsheet,
  FileText,
  Film,
  FolderOpen,
  Globe,
  Image as ImageIcon,
  Loader2,
  Menu,
  MessageSquare,
  Moon,
  Paperclip,
  Pin,
  Plus,
  RefreshCw,
  Search,
  Settings,
  SlidersHorizontal,
  Sparkles,
  Square,
  SquarePen,
  Sun,
  Terminal,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import { useTelemetry } from "./TelemetryProvider";
import type {
  AgentStep,
  ChatAttachment,
  ChatMessage,
  ChatParams,
  ChatSession,
  GeneratedFileInfo,
  GeneratedVideoInfo,
  ModelItem,
  SavedVideoFile,
  WebSource,
} from "@/lib/types";
import { copyToClipboard, formatBytes, formatModelDisplay, getProcessorBadge, relativeTime } from "@/lib/format";
import { ATTACH_ACCEPT, buildUserContent, fileToAttachment } from "@/lib/attachments";

const STORAGE_SESSIONS_KEY = "nx-ai-chat-sessions-v2";
const STORAGE_PARAMS_KEY = "nx-ai-chat-params-v2";

const FILE_FORMATS = [
  { id: "docx", label: "Word (.docx)", short: "DOCX", desc: "Formatted Word document" },
  { id: "pdf", label: "PDF (.pdf)", short: "PDF", desc: "Multi-page printable PDF" },
  { id: "plan", label: "Project Plan (.md)", short: "PLAN", desc: "Structured roadmap & milestones" },
  { id: "md", label: "Markdown (.md)", short: "MD", desc: "Clean Markdown document" },
  { id: "html", label: "Web Page (.html)", short: "HTML", desc: "Standalone styled HTML5" },
  { id: "txt", label: "Plain Text (.txt)", short: "TXT", desc: "Raw UTF-8 text file" },
  { id: "csv", label: "CSV Table (.csv)", short: "CSV", desc: "Comma-separated spreadsheet" },
  { id: "json", label: "JSON Data (.json)", short: "JSON", desc: "Formatted JSON file" },
  { id: "xlsx", label: "Excel (.xlsx)", short: "XLSX", desc: "Styled Excel workbook" },
] as const;

const DEFAULT_PARAMS: ChatParams = {
  systemPrompt:
    "You are NX·AI, a helpful, concise, and accurate local AI assistant running on Rafi's RedMagic 10 Pro (Snapdragon 8 Elite Hexagon NPU).",
  temperature: 0.7,
  topP: 0.9,
  maxTokens: 2048,
  thinking: "auto",
  stream: true,
};

function uid() {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
}

function triggerFileDownload(url: string, filename: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

function splitThinking(raw: string): { reasoning: string; content: string } {
  const openTag = "<think>";
  const closeTag = "</think>";
  const start = raw.indexOf(openTag);
  if (start === -1) return { reasoning: "", content: raw };
  const end = raw.indexOf(closeTag, start + openTag.length);
  if (end === -1) {
    return {
      reasoning: raw.slice(start + openTag.length).trim(),
      content: raw.slice(0, start).trim(),
    };
  }
  const reasoning = raw.slice(start + openTag.length, end).trim();
  const content = (raw.slice(0, start) + raw.slice(end + closeTag.length)).trim();
  return { reasoning, content };
}

function detectRequestedFileFormat(prompt: string): string | null {
  const p = prompt.toLowerCase();
  if (!/(generate|create|make|export|save|write|build|download|give me)\b/.test(p)) return null;
  if (/\b(docx|word doc|word document|word file|.docx)\b/.test(p)) return "docx";
  if (/\b(pdf|.pdf)\b/.test(p)) return "pdf";
  if (/\b(xlsx|excel|spreadsheet|.xlsx)\b/.test(p)) return "xlsx";
  if (/\b(csv|.csv)\b/.test(p)) return "csv";
  if (/\b(html|webpage|web page|.html)\b/.test(p)) return "html";
  if (/\b(json|.json)\b/.test(p)) return "json";
  if (/\b(markdown|.md)\b/.test(p)) return "md";
  if (/\b(txt|text file|.txt)\b/.test(p)) return "txt";
  if (/\b(project plan|action plan|roadmap file|plan file)\b/.test(p)) return "plan";
  return null;
}

function CodeBlock({ className, children }: { className?: string; children?: React.ReactNode }) {
  const [copied, setCopied] = useState(false);
  const lang = (className || "").replace("language-", "") || "code";
  const text = String(children || "").replace(/\n$/, "");
  const isBlock = Boolean(className) || text.includes("\n");

  if (!isBlock) {
    return (
      <code className="px-1.5 py-0.5 rounded-md bg-surface-2 text-fg font-mono text-[0.86em] border border-line">
        {children}
      </code>
    );
  }

  return (
    <div className="my-3 rounded-xl overflow-hidden border border-line bg-code">
      <div className="flex items-center justify-between px-3 py-1.5 bg-surface-2/80 border-b border-line text-[11px] font-mono text-fg-3">
        <span>{lang}</span>
        <button
          type="button"
          onClick={async () => {
            if (await copyToClipboard(text)) {
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }
          }}
          className="flex items-center gap-1 text-fg-2 hover:text-fg transition-colors"
        >
          {copied ? <Check className="w-3.5 h-3.5 text-success" /> : <Copy className="w-3.5 h-3.5" />}
          <span>{copied ? "Copied" : "Copy"}</span>
        </button>
      </div>
      <pre className="p-3.5 overflow-x-auto text-xs leading-relaxed font-mono text-fg">
        <code>{text}</code>
      </pre>
    </div>
  );
}


function MediaProgressCard({
  kind,
  status,
  step,
  steps,
  startedAt,
  aspect,
}: {
  kind: "image" | "video";
  status: string;
  step?: number;
  steps?: number;
  startedAt?: number | null;
  aspect: number;
}) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, []);
  const elapsed = startedAt ? Math.max(0, Math.round(now - startedAt)) : null;
  const pct = steps && step !== undefined && step !== null ? Math.min(99, Math.round((step / steps) * 100)) : null;
  const queued = status === "queued";
  const label = queued
    ? `Waiting to start ${kind} generation…`
    : pct !== null
    ? `Creating ${kind}`
    : `Creating ${kind} · preparing model`;
  const mm = elapsed !== null ? `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}` : null;
  return (
    <div className="w-full max-w-md rounded-2xl border border-line bg-surface-1 overflow-hidden shadow-sm" role="status" aria-live="polite">
      <div
        className="relative w-full bg-surface-2 overflow-hidden"
        style={{ aspectRatio: String(aspect), maxHeight: 320 }}
      >
        <div className="absolute inset-0 nx-gen-shimmer" />
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-fg-2">
          <Loader2 className="w-6 h-6 animate-spin text-accent" />
          <span className="text-sm font-medium text-fg">{label}</span>
          {pct !== null && <span className="text-2xl font-semibold tabular-nums text-fg">{pct}%</span>}
        </div>
      </div>
      <div className="px-3 py-2.5 space-y-1.5">
        <div className="h-1.5 rounded-full bg-surface-3 overflow-hidden">
          {pct !== null ? (
            <div className="h-full rounded-full bg-accent transition-all duration-500" style={{ width: `${Math.max(3, pct)}%` }} />
          ) : (
            <div className="h-full w-1/3 rounded-full bg-accent/70 nx-gen-indeterminate" />
          )}
        </div>
        <div className="flex items-center justify-between text-[11px] font-mono text-fg-3">
          <span>{steps ? `Step ${step ?? 0} / ${steps}` : queued ? "Queued" : "Working on the phone"}</span>
          <span>{mm ? `${mm} elapsed` : ""}</span>
        </div>
      </div>
    </div>
  );
}

export function ChatView() {
  const { status, models, connected, theme, toggleTheme, toast } = useTelemetry();

  // Sessions & server sync
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState("");
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");

  // Drawer & popovers
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<"chats" | "files" | "videos">("chats");
  const [modelPickerOpen, setModelPickerOpen] = useState(false);
  const [pickerTab, setPickerTab] = useState<"all" | "llm" | "image" | "video">("all");
  const [pickerNpuOnly, setPickerNpuOnly] = useState(false);
  const [paramsOpen, setParamsOpen] = useState(false);
  const [fileMenuOpen, setFileMenuOpen] = useState(false);
  const [exportMsgId, setExportMsgId] = useState<string | null>(null);

  // Composer & toggles
  const [input, setInput] = useState("");
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [params, setParams] = useState<ChatParams>(DEFAULT_PARAMS);
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [webSearchOn, setWebSearchOn] = useState(false);
  const [agentModeOn, setAgentModeOn] = useState(false);
  const [targetFileFormat, setTargetFileFormat] = useState<string | null>(null);

  // Streaming & status
  const [sending, setSending] = useState(false);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedThinking, setExpandedThinking] = useState<Record<string, boolean>>({});
  const [expandedAgent, setExpandedAgent] = useState<Record<string, boolean>>({});
  const [expandedSources, setExpandedSources] = useState<Record<string, boolean>>({});
  const [showScrollBtn, setShowScrollBtn] = useState(false);

  // Generated files library
  const [savedFiles, setSavedFiles] = useState<GeneratedFileInfo[]>([]);
  const [savedVideos, setSavedVideos] = useState<SavedVideoFile[]>([]);
  const [renamingVideo, setRenamingVideo] = useState<string | null>(null);
  const [renameVideoVal, setRenameVideoVal] = useState("");
  const [videoOpts, setVideoOpts] = useState<{ preset: string; frames: number; steps: number; backend: "cpu" | "auto" | "vulkan" }>({
    preset: "480x320",
    frames: 17,
    steps: 8,
    backend: "cpu",
  });
  const [dshAvailable, setDshAvailable] = useState<boolean>(true);

  const abortRef = useRef<AbortController | null>(null);
  // Identifies the in-flight request so Stop can tell the phone to abort the backend work too.
  const activeReqRef = useRef<{ requestId: string; jobId?: string; assistantId?: string; chatId?: string } | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Outside-click refs for every dropdown/popover
  const modelPickerRef = useRef<HTMLDivElement | null>(null);
  const paramsRef = useRef<HTMLDivElement | null>(null);
  const fileMenuRef = useRef<HTMLDivElement | null>(null);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);

  // Outside click handler
  useEffect(() => {
    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (modelPickerOpen && modelPickerRef.current && !modelPickerRef.current.contains(target)) {
        setModelPickerOpen(false);
      }
      if (paramsOpen && paramsRef.current && !paramsRef.current.contains(target)) {
        setParamsOpen(false);
      }
      if (fileMenuOpen && fileMenuRef.current && !fileMenuRef.current.contains(target)) {
        setFileMenuOpen(false);
      }
      if (exportMsgId && exportMenuRef.current && !exportMenuRef.current.contains(target)) {
        setExportMsgId(null);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setModelPickerOpen(false);
        setParamsOpen(false);
        setFileMenuOpen(false);
        setExportMsgId(null);
        setDrawerOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [modelPickerOpen, paramsOpen, fileMenuOpen, exportMsgId]);

  // Load params & sessions from localStorage + sync with server
  useEffect(() => {
    try {
      const savedP = localStorage.getItem(STORAGE_PARAMS_KEY);
      if (savedP) setParams({ ...DEFAULT_PARAMS, ...JSON.parse(savedP) });
    } catch {
      // ignore
    }

    let localSessions: ChatSession[] = [];
    try {
      const raw = localStorage.getItem(STORAGE_SESSIONS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) localSessions = parsed;
      }
    } catch {
      // ignore
    }

    if (localSessions.length === 0) {
      const initial: ChatSession = {
        id: "chat-" + uid(),
        title: "New Chat",
        model: null,
        messages: [],
        updatedAt: Date.now(),
      };
      localSessions = [initial];
    }
    setSessions(localSessions);
    setActiveId(localSessions[0].id);

    // Fetch server chats & files & dsh status
    fetch("/api/chats")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!data?.chats || !Array.isArray(data.chats) || data.chats.length === 0) return;
        setSessions((prev) => {
          const map = new Map(prev.map((s) => [s.id, s]));
          for (const meta of data.chats) {
            if (!map.has(meta.id)) {
              map.set(meta.id, {
                id: meta.id,
                title: meta.title || "New Chat",
                model: meta.model || null,
                pinned: Boolean(meta.pinned),
                messages: [],
                updatedAt: meta.updatedAt || Date.now(),
              });
            }
          }
          return Array.from(map.values()).sort(
            (a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) || b.updatedAt - a.updatedAt
          );
        });
      })
      .catch(() => {});

    fetch("/api/files")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data?.files) setSavedFiles(data.files);
      })
      .catch(() => {});

    fetch("/api/agent/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data && typeof data.installed === "boolean") setDshAvailable(data.installed);
      })
      .catch(() => {});
  }, []);

  // Restore live state from the server (jobs keep running on the phone when the browser closes)
  const syncFromServer = useCallback(async () => {
    try {
      const lr = await fetch("/api/chats");
      if (!lr.ok) return;
      const list = await lr.json();
      const metas: { id: string }[] = Array.isArray(list?.chats) ? list.chats : [];
      const full = await Promise.all(
        metas.slice(0, 40).map(async (meta) => {
          try {
            const r = await fetch(`/api/chats/${encodeURIComponent(meta.id)}`);
            return r.ok ? await r.json() : null;
          } catch {
            return null;
          }
        })
      );
      const jr = await fetch("/api/jobs").catch(() => null);
      const jobs: any[] = jr && jr.ok ? ((await jr.json())?.jobs ?? []) : [];
      const vr = await fetch("/api/video/jobs").catch(() => null);
      const vjobs: any[] = vr && vr.ok ? ((await vr.json())?.jobs ?? []) : [];
      const srv = new Map<string, ChatSession>();
      for (const c of full) if (c?.id && Array.isArray(c.messages)) srv.set(c.id, c as ChatSession);

      const applyJobs = (sess: ChatSession): ChatSession => {
        let changed = false;
        const messages = sess.messages.map((m) => {
          if (m.role !== "assistant") return m;
          const ij = jobs.find((j) => j.kind === "image" && j.assistant_id === m.id);
          if (ij) {
            if (ij.status === "done" && ij.result && !m.generatedImage) {
              changed = true;
              const d = ij.result;
              return {
                ...m,
                imageJob: null,
                content: m.content || `Generated with **${d.model_name || ""}** in ${d.generation_time_s}s on ${d.backend}.`,
                generatedImage: {
                  url: d.image_url, filename: d.filename, width: d.width, height: d.height, steps: d.steps,
                  seed: d.seed, generationTimeS: d.generation_time_s, backend: d.backend, modelName: d.model_name,
                },
              };
            }
            if ((ij.status === "running" || ij.status === "queued") && !m.generatedImage) {
              changed = true;
              return { ...m, imageJob: { id: ij.id, status: ij.status, progress: ij.progress || null, startedAt: ij.started_at || null } };
            }
            if (["failed", "cancelled", "interrupted"].includes(ij.status) && m.imageJob) {
              changed = true;
              return { ...m, imageJob: null, content: m.content || `**Error:** ${ij.error || "Image generation " + ij.status}` };
            }
          }
          const tj = jobs.find((j) => j.kind === "text" && j.assistant_id === m.id);
          if (tj && typeof tj.content === "string" && tj.content.length > (m.content || "").length) {
            changed = true;
            return { ...m, content: tj.content, reasoning: tj.reasoning || m.reasoning };
          }
          const vj = m.videoJob?.id ? vjobs.find((j) => j.id === m.videoJob!.id) : vjobs.find((j) => j.assistant_id && j.assistant_id === m.id);
          if (vj && !m.generatedVideo) {
            if (vj.status === "done") {
              changed = true;
              return {
                ...m,
                videoJob: undefined,
                content: m.content || `Generated video with **${vj.model_name || vj.model}** in ${vj.generation_time_s || 0}s on ${vj.backend || ""}.`,
                generatedVideo: {
                  url: vj.video_url || vj.avi_url || "",
                  downloadUrl: vj.mp4_download_url || vj.download_url || "",
                  aviDownloadUrl: vj.download_url,
                  poster: vj.poster_url,
                  filename: vj.mp4_filename || vj.filename || "video.mp4",
                  width: vj.width, height: vj.height, frames: vj.frames, fps: vj.fps || 16, steps: vj.steps,
                  seed: vj.seed || 0, generationTimeS: vj.generation_time_s || 0, backend: vj.backend || "",
                  modelName: vj.model_name || vj.model,
                },
              };
            }
            if (["queued", "running", "converting"].includes(vj.status)) {
              changed = true;
              return { ...m, videoJob: { id: vj.id, status: vj.status, progress: vj.progress } };
            }
            if (["cancelled", "canceled"].includes(vj.status) && m.videoJob) {
              changed = true;
              return { ...m, videoJob: undefined };
            }
          }
          return m;
        });
        return changed ? { ...sess, messages } : sess;
      };

      setSessions((prev) => {
        const map = new Map(prev.map((x) => [x.id, x]));
        for (const [id, c] of srv) {
          const local = map.get(id);
          if (!local || local.messages.length === 0) {
            map.set(id, local ? { ...local, ...c } : c);
            continue;
          }
          const localById = new Map(local.messages.map((m) => [m.id, m]));
          const merged = c.messages.map((sm) => {
            const lm = localById.get(sm.id);
            if (!lm) return sm;
            const out: ChatMessage = { ...lm, ...sm };
            if (!sm.generatedImage && lm.generatedImage) out.generatedImage = lm.generatedImage;
            if (!sm.generatedVideo && lm.generatedVideo) out.generatedVideo = lm.generatedVideo;
            if ((lm.content || "").length > (out.content || "").length) {
              out.content = lm.content;
              if (lm.reasoning && !out.reasoning) out.reasoning = lm.reasoning;
            }
            if (!sm.imageJob && lm.imageJob && !out.generatedImage) out.imageJob = lm.imageJob;
            return out;
          });
          const ids = new Set(c.messages.map((m) => m.id));
          const extra = local.messages.filter((m) => !ids.has(m.id));
          // local messages not on the server yet are kept only if they come after the server ones
          const tail = extra.length && local.messages.length > c.messages.length ? extra : [];
          map.set(id, { ...local, title: c.title || local.title, model: c.model ?? local.model, messages: [...merged, ...tail] });
        }
        return Array.from(map.values()).map(applyJobs);
      });
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(() => syncFromServer(), 300);
    const iv = setInterval(() => {
      if (document.visibilityState === "visible") syncFromServer();
    }, 3000);
    const onVis = () => {
      if (document.visibilityState === "visible") syncFromServer();
    };
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("focus", onVis);
    return () => {
      clearTimeout(t);
      clearInterval(iv);
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("focus", onVis);
    };
  }, [syncFromServer]);

  // Persist sessions to localStorage
  useEffect(() => {
    if (sessions.length === 0) return;
    try {
      const compact = sessions.slice(0, 40).map((s) => ({
        ...s,
        messages: s.messages.map((m) => ({
          ...m,
          attachments: m.attachments?.map((a) => ({
            ...a,
            dataUrl: a.kind === "image" ? undefined : a.dataUrl,
          })),
        })),
      }));
      localStorage.setItem(STORAGE_SESSIONS_KEY, JSON.stringify(compact));
    } catch {
      // ignore quota
    }
  }, [sessions]);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_PARAMS_KEY, JSON.stringify(params));
    } catch {
      // ignore
    }
  }, [params]);

  const syncSessionToServer = useCallback((sess: ChatSession) => {
    const compact: ChatSession = {
      ...sess,
      messages: sess.messages.map((m) => ({
        ...m,
        attachments: m.attachments?.map((a) => ({
          ...a,
          dataUrl: a.kind === "image" ? undefined : a.dataUrl,
        })),
      })),
    };
    fetch(`/api/chats/${encodeURIComponent(sess.id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(compact),
    }).catch(() => {});
  }, []);

  const refreshFiles = useCallback(async () => {
    try {
      const r = await fetch("/api/files");
      if (r.ok) {
        const data = await r.json();
        if (data?.files) setSavedFiles(data.files);
      }
    } catch {
      // ignore
    }
  }, []);

  // Split models into grouped sections: Text -> Text, Text + Image -> Image, Video
  const textModels = useMemo(
    () => models.filter((m) => !m.type || m.type === "llm"),
    [models]
  );
  const imageModels = useMemo(
    () => models.filter((m) => m.type === "image"),
    [models]
  );
  const videoModels = useMemo(
    () => models.filter((m) => m.type === "video"),
    [models]
  );

  // Pick initial model
  useEffect(() => {
    if (selectedModel) return;
    if (status?.loaded_model) {
      setSelectedModel(status.loaded_model);
    } else if (status?.active_model) {
      setSelectedModel(status.active_model);
    } else if (textModels.length > 0) {
      setSelectedModel(textModels[0].id);
    }
  }, [selectedModel, status?.loaded_model, status?.active_model, textModels]);

  const activeModelObj: ModelItem | undefined = useMemo(
    () => models.find((m) => m.id === selectedModel),
    [models, selectedModel]
  );
  const activeModelDisplay = useMemo(
    () => formatModelDisplay(activeModelObj || selectedModel),
    [activeModelObj, selectedModel]
  );
  const activeModelProc = useMemo(
    () => getProcessorBadge(activeModelObj || { id: selectedModel }),
    [activeModelObj, selectedModel]
  );
  const isImageModel = activeModelObj?.type === "image" || selectedModel.startsWith("img:");
  const isVideoModel = activeModelObj?.type === "video" || selectedModel.startsWith("vid:");

  // Video defaults saved from Models > Configure fill the video options bar; changing the bar still overrides them.
  useEffect(() => {
    if (!isVideoModel || !selectedModel.startsWith("vid:")) return;
    let cancelled = false;
    fetch(`/api/models/settings?model=${encodeURIComponent(selectedModel)}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (cancelled || !data || !data.media) return;
        const ov = data.overrides || {};
        setVideoOpts((prev) => {
          const next = { ...prev };
          if (ov.width && ov.height) next.preset = `${Number(ov.width)}x${Number(ov.height)}`;
          if (ov.frames) next.frames = Number(ov.frames);
          if (ov.steps) next.steps = Number(ov.steps);
          if (ov.backend === "cpu" || ov.backend === "auto" || ov.backend === "vulkan") next.backend = ov.backend;
          return next;
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedModel, isVideoModel]);

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeId) || sessions[0],
    [sessions, activeId]
  );

  // Always land on the latest message (and its reply actions) when a chat is opened or restored.
  const activeMsgCount = activeSession?.messages.length ?? 0;
  useEffect(() => {
    if (!activeId) return;
    const t1 = setTimeout(() => scrollToBottom(false), 60);
    const t2 = setTimeout(() => scrollToBottom(false), 400);
    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId, activeMsgCount > 0]);

  const updateActiveSession = useCallback(
    (updater: (s: ChatSession) => ChatSession, persist = false) => {
      setSessions((prev) =>
        prev.map((s) => {
          if (s.id !== (activeId || prev[0]?.id)) return s;
          const next = updater(s);
          if (persist) syncSessionToServer(next);
          return next;
        })
      );
    },
    [activeId, syncSessionToServer]
  );

  const selectSession = useCallback(async (id: string) => {
    setActiveId(id);
    setDrawerOpen(false);
    const local = sessions.find((s) => s.id === id);
    if (local && local.messages.length === 0) {
      try {
        const r = await fetch(`/api/chats/${encodeURIComponent(id)}`);
        if (r.ok) {
          const full = await r.json();
          if (full?.id && Array.isArray(full.messages)) {
            setSessions((prev) => prev.map((s) => (s.id === id ? { ...s, ...full } : s)));
          }
        }
      } catch {
        // ignore
      }
    }
  }, [sessions]);

  const createNewChat = useCallback(() => {
    const fresh: ChatSession = {
      id: "chat-" + uid(),
      title: "New Chat",
      model: selectedModel || null,
      messages: [],
      updatedAt: Date.now(),
    };
    setSessions((prev) => [fresh, ...prev]);
    setActiveId(fresh.id);
    setDrawerOpen(false);
    syncSessionToServer(fresh);
    setTimeout(() => textareaRef.current?.focus(), 60);
  }, [selectedModel, syncSessionToServer]);

  const deleteSessionById = useCallback(
    (id: string) => {
      fetch("/api/chats/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      }).catch(() => {});

      setSessions((prev) => {
        const rest = prev.filter((s) => s.id !== id);
        if (rest.length === 0) {
          const fresh: ChatSession = {
            id: "chat-" + uid(),
            title: "New Chat",
            model: selectedModel || null,
            messages: [],
            updatedAt: Date.now(),
          };
          setActiveId(fresh.id);
          return [fresh];
        }
        if (activeId === id) setActiveId(rest[0].id);
        return rest;
      });
      toast("Chat deleted", "info");
    },
    [activeId, selectedModel, toast]
  );

  const togglePinSession = useCallback(
    (id: string) => {
      setSessions((prev) => {
        const next = prev
          .map((s) => {
            if (s.id !== id) return s;
            const updated = { ...s, pinned: !s.pinned };
            syncSessionToServer(updated);
            return updated;
          })
          .sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) || b.updatedAt - a.updatedAt);
        return next;
      });
    },
    [syncSessionToServer]
  );

  const commitRename = useCallback(
    (id: string) => {
      const val = renameValue.trim();
      setRenamingId(null);
      if (!val) return;
      setSessions((prev) =>
        prev.map((s) => {
          if (s.id !== id) return s;
          const updated = { ...s, title: val, updatedAt: Date.now() };
          syncSessionToServer(updated);
          return updated;
        })
      );
    },
    [renameValue, syncSessionToServer]
  );

  // Auto-scroll helpers
  const scrollToBottom = useCallback((smooth = true) => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  }, []);

  const handleScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight;
    setShowScrollBtn(dist > 140);
  }, []);

  // Auto-grow textarea
  useEffect(() => {
    const ta = textareaRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = Math.min(ta.scrollHeight, 168) + "px";
  }, [input]);

  // Attachments handling
  const handleFilesSelected = useCallback(
    async (fileList: FileList | File[]) => {
      const files = Array.from(fileList);
      if (files.length === 0) return;
      const converted: ChatAttachment[] = [];
      for (const f of files.slice(0, 6)) {
        try {
          converted.push(await fileToAttachment(f));
        } catch {
          toast(`Could not attach ${f.name}`, "error");
        }
      }
      setAttachments((prev) => [...prev, ...converted]);
    },
    [toast]
  );

  const handlePaste = useCallback(
    (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      const files: File[] = [];
      for (let i = 0; i < items.length; i++) {
        if (items[i].kind === "file") {
          const f = items[i].getAsFile();
          if (f) files.push(f);
        }
      }
      if (files.length > 0) {
        e.preventDefault();
        handleFilesSelected(files);
      }
    },
    [handleFilesSelected]
  );

  // Generate downloadable file from any content
  const generateAndAttachFile = useCallback(
    async (format: string, title: string, content: string, messageId?: string) => {
      try {
        const res = await fetch("/api/files/generate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ format, title, content }),
        });
        const data = await res.json();
        if (!res.ok || !data?.ok) {
          toast(data?.error || `Failed to generate ${format.toUpperCase()}`, "error");
          return null;
        }
        const fileInfo: GeneratedFileInfo = {
          filename: data.filename,
          title: data.title,
          format: data.format,
          size: data.size,
          path: data.path,
          mime: data.mime,
          url: data.url,
          download_url: data.download_url,
          created_at: data.created_at,
        };
        if (messageId) {
          updateActiveSession(
            (s) => ({
              ...s,
              messages: s.messages.map((m) =>
                m.id === messageId
                  ? { ...m, generatedFiles: [...(m.generatedFiles || []), fileInfo] }
                  : m
              ),
              updatedAt: Date.now(),
            }),
            true
          );
        }
        refreshFiles();
        toast(`Saved ${data.filename} (${formatBytes(data.size)})`, "success");
        return fileInfo;
      } catch (err) {
        toast(`File generation error: ${String(err)}`, "error");
        return null;
      }
    },
    [refreshFiles, toast, updateActiveSession]
  );

  const deleteSavedFile = useCallback(
    async (filename: string) => {
      try {
        const r = await fetch("/api/files/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ filename }),
        });
        if (r.ok) {
          setSavedFiles((prev) => prev.filter((f) => f.filename !== filename));
          toast(`Deleted ${filename}`, "info");
        }
      } catch {
        toast("Could not delete file", "error");
      }
    },
    [toast]
  );

  const refreshVideos = useCallback(async () => {
    try {
      const r = await fetch("/api/video/files");
      if (r.ok) {
        const d = await r.json();
        setSavedVideos(Array.isArray(d?.videos) ? d.videos : Array.isArray(d?.files) ? d.files : []);
      }
    } catch {
      // ignore
    }
  }, []);

  const deleteSavedVideo = useCallback(
    async (filename: string) => {
      try {
        const r = await fetch("/api/video/files/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ filename }),
        });
        if (r.ok) {
          setSavedVideos((prev) => prev.filter((v) => v.filename !== filename));
          toast(`Deleted ${filename}`, "info");
        }
      } catch {
        toast("Could not delete video", "error");
      }
    },
    [toast]
  );

  const commitRenameVideo = useCallback(
    async (oldName: string) => {
      const next = renameVideoVal.trim();
      setRenamingVideo(null);
      if (!next || next === oldName) return;
      try {
        const r = await fetch("/api/video/files/rename", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ filename: oldName, new_name: next }),
        });
        if (r.ok) {
          toast("Video renamed", "success");
          refreshVideos();
        } else {
          const d = await r.json().catch(() => ({}));
          toast(d?.error || "Rename failed", "error");
        }
      } catch {
        toast("Rename failed", "error");
      }
    },
    [renameVideoVal, refreshVideos, toast]
  );

  const stopGeneration = useCallback(() => {
    const info = activeReqRef.current;
    if (info) {
      // Explicit Stop: ask the router to abort llama-server / sd-cli work (a plain fetch abort
      // or closing the tab intentionally leaves background jobs running).
      fetch("/api/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-NX-UI": "1" },
        body: JSON.stringify({
          request_id: info.requestId,
          job_id: info.jobId,
          assistant_id: info.assistantId,
          chat_id: info.chatId,
        }),
        keepalive: true,
      }).catch(() => {});
      const aid = info.assistantId;
      if (aid) {
        updateActiveSession((sess) => ({
          ...sess,
          messages: sess.messages.map((m) =>
            m.id === aid && (m.imageJob || m.videoJob) ? { ...m, imageJob: null, videoJob: undefined } : m
          ),
        }));
      }
      activeReqRef.current = null;
    }
    abortRef.current?.abort();
    abortRef.current = null;
    setSending(false);
    setStatusBanner(null);
  }, [updateActiveSession]);

  // Main send handler (Text LLM, Image Gen, Web Search, Agent Harness, File Generation)
  const sendMessage = useCallback(
    async (overridePrompt?: string, reuseMessages?: ChatMessage[]) => {
      const promptText = (overridePrompt ?? input).trim();
      const pendingAtts = overridePrompt !== undefined ? [] : attachments;
      if (!promptText && pendingAtts.length === 0) return;
      if (sending) return;

      const modelId = selectedModel || status?.loaded_model || textModels[0]?.id || "";
      if (!modelId) {
        toast("Select a model first", "error");
        return;
      }

      const userMsg: ChatMessage = {
        id: "u-" + uid(),
        role: "user",
        content: promptText,
        ts: Date.now(),
        attachments: pendingAtts.length > 0 ? pendingAtts : undefined,
      };
      const assistantId = "a-" + uid();
      const assistantMsg: ChatMessage = {
        id: assistantId,
        role: "assistant",
        content: "",
        model: modelId,
        ts: Date.now(),
      };

      const baseMessages = reuseMessages ?? activeSession?.messages ?? [];
      const nextTitle =
        activeSession && activeSession.messages.length === 0 && promptText
          ? promptText.slice(0, 44) + (promptText.length > 44 ? "…" : "")
          : activeSession?.title || "New Chat";

      updateActiveSession(
        (s) => ({
          ...s,
          title: nextTitle,
          model: modelId,
          messages: [...baseMessages, userMsg, assistantMsg],
          updatedAt: Date.now(),
        }),
        true
      );

      if (overridePrompt === undefined) {
        setInput("");
        setAttachments([]);
      }
      const chosenFormat = targetFileFormat || detectRequestedFileFormat(promptText);
      setTargetFileFormat(null);

      setSending(true);
      setStatusBanner(null);
      const ac = new AbortController();
      abortRef.current = ac;
      const nxRequestId = "nxr-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
      activeReqRef.current = { requestId: nxRequestId, assistantId, chatId: activeSession?.id };
      const nxUiHeaders = { "Content-Type": "application/json", "X-NX-UI": "1", "X-NX-Request-Id": nxRequestId };
      setTimeout(() => scrollToBottom(true), 40);

      try {
        // === MODE 1: IMAGE GENERATION ===
        if (isImageModel) {
          setStatusBanner(`Generating image with ${activeModelDisplay.name}…`);
          const refImg = pendingAtts.find((a) => a.kind === "image" && (a.dataUrl || a.thumb));
          const res = await fetch("/api/images/generate", {
            method: "POST",
            headers: nxUiHeaders,
            signal: ac.signal,
            body: JSON.stringify({
              nx_request_id: nxRequestId,
              model: modelId,
              prompt: promptText || "A serene warm landscape at golden hour",
              image_base64: refImg?.dataUrl || refImg?.thumb || undefined,
              async: true,
              chat_id: activeSession?.id,
              assistant_id: assistantId,
            }),
          });
          let data = await res.json();
          if (res.status === 202 && data?.job_id) {
            const jobId = String(data.job_id);
            if (activeReqRef.current?.requestId === nxRequestId) activeReqRef.current.jobId = jobId;
            if (ac.signal.aborted) {
              fetch("/api/jobs/" + encodeURIComponent(jobId) + "/cancel", { method: "POST", keepalive: true }).catch(() => {});
              throw new DOMException("Aborted", "AbortError");
            }
            updateActiveSession((s) => ({
              ...s,
              messages: s.messages.map((m) =>
                m.id === assistantId ? { ...m, imageJob: { id: jobId, status: "queued", startedAt: Date.now() / 1000 } } : m
              ),
            }));
            for (;;) {
              if (ac.signal.aborted) throw new DOMException("Aborted", "AbortError");
              await new Promise((r) => setTimeout(r, 1500));
              let j: Record<string, any> = {};
              try {
                const pr = await fetch("/api/jobs/" + encodeURIComponent(jobId));
                j = await pr.json().catch(() => ({}));
                if (pr.status === 404) throw new Error("Image job was lost (server restarted)");
              } catch (e) {
                if (e instanceof Error && e.message.startsWith("Image job")) throw e;
                continue; // transient network error: keep polling
              }
              if (j.status === "done" && j.result) {
                data = j.result;
                break;
              }
              if (j.status === "failed" || j.status === "cancelled" || j.status === "interrupted") {
                throw new Error(j.error || ("Image generation " + j.status));
              }
              updateActiveSession((s) => ({
                ...s,
                messages: s.messages.map((m) =>
                  m.id === assistantId
                    ? { ...m, imageJob: { id: jobId, status: j.status || "running", progress: j.progress || null, startedAt: j.started_at || m.imageJob?.startedAt || null } }
                    : m
                ),
              }));
            }
          }
          if (!res.ok || !data?.ok) {
            throw new Error(data?.error || data?.detail || `Image generation failed (${res.status})`);
          }
          updateActiveSession(
            (s) => ({
              ...s,
              messages: s.messages.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      content: `Generated with **${data.model_name || activeModelDisplay.name}** in ${data.generation_time_s}s on ${data.backend}.`,
                      imageJob: null,
                      generatedImage: {
                        url: data.image_url,
                        filename: data.filename,
                        width: data.width,
                        height: data.height,
                        steps: data.steps,
                        seed: data.seed,
                        generationTimeS: data.generation_time_s,
                        backend: data.backend,
                        modelName: data.model_name,
                      },
                      metrics: { durationS: data.generation_time_s },
                    }
                  : m
              ),
              updatedAt: Date.now(),
            }),
            true
          );
          return;
        }

        // === MODE 1B: VIDEO GENERATION ===
        if (isVideoModel) {
          setStatusBanner(`Starting video generation with ${activeModelDisplay.name}…`);
          const refImg = pendingAtts.find((a) => a.kind === "image" && (a.dataUrl || a.thumb));
          if (activeModelObj?.needs_image && !refImg) {
            throw new Error(`${activeModelDisplay.name} requires a starting image. Attach an image first.`);
          }
          const [vw, vh] = videoOpts.preset.split("x").map((n) => parseInt(n, 10) || 320);
          const startRes = await fetch("/api/video/generate", {
            method: "POST",
            headers: nxUiHeaders,
            signal: ac.signal,
            body: JSON.stringify({
              nx_request_id: nxRequestId,
              model: modelId,
              prompt: promptText || "A scenic slow-motion cinematic shot",
              chat_id: activeSession?.id,
              assistant_id: assistantId,
              width: vw,
              height: vh,
              frames: videoOpts.frames,
              steps: videoOpts.steps,
              backend: videoOpts.backend,
              ...(refImg ? { image: refImg.dataUrl || refImg.thumb } : {}),
            }),
          });
          const startData = await startRes.json().catch(() => ({}));
          if (!startRes.ok || !startData?.job_id) {
            throw new Error(startData?.error || `Video generation failed (${startRes.status})`);
          }
          const jobId = startData.job_id as string;
          if (activeReqRef.current?.requestId === nxRequestId) activeReqRef.current.jobId = jobId;
          if (ac.signal.aborted) {
            fetch("/api/video/jobs/" + encodeURIComponent(jobId) + "/cancel", { method: "POST", keepalive: true }).catch(() => {});
            throw new DOMException("Aborted", "AbortError");
          }
          updateActiveSession((s) => ({
            ...s,
            messages: s.messages.map((m) =>
              m.id === assistantId
                ? { ...m, content: "", videoJob: { id: jobId, status: "queued" } }
                : m
            ),
            updatedAt: Date.now(),
          }));

          for (;;) {
            if (ac.signal.aborted) {
              fetch(`/api/video/jobs/${jobId}/cancel`, { method: "POST" }).catch(() => {});
              throw new DOMException("Aborted", "AbortError");
            }
            await new Promise((r) => setTimeout(r, 3000));
            const pollRes = await fetch(`/api/video/jobs/${jobId}`);
            const j = await pollRes.json().catch(() => ({}));
            if (j.status === "done") {
              const gv: GeneratedVideoInfo = {
                url: j.video_url || j.avi_url || "",
                downloadUrl: j.mp4_download_url || j.download_url || "",
                aviDownloadUrl: j.download_url,
                poster: j.poster_url,
                filename: j.mp4_filename || j.filename || "video.mp4",
                width: j.width || vw,
                height: j.height || vh,
                frames: j.frames || videoOpts.frames,
                fps: j.fps || 16,
                steps: j.steps || videoOpts.steps,
                seed: j.seed || 0,
                generationTimeS: j.generation_time_s || 0,
                backend: j.backend || videoOpts.backend,
                modelName: j.model_name || activeModelDisplay.name,
              };
              updateActiveSession(
                (s) => ({
                  ...s,
                  messages: s.messages.map((m) =>
                    m.id === assistantId
                      ? {
                          ...m,
                          content: `Generated video with **${gv.modelName}** in ${gv.generationTimeS}s on ${gv.backend}.`,
                          videoJob: undefined,
                          generatedVideo: gv,
                          metrics: { durationS: gv.generationTimeS },
                        }
                      : m
                  ),
                  updatedAt: Date.now(),
                }),
                true
              );
              refreshVideos();
              return;
            }
            if (j.status === "failed" || j.status === "cancelled") {
              throw new Error(j.error || `Video generation ${j.status}`);
            }
            const stepText = j.progress?.steps
              ? `Step ${j.progress.step}/${j.progress.steps}`
              : j.status || "running";
            setStatusBanner(`Video (${activeModelDisplay.name}): ${stepText}…`);
            updateActiveSession((s) => ({
              ...s,
              messages: s.messages.map((m) =>
                m.id === assistantId
                  ? { ...m, videoJob: { id: jobId, status: j.status || "running", progress: j.progress } }
                  : m
              ),
            }));
          }
        }

        // === MODE 2: AGENT / HARNESS (dsh) ===
        if (agentModeOn) {
          setStatusBanner("Running DeepSeek Harness (dsh)…");
          const steps: AgentStep[] = [];
          let accText = "";
          const t0 = performance.now();

          const res = await fetch("/api/agent/run", {
            method: "POST",
            headers: nxUiHeaders,
            signal: ac.signal,
            body: JSON.stringify({ task: promptText, model: modelId, nx_request_id: nxRequestId }),
          });
          if (!res.ok || !res.body) {
            throw new Error(`Agent request failed (${res.status})`);
          }

          const reader = res.body.getReader();
          const decoder = new TextDecoder();
          let buf = "";

          while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += decoder.decode(value, { stream: true });
            const lines = buf.split("\n");
            buf = lines.pop() || "";
            for (const raw of lines) {
              if (!raw.startsWith("data:")) continue;
              const payloadStr = raw.slice(5).trim();
              if (!payloadStr || payloadStr === "[DONE]") continue;
              let ev: Record<string, unknown>;
              try {
                ev = JSON.parse(payloadStr);
              } catch {
                continue;
              }
              const evType = String(ev.type || "");
              if (evType === "status") {
                setStatusBanner(String(ev.message || "Agent working…"));
                steps.push({
                  id: uid(),
                  kind: "status",
                  name: String(ev.message || "Status"),
                  status: "done",
                  ts: Date.now(),
                });
              } else if (evType === "tool") {
                const name = String(ev.name || "tool");
                const isDone = String(ev.status || "") === "done";
                setStatusBanner(`Agent tool: ${name}`);
                steps.push({
                  id: uid(),
                  kind: "tool",
                  name,
                  status: isDone ? "done" : "running",
                  input: ev.input ? (typeof ev.input === "string" ? ev.input : JSON.stringify(ev.input, null, 2)) : undefined,
                  output: ev.output ? (typeof ev.output === "string" ? ev.output : JSON.stringify(ev.output, null, 2)) : undefined,
                  ts: Date.now(),
                });
              } else if (evType === "text") {
                accText += String(ev.text || "");
              } else if (evType === "log") {
                steps.push({
                  id: uid(),
                  kind: "log",
                  name: "Output",
                  status: "done",
                  output: String(ev.text || ""),
                  ts: Date.now(),
                });
              } else if (evType === "error") {
                steps.push({
                  id: uid(),
                  kind: "error",
                  name: "Error",
                  status: "error",
                  output: String(ev.error || "Agent error"),
                  ts: Date.now(),
                });
                if (!accText) accText = `**Agent error:** ${String(ev.error || "Unknown error")}`;
              } else if (evType === "done" && ev.text && !accText) {
                accText = String(ev.text);
              }

              updateActiveSession((s) => ({
                ...s,
                messages: s.messages.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        content: accText || (steps.length ? "Working…" : ""),
                        agentSteps: [...steps],
                        metrics: { durationS: Number(((performance.now() - t0) / 1000).toFixed(1)) },
                      }
                    : m
                ),
                updatedAt: Date.now(),
              }));
            }
          }

          updateActiveSession((s) => ({ ...s, updatedAt: Date.now() }), true);
          if (chosenFormat && accText.trim()) {
            await generateAndAttachFile(chosenFormat, nextTitle, accText, assistantId);
          }
          return;
        }

        // === MODE 3: TEXT LLM (+ optional Web Search + optional File Generation) ===
        let webSources: WebSource[] = [];
        let webContextBlock = "";

        if (webSearchOn && promptText) {
          setStatusBanner("Searching the web…");
          try {
            const wsRes = await fetch("/api/web/search", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              signal: ac.signal,
              body: JSON.stringify({ query: promptText, max_results: 5 }),
            });
            if (wsRes.ok) {
              const wsData = await wsRes.json();
              const hits: WebSource[] = (wsData.results || []).map((r: { title: string; url: string; snippet?: string }) => ({
                title: r.title,
                url: r.url,
                snippet: r.snippet,
              }));
              webSources = hits;

              // Fetch top 2 pages for deeper grounding
              const fetchedExcerpts: string[] = [];
              for (let i = 0; i < Math.min(2, hits.length); i++) {
                setStatusBanner(`Reading source ${i + 1}/${Math.min(2, hits.length)}…`);
                try {
                  const wfRes = await fetch("/api/web/fetch", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    signal: ac.signal,
                    body: JSON.stringify({ url: hits[i].url, max_chars: 3500 }),
                  });
                  if (wfRes.ok) {
                    const wfData = await wfRes.json();
                    if (wfData?.text) {
                      hits[i].fetched = true;
                      fetchedExcerpts.push(`[Source ${i + 1}: ${hits[i].title} (${hits[i].url})]
${wfData.text}`);
                    }
                  }
                } catch {
                  // ignore individual fetch fail
                }
              }

              const summaryLines = hits
                .map((h, i) => `[${i + 1}] ${h.title} — ${h.url}
${h.snippet || ""}`)
                .join("\n\n");
              webContextBlock =
                "Live web search results for the user's question (cite sources using [1], [2], etc. when relevant):\n\n" +
                summaryLines +
                (fetchedExcerpts.length ? "\n\nPage excerpts:\n\n" + fetchedExcerpts.join("\n\n") : "");

              updateActiveSession((s) => ({
                ...s,
                messages: s.messages.map((m) =>
                  m.id === assistantId ? { ...m, webSources } : m
                ),
              }));
            }
          } catch {
            // continue without web context if aborted/failed
          }
        }

        // Build system prompt
        let sysPrompt = params.systemPrompt || "";
        if (chosenFormat) {
          sysPrompt +=
            `

The user wants a downloadable ${chosenFormat.toUpperCase()} file. Output ONLY the clean, complete, well-structured document content (use Markdown headings, lists, and tables for docx/pdf/plan/md/html, valid JSON for json, or clean CSV rows for csv/xlsx) with no conversational filler before or after.`;
        }
        if (webContextBlock) {
          sysPrompt += "\n\n" + webContextBlock;
        }

        const historyPayload: Array<{ role: string; content: unknown }> = [];
        if (sysPrompt.trim()) {
          historyPayload.push({ role: "system", content: sysPrompt.trim() });
        }
        for (const m of [...baseMessages, userMsg]) {
          if (m.role === "user") {
            historyPayload.push({
              role: "user",
              content: buildUserContent(m.content, m.attachments),
            });
          } else if (m.role === "assistant" && m.content) {
            historyPayload.push({ role: "assistant", content: m.content });
          }
        }

        setStatusBanner(`Thinking with ${activeModelDisplay.name}…`);
        const t0 = performance.now();
        let rawContent = "";
        let rawReasoning = "";
        let thinkStart: number | null = null;
        let thinkMs = 0;
        let genTokens = 0;

        const reqBody: Record<string, unknown> = {
          model: modelId,
          messages: historyPayload,
          temperature: params.temperature,
          top_p: params.topP,
          max_tokens: params.maxTokens,
          stream: params.stream,
          nx_chat_id: activeSession?.id,
          nx_assistant_id: assistantId,
          nx_request_id: nxRequestId,
        };
        if (params.thinking === "off" || (chosenFormat && params.thinking === "auto")) {
          // File generation needs the answer text itself; in auto mode the small models
          // can spend the whole token budget thinking and return an empty reply.
          reqBody.chat_template_kwargs = { enable_thinking: false };
        } else if (params.thinking === "on") {
          reqBody.chat_template_kwargs = { enable_thinking: true };
        }

        const res = await fetch("/v1/chat/completions", {
          method: "POST",
          headers: nxUiHeaders,
          signal: ac.signal,
          body: JSON.stringify(reqBody),
        });

        if (!res.ok) {
          const errText = await res.text().catch(() => "");
          throw new Error(`Model error (${res.status}): ${errText.slice(0, 220)}`);
        }

        if (params.stream && res.body) {
          const reader = res.body.getReader();
          const decoder = new TextDecoder();
          let buf = "";
          while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += decoder.decode(value, { stream: true });
            const lines = buf.split("\n");
            buf = lines.pop() || "";
            for (const line of lines) {
              const trimmed = line.trim();
              if (!trimmed.startsWith("data:")) continue;
              const dataStr = trimmed.slice(5).trim();
              if (dataStr === "[DONE]") continue;
              try {
                const chunk = JSON.parse(dataStr);
                const delta = chunk.choices?.[0]?.delta;
                if (!delta) continue;
                const rDelta = delta.reasoning_content || delta.reasoning || "";
                const cDelta = delta.content || "";
                if (rDelta) {
                  if (thinkStart === null) thinkStart = performance.now();
                  rawReasoning += rDelta;
                  thinkMs = Math.round(performance.now() - thinkStart);
                  genTokens++;
                }
                if (cDelta) {
                  if (thinkStart !== null && !thinkMs) thinkMs = Math.round(performance.now() - thinkStart);
                  rawContent += cDelta;
                  genTokens++;
                }
                const split = splitThinking(rawContent);
                const finalReasoning = (rawReasoning || split.reasoning).trim();
                const finalContent = rawReasoning ? rawContent : split.content;
                const elapsedS = Math.max(0.1, (performance.now() - t0) / 1000);

                updateActiveSession((s) => ({
                  ...s,
                  messages: s.messages.map((m) =>
                    m.id === assistantId
                      ? {
                          ...m,
                          content: finalContent,
                          reasoning: finalReasoning || undefined,
                          thinkingMs: thinkMs || undefined,
                          webSources: webSources.length ? webSources : undefined,
                          metrics: {
                            tokens: genTokens,
                            durationS: Number(elapsedS.toFixed(1)),
                            tps: Number((genTokens / elapsedS).toFixed(1)),
                          },
                        }
                      : m
                  ),
                  updatedAt: Date.now(),
                }));
              } catch {
                // ignore malformed SSE chunk
              }
            }
          }
        } else {
          const data = await res.json();
          const msg = data.choices?.[0]?.message || {};
          rawReasoning = msg.reasoning_content || msg.reasoning || "";
          rawContent = msg.content || "";
          const split = splitThinking(rawContent);
          const finalReasoning = (rawReasoning || split.reasoning).trim();
          const finalContent = rawReasoning ? rawContent : split.content;
          const elapsedS = Math.max(0.1, (performance.now() - t0) / 1000);
          updateActiveSession((s) => ({
            ...s,
            messages: s.messages.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    content: finalContent,
                    reasoning: finalReasoning || undefined,
                    webSources: webSources.length ? webSources : undefined,
                    metrics: {
                      tokens: data.usage?.completion_tokens,
                      durationS: Number(elapsedS.toFixed(1)),
                      tps: data.usage?.completion_tokens
                        ? Number((data.usage.completion_tokens / elapsedS).toFixed(1))
                        : undefined,
                    },
                  }
                : m
            ),
            updatedAt: Date.now(),
          }));
        }

        // Persist finished session
        const splitFinal = splitThinking(rawContent);
        const finalBody = rawReasoning ? rawContent : splitFinal.content;
        updateActiveSession((s) => ({ ...s, updatedAt: Date.now() }), true);

        // If user requested a file format, generate it immediately!
        if (chosenFormat && finalBody.trim()) {
          setStatusBanner(`Creating downloadable ${chosenFormat.toUpperCase()} file…`);
          await generateAndAttachFile(chosenFormat, nextTitle, finalBody, assistantId);
        }
      } catch (err) {
        if ((err as Error)?.name === "AbortError") {
          toast("Generation stopped", "info");
        } else {
          const msg = err instanceof Error ? err.message : String(err);
          updateActiveSession(
            (s) => ({
              ...s,
              messages: s.messages.map((m) =>
                m.id === assistantId ? { ...m, content: `**Error:** ${msg}`, imageJob: null, videoJob: undefined } : m
              ),
              updatedAt: Date.now(),
            }),
            true
          );
          // Image/video generation errors are shown only inside the assistant reply in the chat,
          // never as a toast above the chat input.
          if (!isImageModel && !isVideoModel) toast(msg, "error");
        }
      } finally {
        setSending(false);
        setStatusBanner(null);
        abortRef.current = null;
        if (activeReqRef.current?.requestId === nxRequestId) activeReqRef.current = null;
      }
    },
    [
      activeModelDisplay.name,
      activeSession,
      agentModeOn,
      attachments,
      generateAndAttachFile,
      input,
      activeModelObj,
      isImageModel,
      isVideoModel,
      params,
      refreshVideos,
      videoOpts,
      scrollToBottom,
      selectedModel,
      sending,
      status?.loaded_model,
      targetFileFormat,
      textModels,
      toast,
      updateActiveSession,
      webSearchOn,
    ]
  );

  const filteredSessions = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter(
      (s) =>
        s.title.toLowerCase().includes(q) ||
        s.messages.some((m) => m.content.toLowerCase().includes(q))
    );
  }, [sessions, searchQuery]);

  const messages = activeSession?.messages || [];

  return (
    <div className="h-[100dvh] w-full flex bg-canvas text-fg overflow-hidden relative">
      {/* Mobile drawer backdrop */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/55 backdrop-blur-[2px] lg:hidden"
          onClick={() => setDrawerOpen(false)}
        />
      )}

      {/* Slide-over Drawer (Mobile overlay + Desktop sidebar) */}
      <aside
        className={`fixed lg:static inset-y-0 left-0 z-50 w-72 shrink-0 flex flex-col bg-surface-1 border-r border-line transition-transform duration-200 ease-out ${
          drawerOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0"
        }`}
      >
        {/* Drawer Header */}
        <div className="h-13 px-3.5 flex items-center justify-between border-b border-line shrink-0">
          <div className="flex items-center gap-2">
            <div className="w-7 h-7 rounded-lg bg-accent flex items-center justify-center text-on-accent font-bold text-xs shadow-sm">
              NX
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight leading-none">NX·AI</div>
              <div className="text-[10px] font-mono text-fg-3 mt-0.5">
                {connected ? "NPU Online" : "Offline"}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              onClick={createNewChat}
              className="p-2 rounded-lg text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
              title="New chat"
              aria-label="New chat"
            >
              <SquarePen className="w-4 h-4" />
            </button>
            <button
              onClick={() => setDrawerOpen(false)}
              className="p-2 rounded-lg text-fg-2 hover:text-fg hover:bg-surface-2 lg:hidden"
              aria-label="Close drawer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Drawer Tabs: Chats | Files */}
        <div className="px-3 pt-2.5 pb-1.5 flex items-center gap-1">
          <button
            onClick={() => setDrawerTab("chats")}
            className={`flex-1 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center justify-center gap-1.5 ${
              drawerTab === "chats"
                ? "bg-surface-2 text-fg"
                : "text-fg-3 hover:text-fg hover:bg-surface-2/50"
            }`}
          >
            <MessageSquare className="w-3.5 h-3.5" />
            <span>Chats ({sessions.length})</span>
          </button>
          <button
            onClick={() => {
              setDrawerTab("files");
              refreshFiles();
            }}
            className={`flex-1 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center justify-center gap-1.5 ${
              drawerTab === "files"
                ? "bg-surface-2 text-fg"
                : "text-fg-3 hover:text-fg hover:bg-surface-2/50"
            }`}
          >
            <FolderOpen className="w-3.5 h-3.5" />
            <span>Files ({savedFiles.length})</span>
          </button>
          <button
            onClick={() => {
              setDrawerTab("videos");
              refreshVideos();
            }}
            className={`flex-1 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center justify-center gap-1 ${
              drawerTab === "videos"
                ? "bg-surface-2 text-fg"
                : "text-fg-3 hover:text-fg hover:bg-surface-2/50"
            }`}
          >
            <Film className="w-3.5 h-3.5" />
            <span>Videos ({savedVideos.length})</span>
          </button>
        </div>

        {drawerTab === "chats" ? (
          <>
            {/* Search chats */}
            <div className="px-3 py-1.5">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-fg-3 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search chats…"
                  className="w-full pl-8 pr-2.5 py-1.5 rounded-lg bg-surface-2/70 border border-line text-xs text-fg placeholder:text-fg-3 focus:outline-none focus:border-accent"
                />
              </div>
            </div>

            {/* Chat List */}
            <div className="flex-1 overflow-y-auto px-2 py-1 space-y-0.5">
              {filteredSessions.map((s) => {
                const isActive = s.id === activeSession?.id;
                const isRenaming = renamingId === s.id;
                return (
                  <div
                    key={s.id}
                    className={`group flex items-center gap-1.5 px-2.5 py-2 rounded-xl text-xs cursor-pointer transition-colors ${
                      isActive
                        ? "bg-accent-soft text-fg font-medium"
                        : "text-fg-2 hover:bg-surface-2 hover:text-fg"
                    }`}
                    onClick={() => !isRenaming && selectSession(s.id)}
                  >
                    {s.pinned && <Pin className="w-3 h-3 text-accent shrink-0" />}
                    {isRenaming ? (
                      <input
                        autoFocus
                        value={renameValue}
                        onChange={(e) => setRenameValue(e.target.value)}
                        onBlur={() => commitRename(s.id)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") commitRename(s.id);
                          if (e.key === "Escape") setRenamingId(null);
                        }}
                        onClick={(e) => e.stopPropagation()}
                        className="flex-1 bg-canvas border border-accent rounded px-1.5 py-0.5 text-xs text-fg focus:outline-none"
                      />
                    ) : (
                      <div className="flex-1 min-w-0">
                        <div className="truncate">{s.title || "New Chat"}</div>
                        <div className="text-[10px] text-fg-3 mt-0.5">{relativeTime(s.updatedAt)}</div>
                      </div>
                    )}
                    {!isRenaming && (
                      <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            togglePinSession(s.id);
                          }}
                          className="p-1 rounded hover:bg-surface-3 text-fg-3 hover:text-fg"
                          title={s.pinned ? "Unpin" : "Pin"}
                        >
                          <Pin className="w-3 h-3" />
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            setRenamingId(s.id);
                            setRenameValue(s.title);
                          }}
                          className="p-1 rounded hover:bg-surface-3 text-fg-3 hover:text-fg"
                          title="Rename"
                        >
                          <Edit3 className="w-3 h-3" />
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            deleteSessionById(s.id);
                          }}
                          className="p-1 rounded hover:bg-danger/15 text-fg-3 hover:text-danger"
                          title="Delete"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </>
        ) : drawerTab === "videos" ? (
          /* Generated Videos Library (CRUD: list, download, rename, delete) */
          <div className="flex-1 overflow-y-auto px-2.5 py-1.5 space-y-1.5">
            {savedVideos.length === 0 ? (
              <div className="text-center py-8 px-3 text-xs text-fg-3">
                No generated videos yet. Select a Wan video model from the picker to generate clips.
              </div>
            ) : (
              savedVideos.map((v) => (
                <div
                  key={v.filename}
                  className="p-2.5 rounded-xl bg-surface-2/70 border border-line text-xs flex items-start gap-2"
                >
                  <Film className="w-4 h-4 text-accent shrink-0 mt-0.5" />
                  <div className="flex-1 min-w-0">
                    {renamingVideo === v.filename ? (
                      <input
                        autoFocus
                        value={renameVideoVal}
                        onChange={(e) => setRenameVideoVal(e.target.value)}
                        onBlur={() => commitRenameVideo(v.filename)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") commitRenameVideo(v.filename);
                          if (e.key === "Escape") setRenamingVideo(null);
                        }}
                        className="w-full bg-canvas border border-accent rounded px-1.5 py-0.5 text-xs text-fg focus:outline-none"
                      />
                    ) : (
                      <div className="font-medium text-fg truncate" title={v.filename}>
                        {v.filename}
                      </div>
                    )}
                    <div className="text-[10px] text-fg-3 mt-0.5">{formatBytes(v.size)}</div>
                  </div>
                  <div className="flex items-center gap-0.5 shrink-0">
                    <a
                      href={v.download_url}
                      download={v.filename}
                      className="p-1.5 rounded-lg hover:bg-surface-3 text-fg-2 hover:text-accent"
                      title="Download video"
                    >
                      <Download className="w-3.5 h-3.5" />
                    </a>
                    <button
                      onClick={() => {
                        setRenamingVideo(v.filename);
                        setRenameVideoVal(v.filename);
                      }}
                      className="p-1.5 rounded-lg hover:bg-surface-3 text-fg-3 hover:text-fg"
                      title="Rename video"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => deleteSavedVideo(v.filename)}
                      className="p-1.5 rounded-lg hover:bg-danger/15 text-fg-3 hover:text-danger"
                      title="Delete video"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        ) : (
          /* Generated Files Library */
          <div className="flex-1 overflow-y-auto px-2.5 py-1.5 space-y-1.5">
            {savedFiles.length === 0 ? (
              <div className="text-center py-8 px-3 text-xs text-fg-3">
                No generated files yet. Use the file button in chat to create DOCX, PDF, HTML, MD, Plan, CSV, JSON, or XLSX files.
              </div>
            ) : (
              savedFiles.map((f) => (
                <div
                  key={f.filename}
                  className="p-2.5 rounded-xl bg-surface-2/70 border border-line text-xs flex items-start gap-2"
                >
                  <span className="px-1.5 py-0.5 rounded bg-accent-soft text-accent font-mono text-[10px] font-semibold uppercase shrink-0">
                    {f.format}
                  </span>
                  <div className="flex-1 min-w-0">
                    <div className="font-medium text-fg truncate" title={f.filename}>
                      {f.filename}
                    </div>
                    <div className="text-[10px] text-fg-3 mt-0.5">{formatBytes(f.size)}</div>
                  </div>
                  <div className="flex items-center gap-0.5 shrink-0">
                    <a
                      href={f.download_url}
                      download={f.filename}
                      className="p-1.5 rounded-lg hover:bg-surface-3 text-fg-2 hover:text-accent"
                      title="Download"
                    >
                      <Download className="w-3.5 h-3.5" />
                    </a>
                    <button
                      onClick={() => deleteSavedFile(f.filename)}
                      className="p-1.5 rounded-lg hover:bg-danger/15 text-fg-3 hover:text-danger"
                      title="Delete file"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {/* Pinned Bottom Navigation: Dashboard, Models, Settings, Logs */}
        <div
          className="p-2.5 border-t border-line bg-surface-1 shrink-0"
          style={{ paddingBottom: "max(0.625rem, env(safe-area-inset-bottom))" }}
        >
          <div className="grid grid-cols-2 gap-1">
            <Link
              href="/admin/"
              className="flex items-center gap-2 px-2.5 py-2 rounded-xl text-xs font-medium text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
            >
              <Activity className="w-3.5 h-3.5 text-accent" />
              <span>Dashboard</span>
            </Link>
            <Link
              href="/admin/models/"
              className="flex items-center gap-2 px-2.5 py-2 rounded-xl text-xs font-medium text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
            >
              <Box className="w-3.5 h-3.5 text-accent" />
              <span>Models</span>
            </Link>
            <Link
              href="/admin/settings/"
              className="flex items-center gap-2 px-2.5 py-2 rounded-xl text-xs font-medium text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
            >
              <Settings className="w-3.5 h-3.5 text-accent" />
              <span>Settings</span>
            </Link>
            <Link
              href="/admin/logs/"
              className="flex items-center gap-2 px-2.5 py-2 rounded-xl text-xs font-medium text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
            >
              <Terminal className="w-3.5 h-3.5 text-accent" />
              <span>Logs</span>
            </Link>
          </div>
        </div>
      </aside>

      {/* Main Chat Column */}
      <div className="flex-1 min-w-0 flex flex-col h-[100dvh]">
        {/* ONE Slim Top Bar */}
        <header
          className="h-13 px-2.5 sm:px-4 flex items-center justify-between gap-2 border-b border-line bg-canvas/90 backdrop-blur-md shrink-0 z-30"
          style={{ paddingTop: "env(safe-area-inset-top)" }}
        >
          <div className="flex items-center gap-1.5 min-w-0">
            <button
              onClick={() => setDrawerOpen((v) => !v)}
              className="p-2 rounded-xl text-fg-2 hover:text-fg hover:bg-surface-2 lg:hidden shrink-0"
              aria-label="Open menu"
            >
              <Menu className="w-5 h-5" />
            </button>

            {/* Model Picker Pill (outside-click close) */}
            <div className="relative min-w-0" ref={modelPickerRef}>
              <button
                onClick={() => setModelPickerOpen((v) => !v)}
                className="flex items-center gap-2 px-2.5 py-1.5 rounded-xl bg-surface-1 hover:bg-surface-2 border border-line text-sm font-medium text-fg max-w-[230px] sm:max-w-[340px] transition-colors"
              >
                <span
                  className={`w-2 h-2 rounded-full shrink-0 ${
                    activeModelObj?.status === "loaded"
                      ? "bg-success"
                      : activeModelObj?.status === "loading"
                      ? "bg-warning animate-pulse"
                      : "bg-fg-3/50"
                  }`}
                />
                <span className="truncate">{activeModelDisplay.name}</span>
                <span
                  title={activeModelProc.fullDevice}
                  className={`px-1.5 py-0.5 rounded-md text-[10px] font-semibold shrink-0 ${activeModelProc.pillClass}`}
                >
                  {activeModelProc.label}
                </span>
                {activeModelDisplay.paramSize && (
                  <span className="hidden sm:inline px-1.5 py-0.5 rounded-md bg-surface-2 text-fg-2 font-mono text-[10px] shrink-0">
                    {activeModelDisplay.paramSize}
                  </span>
                )}
                {activeModelDisplay.uncensored && (
                  <span className="hidden md:inline px-1.5 py-0.5 rounded-md bg-warning/15 text-warning text-[10px] font-medium shrink-0">
                    Uncensored
                  </span>
                )}
                <ChevronDown className={`w-3.5 h-3.5 text-fg-3 shrink-0 transition-transform duration-150 ${modelPickerOpen ? "rotate-180" : ""}`} />
              </button>

              {modelPickerOpen && (() => {
                const filterProc = (list: ModelItem[]) =>
                  pickerNpuOnly ? list.filter((m) => getProcessorBadge(m).isNpu) : list;
                const filteredText = filterProc(textModels);
                const filteredImage = filterProc(imageModels);
                const filteredVideo = filterProc(videoModels);
                const imgNpu = filteredImage.filter((m) => getProcessorBadge(m).isNpu);
                const imgOther = filteredImage.filter((m) => !getProcessorBadge(m).isNpu);
                const vidNpu = filteredVideo.filter((m) => getProcessorBadge(m).isNpu);
                const vidOther = filteredVideo.filter((m) => !getProcessorBadge(m).isNpu);
                const showText = pickerTab === "all" || pickerTab === "llm";
                const showImage = pickerTab === "all" || pickerTab === "image";
                const showVideo = pickerTab === "all" || pickerTab === "video";

                const renderMediaRow = (m: ModelItem, kind: "image" | "video") => {
                  const info = formatModelDisplay(m);
                  const proc = getProcessorBadge(m);
                  const isSel = m.id === selectedModel;
                  const RowIcon = kind === "image" ? ImageIcon : Film;
                  return (
                    <button
                      key={m.id}
                      disabled={m.ready === false}
                      onClick={() => {
                        setSelectedModel(m.id);
                        setModelPickerOpen(false);
                      }}
                      className={`w-full text-left px-2.5 py-2 rounded-xl flex items-start gap-2.5 transition-colors cursor-pointer ${
                        m.ready === false
                          ? "opacity-55 cursor-not-allowed"
                          : isSel
                          ? "bg-accent-soft text-fg ring-1 ring-accent/30"
                          : "hover:bg-surface-2 text-fg"
                      }`}
                    >
                      <RowIcon className={`w-3.5 h-3.5 shrink-0 mt-0.5 ${proc.isNpu ? "text-emerald-500" : "text-accent"}`} />
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="text-xs font-semibold truncate">{info.name}</span>
                          {isSel && <Check className="w-3.5 h-3.5 text-accent shrink-0 ml-auto" />}
                        </div>
                        <div className="flex items-center gap-1 flex-wrap mt-1">
                          <span title={proc.fullDevice} className={`px-1.5 py-0.2 rounded text-[10px] font-semibold leading-4 ${proc.pillClass}`}>
                            {proc.label}
                          </span>
                          {(m.param_size || info.paramSize) && (
                            <span className="px-1.5 py-0.2 rounded bg-surface-2 text-fg-2 font-mono text-[10px] leading-4">
                              {m.param_size || info.paramSize}
                            </span>
                          )}
                          {(m.uncensored || info.uncensored) && (
                            <span className="px-1.5 py-0.2 rounded bg-warning/15 text-warning text-[10px] font-medium leading-4">
                              Uncensored
                            </span>
                          )}
                          {m.downloading && (
                            <span className="px-1.5 py-0.2 rounded bg-info/15 text-info text-[10px] leading-4">
                              Downloading…
                            </span>
                          )}
                          {m.ready === false && !m.downloading && (
                            <span className="px-1.5 py-0.2 rounded bg-surface-2 text-fg-3 text-[10px] leading-4">
                              Not ready
                            </span>
                          )}
                        </div>
                        {m.description && (
                          <div className="text-[10px] text-fg-3 truncate mt-0.5">
                            {m.description}
                          </div>
                        )}
                      </div>
                    </button>
                  );
                };

                return (
                  <div
                    data-nx-native-npu="1"
                    className="nx-pop fixed sm:absolute left-3 right-3 sm:left-0 sm:right-auto top-14 sm:top-full sm:mt-1.5 sm:w-[400px] max-h-[75dvh] flex flex-col rounded-2xl bg-overlay border border-line-strong shadow-2xl overflow-hidden z-50"
                  >
                    {/* Sticky filter tabs inside dropdown */}
                    <div className="px-2.5 pt-2.5 pb-2 border-b border-line bg-surface-1/80 backdrop-blur-sm space-y-1.5 shrink-0">
                      <div className="flex items-center gap-1">
                        {(
                          [
                            { id: "all", label: "All" },
                            { id: "llm", label: `Text (${textModels.length})` },
                            { id: "image", label: `Image (${imageModels.length})` },
                            { id: "video", label: `Video (${videoModels.length})` },
                          ] as const
                        ).map((t) => (
                          <button
                            key={t.id}
                            onClick={() => setPickerTab(t.id)}
                            className={`flex-1 px-2 py-1.5 rounded-lg text-[11px] font-medium transition-colors cursor-pointer whitespace-nowrap ${
                              pickerTab === t.id
                                ? "bg-accent text-on-accent shadow-xs"
                                : "text-fg-2 hover:text-fg hover:bg-surface-2"
                            }`}
                          >
                            {t.label}
                          </button>
                        ))}
                      </div>
                      <div className="flex items-center justify-between gap-2 px-0.5">
                        <button
                          onClick={() => setPickerNpuOnly((v) => !v)}
                          className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-semibold transition-colors cursor-pointer ${
                            pickerNpuOnly
                              ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 border border-emerald-500/40"
                              : "bg-surface-2 text-fg-2 hover:text-fg border border-transparent"
                          }`}
                        >
                          <Sparkles className="w-3 h-3" />
                          Hexagon NPU only
                        </button>
                        <span className="text-[10px] text-fg-3 tabular-nums">
                          {imageModels.filter((m) => getProcessorBadge(m).isNpu).length} NPU image · {videoModels.filter((m) => getProcessorBadge(m).isNpu).length} NPU video
                        </span>
                      </div>
                    </div>

                    {/* Scrollable model groups */}
                    <div className="overflow-y-auto p-2 space-y-2">
                      {/* Quick access to Hexagon NPU image models in the default All view */}
                      {pickerTab === "all" && imgNpu.length > 0 && (
                        <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/5 p-2">
                          <div className="px-1 pb-1.5 text-[11px] font-semibold text-emerald-700 dark:text-emerald-300 flex items-center gap-1.5">
                            <ImageIcon className="w-3 h-3" />
                            <span>Hexagon NPU image models</span>
                          </div>
                          <div className="grid grid-cols-1 min-[360px]:grid-cols-2 gap-1.5">
                            {imgNpu.map((m) => {
                              const info = formatModelDisplay(m);
                              const isSel = m.id === selectedModel;
                              return (
                                <button
                                  key={m.id}
                                  disabled={m.ready === false}
                                  onClick={() => {
                                    setSelectedModel(m.id);
                                    setModelPickerOpen(false);
                                  }}
                                  className={`text-left px-2 py-1.5 rounded-lg border text-[11px] font-semibold leading-snug transition-colors cursor-pointer ${
                                    isSel ? "bg-accent-soft border-accent/40 text-fg" : "bg-surface-1 border-line hover:bg-surface-2 text-fg"
                                  } ${m.ready === false ? "opacity-55 cursor-not-allowed" : ""}`}
                                >
                                  <span className="block whitespace-nowrap text-[10.5px] tracking-tight" title={info.name}>{info.name}</span>
                                  <span className="mt-0.5 flex items-center gap-1">
                                    <span className="px-1 rounded bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 text-[9px] font-semibold">NPU</span>
                                    {(m.uncensored || info.uncensored) && (
                                      <span className="px-1 rounded bg-warning/15 text-warning text-[9px] font-medium">Uncensored</span>
                                    )}
                                  </span>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}
                      {/* Group 1: Text -> Text */}
                      {showText && (
                        <div>
                          <div className="px-2.5 py-1 text-[11px] font-semibold text-fg-3 flex items-center justify-between">
                            <span>Text → Text</span>
                            <span className="text-[10px] font-normal text-info flex items-center gap-1">
                              <Eye className="w-3 h-3" /> Vision enabled
                            </span>
                          </div>
                          <div className="space-y-0.5">
                            {filteredText.map((m) => {
                              const info = formatModelDisplay(m);
                              const proc = getProcessorBadge(m);
                              const isSel = m.id === selectedModel;
                              return (
                                <button
                                  key={m.id}
                                  onClick={() => {
                                    setSelectedModel(m.id);
                                    setModelPickerOpen(false);
                                  }}
                                  className={`w-full text-left px-2.5 py-2 rounded-xl flex items-start gap-2.5 transition-colors cursor-pointer ${
                                    isSel ? "bg-accent-soft text-fg ring-1 ring-accent/30" : "hover:bg-surface-2 text-fg"
                                  }`}
                                >
                                  <span
                                    className={`w-2 h-2 rounded-full shrink-0 mt-1.5 ${
                                      m.status === "loaded"
                                        ? "bg-success"
                                        : m.status === "loading"
                                        ? "bg-warning animate-pulse"
                                        : "bg-fg-3/40"
                                    }`}
                                  />
                                  <div className="flex-1 min-w-0">
                                    <div className="flex items-center gap-1.5 min-w-0">
                                      <span className="text-xs font-semibold truncate">{info.name}</span>
                                      {isSel && <Check className="w-3.5 h-3.5 text-accent shrink-0 ml-auto" />}
                                    </div>
                                    <div className="flex items-center gap-1 flex-wrap mt-1">
                                      <span title={proc.fullDevice} className={`px-1.5 py-0.2 rounded text-[10px] font-semibold leading-4 ${proc.pillClass}`}>
                                        {proc.label}
                                      </span>
                                      {info.paramSize && (
                                        <span className="px-1.5 py-0.2 rounded bg-surface-2 text-fg-2 font-mono text-[10px] leading-4">
                                          {info.paramSize}
                                        </span>
                                      )}
                                      {info.uncensored && (
                                        <span className="px-1.5 py-0.2 rounded bg-warning/15 text-warning text-[10px] font-medium leading-4">
                                          Uncensored
                                        </span>
                                      )}
                                      <span className="px-1.5 py-0.2 rounded bg-info/15 text-info text-[10px] leading-4">
                                        Vision
                                      </span>
                                      <span className="text-[10px] text-fg-3 font-mono ml-0.5 tabular-nums">
                                        {info.quant || m.quant} · {formatBytes(m.size)}
                                      </span>
                                    </div>
                                  </div>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {/* Group 2: Text + Image -> Image */}
                      {showImage && (
                        <div className={showText ? "border-t border-line pt-2" : ""}>
                          <div className="px-2.5 py-1 text-[11px] font-semibold text-fg-3 flex items-center justify-between">
                            <span>Text + Image → Image</span>
                            <ImageIcon className="w-3 h-3 text-accent" />
                          </div>
                          {filteredImage.length === 0 ? (
                            <div className="px-2.5 py-2 text-[11px] text-fg-3">No matching image models.</div>
                          ) : (
                            <div className="space-y-0.5">
                              {imgNpu.length > 0 && (
                                <>
                                  <div className="px-2.5 pt-1 pb-0.5 flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
                                    <span className="px-1.5 py-0.2 rounded bg-emerald-500/15 border border-emerald-500/25">NPU</span>
                                    <span>Hexagon NPU</span>
                                  </div>
                                  {imgNpu.map((m) => renderMediaRow(m, "image"))}
                                </>
                              )}
                              {imgOther.length > 0 && (
                                <>
                                  <div className="px-2.5 pt-2 pb-0.5 flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-sky-600 dark:text-sky-400">
                                    <span className="px-1.5 py-0.2 rounded bg-sky-500/15 border border-sky-500/25">GPU</span>
                                    <span>GPU · Adreno Vulkan</span>
                                  </div>
                                  {imgOther.map((m) => renderMediaRow(m, "image"))}
                                </>
                              )}
                            </div>
                          )}
                        </div>
                      )}

                      {/* Group 3: Text -> Video / Image -> Video */}
                      {showVideo && (
                        <div className={showText || showImage ? "border-t border-line pt-2" : ""}>
                          <div className="px-2.5 py-1 text-[11px] font-semibold text-fg-3 flex items-center justify-between">
                            <span>Text → Video / Image → Video</span>
                            <Film className="w-3 h-3 text-accent" />
                          </div>
                          {filteredVideo.length === 0 ? (
                            <div className="px-2.5 py-2 text-[11px] text-fg-3">No matching video models.</div>
                          ) : (
                            <div className="space-y-0.5">
                              {vidNpu.length > 0 && (
                                <>
                                  <div className="px-2.5 pt-1 pb-0.5 flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
                                    <span className="px-1.5 py-0.2 rounded bg-emerald-500/15 border border-emerald-500/25">NPU</span>
                                    <span>Hexagon NPU</span>
                                  </div>
                                  {vidNpu.map((m) => renderMediaRow(m, "video"))}
                                </>
                              )}
                              {vidOther.length > 0 && (
                                <>
                                  <div className="px-2.5 pt-2 pb-0.5 flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-amber-600 dark:text-amber-400">
                                    <span className="px-1.5 py-0.2 rounded bg-amber-500/15 border border-amber-500/25">CPU / GPU</span>
                                    <span>Oryon CPU · Adreno Vulkan</span>
                                  </div>
                                  {vidOther.map((m) => renderMediaRow(m, "video"))}
                                </>
                              )}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })()}
            </div>
          </div>

          {/* Right Top Bar Controls */}
          <div className="flex items-center gap-1 shrink-0">
            <button
              onClick={createNewChat}
              className="p-2 rounded-xl text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
              title="New chat"
              aria-label="New chat"
            >
              <SquarePen className="w-4 h-4" />
            </button>
            <button
              onClick={toggleTheme}
              className="p-2 rounded-xl text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
              title={theme === "dark" ? "Switch to Warm Paper" : "Switch to AMOLED Black"}
              aria-label="Toggle theme"
            >
              {theme === "dark" ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>

            {/* Chat Parameters Popover (outside-click close) */}
            <div className="relative" ref={paramsRef}>
              <button
                onClick={() => setParamsOpen((v) => !v)}
                className={`p-2 rounded-xl transition-colors ${
                  paramsOpen
                    ? "bg-accent-soft text-accent"
                    : "text-fg-2 hover:text-fg hover:bg-surface-2"
                }`}
                title="Generation parameters"
                aria-label="Generation parameters"
              >
                <SlidersHorizontal className="w-4 h-4" />
              </button>
              {paramsOpen && (
                <div className="absolute right-0 top-full mt-1.5 w-76 rounded-2xl bg-overlay border border-line-strong shadow-2xl p-3.5 z-50 space-y-3 text-xs">
                  <div className="flex items-center justify-between font-semibold text-fg">
                    <span>Chat Parameters</span>
                    <button
                      onClick={() => setParams(DEFAULT_PARAMS)}
                      className="text-[11px] font-normal text-accent hover:underline"
                    >
                      Reset
                    </button>
                  </div>
                  <div>
                    <label className="block text-fg-2 mb-1">System prompt</label>
                    <textarea
                      rows={3}
                      value={params.systemPrompt}
                      onChange={(e) => setParams((p) => ({ ...p, systemPrompt: e.target.value }))}
                      className="w-full rounded-xl bg-surface-1 border border-line p-2 text-xs text-fg focus:outline-none focus:border-accent resize-none"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2.5">
                    <div>
                      <label className="flex justify-between text-fg-2 mb-1">
                        <span>Temperature</span>
                        <span className="font-mono">{params.temperature.toFixed(2)}</span>
                      </label>
                      <input
                        type="range"
                        min="0"
                        max="1.5"
                        step="0.05"
                        value={params.temperature}
                        onChange={(e) => setParams((p) => ({ ...p, temperature: parseFloat(e.target.value) }))}
                        className="w-full accent-[var(--accent)]"
                      />
                    </div>
                    <div>
                      <label className="flex justify-between text-fg-2 mb-1">
                        <span>Max tokens</span>
                        <span className="font-mono">{params.maxTokens}</span>
                      </label>
                      <input
                        type="number"
                        min={128}
                        max={32768}
                        step={256}
                        value={params.maxTokens}
                        onChange={(e) => setParams((p) => ({ ...p, maxTokens: Number(e.target.value) || 2048 }))}
                        className="w-full rounded-lg bg-surface-1 border border-line px-2 py-1 text-xs font-mono text-fg"
                      />
                    </div>
                  </div>
                  <div className="flex items-center justify-between pt-1 border-t border-line">
                    <span className="text-fg-2">Thinking mode</span>
                    <div className="flex rounded-lg bg-surface-2 p-0.5">
                      {(["auto", "on", "off"] as const).map((m) => (
                        <button
                          key={m}
                          onClick={() => setParams((p) => ({ ...p, thinking: m }))}
                          className={`px-2 py-1 rounded-md text-[11px] capitalize ${
                            params.thinking === m ? "bg-accent text-on-accent font-medium" : "text-fg-2"
                          }`}
                        >
                          {m}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </header>

        {/* Thread Scroll Area */}
        <div
          ref={scrollRef}
          onScroll={handleScroll}
          className="flex-1 overflow-y-auto px-3 sm:px-6 py-4 relative"
        >
          <div className="max-w-3xl mx-auto">
            {messages.length === 0 ? (
              /* Empty State */
              <div className="py-10 sm:py-16 flex flex-col items-center text-center">
                <div className="w-12 h-12 rounded-2xl bg-accent-soft border border-accent/25 flex items-center justify-center text-accent mb-4">
                  <Sparkles className="w-6 h-6" />
                </div>
                <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-fg">
                  What shall we build?
                </h1>
                <p className="text-xs sm:text-sm text-fg-2 mt-1.5 max-w-md">
                  Running locally on your RedMagic 10 Pro · {activeModelDisplay.name}
                  {status?.last_timings?.gen_tps ? ` · ${status.last_timings.gen_tps.toFixed(1)} tok/s` : ""}
                </p>

                {/* Quick mode & NPU model shortcuts */}
                <div className="flex flex-wrap items-center justify-center gap-2 mt-4">
                  <button
                    onClick={() => {
                      setPickerTab("llm");
                      setPickerNpuOnly(false);
                      setModelPickerOpen(true);
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium bg-surface-1 border border-line hover:border-line-strong hover:bg-surface-2 text-fg-2 hover:text-fg transition-colors cursor-pointer"
                  >
                    <MessageSquare className="w-3.5 h-3.5 text-accent" />
                    <span>Text ({textModels.length} NPU)</span>
                  </button>
                  <button
                    onClick={() => {
                      setPickerTab("image");
                      setPickerNpuOnly(true);
                      setModelPickerOpen(true);
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold bg-emerald-500/10 border border-emerald-500/25 hover:bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 transition-colors cursor-pointer"
                  >
                    <ImageIcon className="w-3.5 h-3.5" />
                    <span>Image · {imageModels.filter((m) => getProcessorBadge(m).isNpu).length} Hexagon NPU</span>
                  </button>
                  <button
                    onClick={() => {
                      setPickerTab("video");
                      setPickerNpuOnly(true);
                      setModelPickerOpen(true);
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium bg-surface-1 border border-line hover:border-line-strong hover:bg-surface-2 text-fg-2 hover:text-fg transition-colors cursor-pointer"
                  >
                    <Film className="w-3.5 h-3.5 text-info" />
                    <span>Video · {videoModels.filter((m) => getProcessorBadge(m).isNpu).length} NPU</span>
                  </button>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full max-w-xl mt-7 text-left">
                  {[
                    {
                      icon: FileText,
                      title: "Generate a PDF or DOCX report",
                      prompt: "Create a structured launch plan for a local-first AI mobile app with milestones and a table.",
                      fmt: "pdf",
                    },
                    {
                      icon: Globe,
                      title: "Search the live web",
                      prompt: "Search the web for the latest Snapdragon 8 Elite AI benchmarks and summarize key takeaways.",
                      web: true,
                    },
                    {
                      icon: Bot,
                      title: "Run DeepSeek Harness agent",
                      prompt: "Check the available disk space and list the files inside /sdcard/Download/ai/generated",
                      agent: true,
                    },
                    {
                      icon: FileSpreadsheet,
                      title: "Export structured JSON / CSV",
                      prompt: "Create a comparison table of 5 local GGUF quantizations (Q4_0, Q4_K_M, Q5_K_M, Q8_0, IQ3_M) with RAM and quality.",
                      fmt: "xlsx",
                    },
                  ].map((card, i) => {
                    const Icon = card.icon;
                    return (
                      <button
                        key={i}
                        onClick={() => {
                          if (card.web) setWebSearchOn(true);
                          if (card.agent) setAgentModeOn(true);
                          if (card.fmt) setTargetFileFormat(card.fmt);
                          setInput(card.prompt);
                          textareaRef.current?.focus();
                        }}
                        className="p-3.5 rounded-2xl bg-surface-1 hover:bg-surface-2 border border-line text-left transition-colors group"
                      >
                        <div className="flex items-center gap-2 text-xs font-medium text-fg mb-1">
                          <Icon className="w-4 h-4 text-accent" />
                          <span>{card.title}</span>
                        </div>
                        <p className="text-[11px] text-fg-3 line-clamp-2">{card.prompt}</p>
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : (
              /* Messages List */
              <div className="space-y-6 pb-6">
                {messages.map((m, idx) => {
                  const isUser = m.role === "user";
                  const thinkOpen = Boolean(expandedThinking[m.id]);
                  const agentOpen = expandedAgent[m.id] ?? true;
                  const sourcesOpen = Boolean(expandedSources[m.id]);

                  if (isUser) {
                    return (
                      <div key={m.id} className="flex justify-end">
                        <div className="max-w-[85%] sm:max-w-[76%] rounded-2xl rounded-br-md bg-surface-2 border border-line px-4 py-2.5 text-sm text-fg">
                          {m.attachments && m.attachments.length > 0 && (
                            <div className="flex flex-wrap gap-2 mb-2">
                              {m.attachments.map((a) =>
                                a.kind === "image" && (a.thumb || a.dataUrl) ? (
                                  <img
                                    key={a.id}
                                    src={a.thumb || a.dataUrl}
                                    alt={a.name}
                                    className="w-24 h-24 object-cover rounded-xl border border-line"
                                  />
                                ) : (
                                  <span
                                    key={a.id}
                                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-surface-3 text-xs text-fg-2"
                                  >
                                    <Paperclip className="w-3 h-3" />
                                    <span className="truncate max-w-[160px]">{a.name}</span>
                                  </span>
                                )
                              )}
                            </div>
                          )}
                          <div className="whitespace-pre-wrap break-words leading-relaxed">{m.content}</div>
                        </div>
                      </div>
                    );
                  }

                  return (
                    <div key={m.id} className="group space-y-2.5">
                      {/* Collapsed Thinking Block (collapsed by default!) */}
                      {m.reasoning && (
                        <div className="rounded-xl border border-line bg-surface-1/70 overflow-hidden">
                          <button
                            onClick={() =>
                              setExpandedThinking((prev) => ({ ...prev, [m.id]: !prev[m.id] }))
                            }
                            className="w-full px-3 py-2 flex items-center gap-2 text-xs text-fg-2 hover:text-fg transition-colors"
                          >
                            <Brain className="w-3.5 h-3.5 text-accent shrink-0" />
                            <span className="font-medium">
                              Thought{m.thinkingMs ? ` for ${(m.thinkingMs / 1000).toFixed(1)}s` : ""}
                            </span>
                            {thinkOpen ? (
                              <ChevronDown className="w-3.5 h-3.5 ml-auto text-fg-3" />
                            ) : (
                              <ChevronRight className="w-3.5 h-3.5 ml-auto text-fg-3" />
                            )}
                          </button>
                          {thinkOpen && (
                            <div className="px-3.5 pb-3 pt-1 text-xs text-fg-2 whitespace-pre-wrap border-t border-line font-mono leading-relaxed max-h-72 overflow-y-auto">
                              {m.reasoning}
                            </div>
                          )}
                        </div>
                      )}

                      {/* Web Search Sources */}
                      {m.webSources && m.webSources.length > 0 && (
                        <div className="rounded-xl border border-line bg-surface-1/70 overflow-hidden">
                          <button
                            onClick={() =>
                              setExpandedSources((prev) => ({ ...prev, [m.id]: !prev[m.id] }))
                            }
                            className="w-full px-3 py-2 flex items-center gap-2 text-xs text-fg-2 hover:text-fg"
                          >
                            <Globe className="w-3.5 h-3.5 text-info shrink-0" />
                            <span className="font-medium">
                              Searched {m.webSources.length} web sources
                            </span>
                            {sourcesOpen ? (
                              <ChevronDown className="w-3.5 h-3.5 ml-auto text-fg-3" />
                            ) : (
                              <ChevronRight className="w-3.5 h-3.5 ml-auto text-fg-3" />
                            )}
                          </button>
                          {sourcesOpen && (
                            <div className="px-3 pb-2.5 pt-1 border-t border-line space-y-1.5">
                              {m.webSources.map((src, sIdx) => (
                                <a
                                  key={sIdx}
                                  href={src.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="flex items-start gap-2 p-2 rounded-lg hover:bg-surface-2 transition-colors text-xs"
                                >
                                  <span className="font-mono text-[10px] text-accent mt-0.5">[{sIdx + 1}]</span>
                                  <div className="min-w-0 flex-1">
                                    <div className="font-medium text-fg truncate">{src.title}</div>
                                    <div className="text-[11px] text-fg-3 truncate">{src.url}</div>
                                  </div>
                                  <ExternalLink className="w-3 h-3 text-fg-3 shrink-0 mt-0.5" />
                                </a>
                              ))}
                            </div>
                          )}
                        </div>
                      )}

                      {/* DeepSeek Harness Agent Tool Steps */}
                      {m.agentSteps && m.agentSteps.length > 0 && (
                        <div className="rounded-xl border border-accent/25 bg-surface-1 overflow-hidden">
                          <button
                            onClick={() =>
                              setExpandedAgent((prev) => ({ ...prev, [m.id]: !agentOpen }))
                            }
                            className="w-full px-3 py-2 flex items-center gap-2 text-xs text-fg-2 hover:text-fg"
                          >
                            <Bot className="w-3.5 h-3.5 text-accent shrink-0" />
                            <span className="font-medium">
                              DeepSeek Harness · {m.agentSteps.length} step{m.agentSteps.length > 1 ? "s" : ""}
                            </span>
                            {agentOpen ? (
                              <ChevronDown className="w-3.5 h-3.5 ml-auto text-fg-3" />
                            ) : (
                              <ChevronRight className="w-3.5 h-3.5 ml-auto text-fg-3" />
                            )}
                          </button>
                          {agentOpen && (
                            <div className="px-3 pb-2.5 pt-1 border-t border-line space-y-1.5 max-h-64 overflow-y-auto">
                              {m.agentSteps.map((step) => (
                                <div
                                  key={step.id}
                                  className="p-2 rounded-lg bg-surface-2/60 border border-line text-xs"
                                >
                                  <div className="flex items-center gap-1.5 font-mono text-[11px]">
                                    <Wrench className="w-3 h-3 text-accent shrink-0" />
                                    <span className="font-medium text-fg">{step.name}</span>
                                    <span
                                      className={`ml-auto text-[10px] ${
                                        step.status === "error"
                                          ? "text-danger"
                                          : step.status === "done"
                                          ? "text-success"
                                          : "text-warning"
                                      }`}
                                    >
                                      {step.status}
                                    </span>
                                  </div>
                                  {step.input && (
                                    <pre className="mt-1 text-[10px] text-fg-2 overflow-x-auto whitespace-pre-wrap">
                                      {step.input.slice(0, 400)}
                                    </pre>
                                  )}
                                  {step.output && (
                                    <pre className="mt-1 text-[10px] text-fg-3 overflow-x-auto whitespace-pre-wrap">
                                      {step.output.slice(0, 500)}
                                    </pre>
                                  )}
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}

                      {/* Generated Image Card */}
                      {m.generatedImage && (
                        <div className="rounded-2xl border border-line bg-surface-1 overflow-hidden max-w-md">
                          <img
                            src={m.generatedImage.url}
                            alt={m.generatedImage.filename}
                            className="w-full h-auto block bg-surface-2"
                          />
                          <div className="p-3 flex items-center justify-between gap-2 text-xs border-t border-line">
                            <div className="min-w-0">
                              <div className="font-medium text-fg truncate">
                                {m.generatedImage.modelName || "Generated Image"}
                              </div>
                              <div className="text-[11px] font-mono text-fg-3">
                                {m.generatedImage.width}×{m.generatedImage.height} · {m.generatedImage.steps} steps · {m.generatedImage.generationTimeS}s
                              </div>
                            </div>
                            <div className="flex items-center gap-1 shrink-0">
                              <button
                                onClick={async () => {
                                  const fullUrl = window.location.origin + m.generatedImage!.url;
                                  if (await copyToClipboard(fullUrl)) toast("Image URL copied", "success");
                                }}
                                className="px-2.5 py-1.5 rounded-lg bg-surface-2 hover:bg-surface-3 text-fg-2 hover:text-fg flex items-center gap-1"
                              >
                                <Copy className="w-3.5 h-3.5" />
                                <span>Copy</span>
                              </button>
                              <a
                                href={`${m.generatedImage.url}?download=1`}
                                download={m.generatedImage.filename}
                                className="px-2.5 py-1.5 rounded-lg bg-accent text-on-accent font-medium flex items-center gap-1"
                              >
                                <Download className="w-3.5 h-3.5" />
                                <span>Download</span>
                              </a>
                            </div>
                          </div>
                        </div>
                      )}

                      {/* Image Job Progress (ChatGPT-style card) */}
                      {m.imageJob && !m.generatedImage && (
                        <MediaProgressCard
                          kind="image"
                          status={m.imageJob.status}
                          step={m.imageJob.progress?.step}
                          steps={m.imageJob.progress?.steps}
                          startedAt={m.imageJob.startedAt}
                          aspect={1}
                        />
                      )}

                      {/* Video Job Progress */}
                      {m.videoJob && !m.generatedVideo && (
                        <MediaProgressCard
                          kind="video"
                          status={m.videoJob.status}
                          step={m.videoJob.progress?.step}
                          steps={m.videoJob.progress?.steps}
                          startedAt={m.ts ? m.ts / 1000 : null}
                          aspect={16 / 9}
                        />
                      )}
                      {/* Generated Video Card */}
                      {m.generatedVideo && (
                        <div className="rounded-2xl overflow-hidden border border-line bg-surface-1 max-w-lg shadow-sm">
                          {m.generatedVideo.url && m.generatedVideo.url.endsWith(".mp4") ? (
                            <video
                              src={m.generatedVideo.url}
                              poster={m.generatedVideo.poster}
                              controls
                              loop
                              playsInline
                              className="w-full h-auto block bg-black"
                            />
                          ) : m.generatedVideo.poster ? (
                            <img
                              src={m.generatedVideo.poster}
                              alt="Video poster"
                              className="w-full h-auto block bg-surface-2"
                            />
                          ) : null}
                          <div className="px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs border-t border-line">
                            <div className="text-fg-3 font-mono text-[11px] truncate">
                              {m.generatedVideo.width}×{m.generatedVideo.height} · {m.generatedVideo.frames}f @ {m.generatedVideo.fps}fps · {m.generatedVideo.generationTimeS}s · {m.generatedVideo.backend}
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              {m.generatedVideo.downloadUrl && (
                                <a
                                  href={m.generatedVideo.downloadUrl}
                                  download={m.generatedVideo.filename}
                                  className="px-2.5 py-1.5 rounded-lg bg-accent text-on-accent font-medium flex items-center gap-1"
                                >
                                  <Download className="w-3.5 h-3.5" />
                                  <span>MP4</span>
                                </a>
                              )}
                              {m.generatedVideo.aviDownloadUrl && (
                                <a
                                  href={m.generatedVideo.aviDownloadUrl}
                                  download
                                  className="px-2.5 py-1.5 rounded-lg bg-surface-2 hover:bg-surface-3 text-fg-2 hover:text-fg flex items-center gap-1"
                                >
                                  <Download className="w-3.5 h-3.5" />
                                  <span>AVI</span>
                                </a>
                              )}
                            </div>
                          </div>
                        </div>
                      )}

                      {/* Assistant Markdown Content */}
                      {m.content && !(m.generatedImage && /^Generated with \*\*/.test(m.content)) && !(m.generatedVideo && /^(Generated video|Generated with \*\*)/.test(m.content)) ? (
                        <div className="md-body">
                          <ReactMarkdown
                            remarkPlugins={[remarkGfm]}
                            components={{
                              code: ({ className, children }) => (
                                <CodeBlock className={className}>{children}</CodeBlock>
                              ),
                            }}
                          >
                            {m.content}
                          </ReactMarkdown>
                        </div>
                      ) : sending && idx === messages.length - 1 ? (
                        <div className="flex items-center gap-2 text-xs text-fg-3 py-1">
                          <Loader2 className="w-3.5 h-3.5 animate-spin text-accent" />
                          <span>{statusBanner || "Generating…"}</span>
                        </div>
                      ) : null}

                      {/* Generated File Download Cards */}
                      {m.generatedFiles && m.generatedFiles.length > 0 && (
                        <div className="space-y-2 pt-1">
                          {m.generatedFiles.map((gf) => (
                            <div
                              key={gf.filename}
                              className="p-3 rounded-2xl bg-surface-1 border border-line-strong flex flex-wrap items-center gap-3"
                            >
                              <div className="w-10 h-10 rounded-xl bg-accent-soft text-accent font-mono text-xs font-bold flex items-center justify-center uppercase shrink-0">
                                {gf.format}
                              </div>
                              <div className="flex-1 min-w-[160px]">
                                <div className="text-xs font-semibold text-fg truncate">{gf.filename}</div>
                                <div className="text-[11px] text-fg-3 font-mono truncate">
                                  {formatBytes(gf.size)} · {gf.path}
                                </div>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                <a
                                  href={gf.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="px-2.5 py-1.5 rounded-xl bg-surface-2 hover:bg-surface-3 text-xs text-fg-2 hover:text-fg flex items-center gap-1"
                                >
                                  <ExternalLink className="w-3.5 h-3.5" />
                                  <span>Open</span>
                                </a>
                                <button
                                  type="button"
                                  onClick={() => triggerFileDownload(gf.download_url, gf.filename)}
                                  className="px-3 py-1.5 rounded-xl bg-accent hover:bg-accent-hover text-on-accent text-xs font-medium flex items-center gap-1.5 shadow-sm"
                                >
                                  <Download className="w-3.5 h-3.5" />
                                  <span>Download</span>
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Assistant Message Actions Bar */}
                      {m.content && !(m.generatedImage && /^Generated with \*\*/.test(m.content)) && !(m.generatedVideo && /^Generated video|^Generated with \*\*/.test(m.content)) && !(sending && idx === messages.length - 1) && (
                        <div className="flex flex-wrap items-center gap-1 pt-0.5 text-[11px] text-fg-3">
                          <button
                            onClick={async () => {
                              if (await copyToClipboard(m.content)) {
                                setCopiedId(m.id);
                                setTimeout(() => setCopiedId(null), 1500);
                              }
                            }}
                            className="px-2 py-1 rounded-lg hover:bg-surface-2 hover:text-fg flex items-center gap-1 transition-colors"
                          >
                            {copiedId === m.id ? (
                              <Check className="w-3.5 h-3.5 text-success" />
                            ) : (
                              <Copy className="w-3.5 h-3.5" />
                            )}
                            <span>{copiedId === m.id ? "Copied" : "Copy"}</span>
                          </button>

                          {/* Export reply as downloadable file */}
                          <div className="relative" ref={exportMsgId === m.id ? exportMenuRef : undefined}>
                            <button
                              onClick={() => setExportMsgId((cur) => (cur === m.id ? null : m.id))}
                              className="px-2 py-1 rounded-lg hover:bg-surface-2 hover:text-fg flex items-center gap-1 transition-colors"
                            >
                              <Download className="w-3.5 h-3.5" />
                              <span>Export file</span>
                            </button>
                            {exportMsgId === m.id && (
                              <div className="absolute left-0 bottom-full mb-1 w-44 rounded-xl bg-overlay border border-line-strong shadow-xl p-1 z-40">
                                {FILE_FORMATS.map((fmt) => (
                                  <button
                                    key={fmt.id}
                                    onClick={async () => {
                                      setExportMsgId(null);
                                      const gf = await generateAndAttachFile(
                                        fmt.id,
                                        activeSession?.title || "NX-AI Export",
                                        m.content,
                                        m.id
                                      );
                                      if (gf) triggerFileDownload(gf.download_url, gf.filename);
                                    }}
                                    className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-surface-2 text-xs text-fg flex items-center justify-between"
                                  >
                                    <span>{fmt.label}</span>
                                    <span className="font-mono text-[10px] text-accent">{fmt.short}</span>
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>

                          <button
                            onClick={() => {
                              const prevUser = [...messages.slice(0, idx)].reverse().find((x) => x.role === "user");
                              if (prevUser) {
                                sendMessage(prevUser.content, messages.slice(0, idx - 1));
                              }
                            }}
                            className="px-2 py-1 rounded-lg hover:bg-surface-2 hover:text-fg flex items-center gap-1 transition-colors"
                          >
                            <RefreshCw className="w-3.5 h-3.5" />
                            <span>Retry</span>
                          </button>

                          {m.metrics && (m.metrics.tps || m.metrics.durationS) && (
                            <span className="ml-auto font-mono text-[10px] text-fg-3 tabular-nums">
                              {m.metrics.tps ? `${m.metrics.tps} tok/s` : ""}
                              {m.metrics.tps && m.metrics.durationS ? " · " : ""}
                              {m.metrics.durationS ? `${m.metrics.durationS}s` : ""}
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Floating Scroll-to-Bottom Button */}
          {showScrollBtn && (
            <button
              onClick={() => scrollToBottom(true)}
              className="fixed bottom-32 right-5 z-20 p-2.5 rounded-full bg-overlay border border-line-strong text-fg shadow-lg hover:bg-surface-2 transition-colors"
              aria-label="Jump to latest"
            >
              <ArrowDown className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Thumb-Zone Composer */}
        <div
          className="px-3 sm:px-6 pb-3 pt-2 bg-canvas shrink-0"
          style={{ paddingBottom: "max(0.75rem, env(safe-area-inset-bottom))" }}
        >
          <div className="max-w-3xl mx-auto">

            {/* Pending attachments & target file format chips */}
            {(attachments.length > 0 || targetFileFormat) && (
              <div className="flex flex-wrap items-center gap-2 mb-2">
                {targetFileFormat && (
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-accent-soft border border-accent/30 text-accent text-xs font-medium">
                    <FileText className="w-3.5 h-3.5" />
                    <span>Output: {targetFileFormat.toUpperCase()}</span>
                    <button
                      onClick={() => setTargetFileFormat(null)}
                      className="hover:text-fg"
                      aria-label="Clear file format"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </span>
                )}
                {attachments.map((a) => (
                  <div
                    key={a.id}
                    className="relative group inline-flex items-center gap-1.5 px-2 py-1 rounded-xl bg-surface-1 border border-line text-xs"
                  >
                    {a.kind === "image" && (a.thumb || a.dataUrl) ? (
                      <img
                        src={a.thumb || a.dataUrl}
                        alt={a.name}
                        className="w-8 h-8 object-cover rounded-lg"
                      />
                    ) : (
                      <Paperclip className="w-3.5 h-3.5 text-fg-3" />
                    )}
                    <span className="max-w-[120px] truncate text-fg-2">{a.name}</span>
                    <button
                      onClick={() => setAttachments((prev) => prev.filter((x) => x.id !== a.id))}
                      className="p-0.5 rounded-full hover:bg-surface-2 text-fg-3 hover:text-fg"
                      aria-label="Remove attachment"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            {/* Compact Video Options Bar when a Video Model is Selected */}
            {isVideoModel && (
              <div className="mb-2 px-3 py-2 rounded-xl bg-surface-1 border border-line flex flex-wrap items-center gap-2 text-xs">
                <span className="font-medium text-accent flex items-center gap-1">
                  <Film className="w-3.5 h-3.5" /> Video
                </span>
                <select
                  value={videoOpts.preset}
                  onChange={(e) => setVideoOpts((o) => ({ ...o, preset: e.target.value }))}
                  className="px-2 py-1 rounded-lg bg-surface-2 border border-line text-fg text-xs"
                  aria-label="Video resolution"
                >
                  <option value="256x256">256×256 (fast test)</option>
                  <option value="480x320">480×320 (medium)</option>
                  <option value="832x480">832×480 (HD)</option>
                  {!["256x256", "480x320", "832x480"].includes(videoOpts.preset) && (
                    <option value={videoOpts.preset}>{videoOpts.preset.replace("x", "×")} (saved)</option>
                  )}
                </select>
                <select
                  value={videoOpts.frames}
                  onChange={(e) => setVideoOpts((o) => ({ ...o, frames: Number(e.target.value) }))}
                  className="px-2 py-1 rounded-lg bg-surface-2 border border-line text-fg text-xs"
                  aria-label="Video frames"
                >
                  <option value={5}>5 frames</option>
                  <option value={17}>17 frames</option>
                  <option value={33}>33 frames</option>
                  <option value={49}>49 frames</option>
                  {![5, 17, 33, 49].includes(videoOpts.frames) && <option value={videoOpts.frames}>{videoOpts.frames} frames (saved)</option>}
                </select>
                <select
                  value={videoOpts.steps}
                  onChange={(e) => setVideoOpts((o) => ({ ...o, steps: Number(e.target.value) }))}
                  className="px-2 py-1 rounded-lg bg-surface-2 border border-line text-fg text-xs"
                  aria-label="Video steps"
                >
                  <option value={4}>4 steps</option>
                  <option value={8}>8 steps</option>
                  <option value={16}>16 steps</option>
                  <option value={20}>20 steps</option>
                  {![4, 8, 16, 20].includes(videoOpts.steps) && <option value={videoOpts.steps}>{videoOpts.steps} steps (saved)</option>}
                </select>
                <select
                  value={videoOpts.backend}
                  onChange={(e) => setVideoOpts((o) => ({ ...o, backend: e.target.value as "cpu" | "auto" | "vulkan" }))}
                  className="px-2 py-1 rounded-lg bg-surface-2 border border-line text-fg text-xs"
                  aria-label="Video backend"
                >
                  <option value="cpu">CPU (stable)</option>
                  <option value="auto">Auto</option>
                  <option value="vulkan">Vulkan</option>
                </select>
                {activeModelObj?.needs_image && (
                  <span className="text-[11px] text-info">Attach a start image</span>
                )}
              </div>
            )}

            {/* Composer Box */}
            <div className="rounded-2xl bg-surface-1 border border-line-strong focus-within:border-accent/70 transition-colors shadow-sm">
              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onPaste={handlePaste}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    sendMessage();
                  }
                }}
                placeholder={
                  isVideoModel
                    ? `Describe a video for ${activeModelDisplay.name}${activeModelObj?.needs_image ? " (attach a start image)" : ""}…`
                    : isImageModel
                    ? `Describe an image for ${activeModelDisplay.name} (or attach a reference photo)…`
                    : agentModeOn
                    ? "Give DeepSeek Harness (dsh) a task to execute on your phone…"
                    : targetFileFormat
                    ? `Describe the ${targetFileFormat.toUpperCase()} file you want to generate…`
                    : "Message NX·AI…"
                }
                className="w-full bg-transparent px-4 pt-3 pb-1.5 text-sm text-fg placeholder:text-fg-3 focus:outline-none resize-none max-h-44"
              />

              {/* Bottom Thumb-Zone Toolbar */}
              <div className="px-2.5 pb-2 pt-1 flex items-center justify-between gap-1.5">
                <div className="flex items-center gap-1 flex-wrap">
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept={ATTACH_ACCEPT}
                    className="hidden"
                    onChange={(e) => {
                      if (e.target.files) handleFilesSelected(e.target.files);
                      e.target.value = "";
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="h-9 w-9 rounded-xl flex items-center justify-center text-fg-2 hover:text-fg hover:bg-surface-2 transition-colors"
                    title="Attach image or file (Vision enabled for all text models)"
                    aria-label="Attach file"
                  >
                    <Plus className="w-4 h-4" />
                  </button>

                  {/* File Format Generator Menu */}
                  <div className="relative" ref={fileMenuRef}>
                    <button
                      type="button"
                      onClick={() => setFileMenuOpen((v) => !v)}
                      className={`h-9 px-2.5 rounded-xl flex items-center gap-1.5 text-xs font-medium transition-colors ${
                        targetFileFormat || fileMenuOpen
                          ? "bg-accent-soft text-accent"
                          : "text-fg-2 hover:text-fg hover:bg-surface-2"
                      }`}
                      title="Generate downloadable file (DOCX, PDF, Plan, MD, HTML, CSV, JSON, XLSX)"
                    >
                      <FileText className="w-4 h-4" />
                      <span className="hidden sm:inline">{targetFileFormat ? targetFileFormat.toUpperCase() : "File"}</span>
                    </button>
                    {fileMenuOpen && (
                      <div className="absolute left-0 bottom-full mb-2 w-60 rounded-2xl bg-overlay border border-line-strong shadow-2xl p-1.5 z-50">
                        <div className="px-2.5 py-1 text-[11px] font-semibold text-fg-3">
                          Generate Downloadable File
                        </div>
                        {FILE_FORMATS.map((fmt) => (
                          <button
                            key={fmt.id}
                            type="button"
                            onClick={() => {
                              setTargetFileFormat(fmt.id);
                              setFileMenuOpen(false);
                              textareaRef.current?.focus();
                            }}
                            className="w-full text-left px-2.5 py-1.5 rounded-xl hover:bg-surface-2 flex items-center justify-between gap-2 text-xs"
                          >
                            <div>
                              <div className="font-medium text-fg">{fmt.label}</div>
                              <div className="text-[10px] text-fg-3">{fmt.desc}</div>
                            </div>
                            <span className="px-1.5 py-0.5 rounded bg-surface-2 font-mono text-[10px] text-accent">
                              {fmt.short}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Thinking Toggle */}
                  {!isImageModel && (
                    <button
                      type="button"
                      onClick={() =>
                        setParams((p) => ({
                          ...p,
                          thinking: p.thinking === "off" ? "on" : p.thinking === "on" ? "auto" : "off",
                        }))
                      }
                      className={`h-9 px-2.5 rounded-xl flex items-center gap-1.5 text-xs font-medium transition-colors ${
                        params.thinking === "on"
                          ? "bg-accent-soft text-accent"
                          : params.thinking === "off"
                          ? "text-fg-3 hover:bg-surface-2"
                          : "text-fg-2 hover:text-fg hover:bg-surface-2"
                      }`}
                      title={`Thinking: ${params.thinking}`}
                    >
                      <Brain className="w-4 h-4" />
                      <span className="hidden md:inline capitalize">{params.thinking}</span>
                    </button>
                  )}

                  {/* Web Search Toggle */}
                  {!isImageModel && (
                    <button
                      type="button"
                      onClick={() => {
                        setWebSearchOn((v) => !v);
                        if (!webSearchOn) setAgentModeOn(false);
                      }}
                      className={`h-9 px-2.5 rounded-xl flex items-center gap-1.5 text-xs font-medium transition-colors ${
                        webSearchOn
                          ? "bg-info/15 text-info border border-info/30"
                          : "text-fg-2 hover:text-fg hover:bg-surface-2"
                      }`}
                      title="Toggle live Web Search & page fetch"
                    >
                      <Globe className="w-4 h-4" />
                      <span className="hidden sm:inline">Web</span>
                    </button>
                  )}

                  {/* Agent / DeepSeek Harness Toggle */}
                  {!isImageModel && (
                    <button
                      type="button"
                      disabled={!dshAvailable}
                      onClick={() => {
                        setAgentModeOn((v) => !v);
                        if (!agentModeOn) setWebSearchOn(false);
                      }}
                      className={`h-9 px-2.5 rounded-xl flex items-center gap-1.5 text-xs font-medium transition-colors ${
                        agentModeOn
                          ? "bg-accent-soft text-accent border border-accent/35"
                          : dshAvailable
                          ? "text-fg-2 hover:text-fg hover:bg-surface-2"
                          : "opacity-45 cursor-not-allowed text-fg-3"
                      }`}
                      title="Toggle DeepSeek Harness (dsh) Agent mode"
                    >
                      <Bot className="w-4 h-4" />
                      <span className="hidden sm:inline">Agent</span>
                    </button>
                  )}
                </div>

                {/* Send / Stop Button */}
                {sending ? (
                  <button
                    type="button"
                    onClick={stopGeneration}
                    className="h-9 w-9 rounded-xl bg-danger text-white flex items-center justify-center shrink-0 hover:opacity-90 transition-opacity"
                    title="Stop generation"
                    aria-label="Stop generation"
                  >
                    <Square className="w-3.5 h-3.5 fill-current" />
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => sendMessage()}
                    disabled={!input.trim() && attachments.length === 0}
                    className="h-9 w-9 rounded-xl bg-accent hover:bg-accent-hover disabled:opacity-35 disabled:hover:bg-accent text-on-accent flex items-center justify-center shrink-0 transition-colors shadow-sm"
                    title="Send message"
                    aria-label="Send message"
                  >
                    <ArrowUp className="w-4 h-4" strokeWidth={2.25} />
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
