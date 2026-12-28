export function formatBytes(bytes: number | null | undefined, decimals = 1): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes === 0) return "0 B";
  const k = 1024;
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(k)));
  const val = bytes / Math.pow(k, i);
  return `${val.toFixed(i >= 2 ? decimals : 0)} ${units[i]}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "—";
  const s = Math.floor(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${s % 60}s`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ${m % 60}m`;
  const d = Math.floor(h / 24);
  return `${d}d ${h % 24}h`;
}

export function formatCtx(ctx: string | number | null | undefined): string {
  const n = Number(ctx);
  if (!n || !Number.isFinite(n)) return "—";
  if (n >= 1024 && n % 1024 === 0) return `${n / 1024}K`;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}K`;
  return String(n);
}

export function formatNumber(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return n.toLocaleString();
}

export function shortModelName(id: string | null | undefined): string {
  if (!id) return "None";
  return id.replace(/\.i1-.*$/i, "").replace(/-(Q|IQ)\d.*$/i, "");
}

export function relativeTime(tsMs: number): string {
  const diff = Math.max(0, Math.floor((Date.now() - tsMs) / 1000));
  if (diff < 5) return "just now";
  if (diff < 60) return `${diff}s ago`;
  const m = Math.floor(diff / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fallback below
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export type ProcessorKind = "npu" | "gpu" | "cpu_gpu" | "cpu";

export interface ProcessorBadgeInfo {
  label: "NPU" | "GPU" | "CPU / GPU" | "CPU";
  kind: ProcessorKind;
  isNpu: boolean;
  fullDevice: string;
  pillClass: string;
}

export function getProcessorBadge(
  m: { id?: string; type?: string; device?: string | null; defaults?: Record<string, unknown> } | null | undefined
): ProcessorBadgeInfo {
  const dev = String(m?.device || "").trim();
  const backend = String(m?.defaults?.backend || "").toLowerCase();
  const id = String(m?.id || "").toLowerCase();
  const isNpu =
    backend === "npu" ||
    id.endsWith("-npu") ||
    /htp|npu|hexagon/i.test(dev) ||
    ((!m?.type || m.type === "llm") && !/cpu|vulkan|gpu/i.test(dev));

  if (isNpu) {
    return {
      label: "NPU",
      kind: "npu",
      isNpu: true,
      fullDevice: dev || "Hexagon NPU (HTP v79)",
      pillClass:
        "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25",
    };
  }
  const hasCpu = /cpu|oryon/i.test(dev);
  const hasGpu = /vulkan|adreno|gpu/i.test(dev);
  if (hasCpu && hasGpu) {
    return {
      label: "CPU / GPU",
      kind: "cpu_gpu",
      isNpu: false,
      fullDevice: dev || "CPU (Oryon) / Vulkan",
      pillClass:
        "bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/25",
    };
  }
  if (hasGpu) {
    return {
      label: "GPU",
      kind: "gpu",
      isNpu: false,
      fullDevice: dev || "Vulkan (Adreno 830)",
      pillClass:
        "bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/25",
    };
  }
  return {
    label: "CPU",
    kind: "cpu",
    isNpu: false,
    fullDevice: dev || "CPU (Oryon)",
    pillClass: "bg-surface-2 text-fg-2 border border-line",
  };
}

export interface ModelDisplayInfo {
  name: string;
  paramSize: string | null;
  uncensored: boolean;
  quant: string | null;
  isImage: boolean;
  isVideo: boolean;
}

export function formatModelDisplay(
  input:
    | { id: string; name?: string; filename?: string; type?: string; param_size?: string | null; uncensored?: boolean; quant?: string }
    | string
    | null
    | undefined
): ModelDisplayInfo {
  if (!input) return { name: "Select model", paramSize: null, uncensored: false, quant: null, isImage: false, isVideo: false };
  const obj = typeof input === "string" ? { id: input } : input;
  const raw = obj.filename || obj.id || "";
  const lower = (obj.id + " " + raw + " " + (obj.name || "")).toLowerCase();
  const isImage = obj.type === "image" || obj.id.startsWith("img:");
  const isVideo = obj.type === "video" || obj.id.startsWith("vid:");

  const uncensored =
    Boolean(obj.uncensored) ||
    /uncensored|uncnr|heretic|abliterated|nsfw|\bchroma\b/i.test(lower);

  const qMatch = raw.match(/(IQ\d+_[A-Z0-9]+|Q\d+_[A-Z0-9_]+|FP8)/i);
  const quant = obj.quant && obj.quant !== "GGUF" ? obj.quant : qMatch ? qMatch[1].toUpperCase() : null;

  let paramSize: string | null = obj.param_size || null;
  if (!paramSize) {
    const hay = [obj.id, obj.filename, obj.name].filter(Boolean).join(" ");
    const pMatch = hay.match(/(?:^|[^a-z0-9])(E\d+(?:\.\d+)?B|\d+(?:\.\d+)?[BM])(?=$|[^a-z0-9])/i);
    if (pMatch) {
      paramSize = pMatch[1].toUpperCase();
    } else if (/z[-_. ]*image/i.test(lower)) {
      paramSize = "6B";
    } else if (/flux.*klein/i.test(lower)) {
      paramSize = "4B";
    } else if (/flux.*kontext/i.test(lower)) {
      paramSize = "12B";
    } else if (/chroma/i.test(lower)) {
      paramSize = "8.9B";
    } else if (/sdxl/i.test(lower)) {
      paramSize = "3.5B";
    }
  }

  if ((isImage || isVideo) && obj.name) {
    return { name: obj.name, paramSize, uncensored, quant, isImage, isVideo };
  }

  // Crisp short display names for known local models
  let name = obj.name || "";
  if (!name) {
    if (/deepseek[-_. ]*v4/i.test(lower)) {
      name = "DeepSeek V4 Pro";
    } else if (/defiant[-_. ]*fable/i.test(lower)) {
      name = /tools/i.test(lower) ? "Defiant Fable Tools" : "Defiant Fable";
    } else if (/cold[-_. ]*fusion|fable.*coder|qwen3\.8/i.test(lower)) {
      name = "Fable Coder";
    } else if (/gemma[-_. ]*4/i.test(lower)) {
      name = "Gemma 4";
    } else if (/qwen[-_. ]*3\.5/i.test(lower)) {
      name = "Qwen 3.5";
    } else if (/qwen[-_. ]*3/i.test(lower)) {
      name = "Qwen 3";
    } else if (/flux.*klein/i.test(lower)) {
      name = "FLUX.2 Klein 4B";
    } else if (/flux.*kontext/i.test(lower)) {
      name = "FLUX.1 Kontext";
    } else if (/z[-_. ]*image/i.test(lower)) {
      name = "Z-Image Turbo";
    } else if (/chroma/i.test(lower)) {
      name = "Chroma";
    } else if (/sdxl.*lightning/i.test(lower)) {
      name = "SDXL Lightning";
    } else {
      name = obj.id
        .replace(/\.gguf$/i, "")
        .replace(/\.i1-.*$/i, "")
        .replace(/-(Q|IQ)\d.*$/i, "")
        .replace(/[-_]+/g, " ")
        .trim();
      if (name.length > 24) name = name.slice(0, 23).trim() + "…";
    }
  }

  return { name, paramSize, uncensored, quant, isImage, isVideo };
}
