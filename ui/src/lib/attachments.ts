import type { ChatAttachment } from "./types";

export const ATTACH_ACCEPT =
  "image/*,audio/*,video/*,.txt,.md,.markdown,.json,.jsonl,.csv,.tsv,.py,.js,.mjs,.cjs,.ts,.tsx,.jsx,.html,.htm,.css,.scss,.xml,.yaml,.yml,.toml,.ini,.cfg,.log,.sh,.bash,.c,.h,.cpp,.hpp,.cc,.java,.kt,.kts,.dart,.go,.rs,.rb,.php,.swift,.sql,.pdf,.docx";

const TEXT_EXT = new Set([
  "txt", "md", "markdown", "json", "jsonl", "csv", "tsv", "py", "js", "mjs", "cjs", "ts", "tsx", "jsx",
  "html", "htm", "css", "scss", "xml", "yaml", "yml", "toml", "ini", "cfg", "conf", "log", "sh", "bash",
  "c", "h", "cpp", "hpp", "cc", "java", "kt", "kts", "dart", "go", "rs", "rb", "php", "swift", "sql",
  "env", "gradle", "properties", "vue", "svelte",
]);

const MAX_TEXT_CHARS = 60_000;
const MAX_BINARY_BYTES = 25 * 1024 * 1024;

function extOf(name: string): string {
  const i = name.lastIndexOf(".");
  return i >= 0 ? name.slice(i + 1).toLowerCase() : "";
}

function uid() {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
}

function readAsDataURL(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result || ""));
    r.onerror = () => reject(r.error || new Error("read failed"));
    r.readAsDataURL(file);
  });
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("decode failed"));
    img.src = src;
  });
}

/** Resize an image to maxSide and return a JPEG/PNG data URL. */
async function resizeImage(src: string, maxSide: number, quality: number, keepPng = false): Promise<string> {
  const img = await loadImage(src);
  const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
  const w = Math.max(1, Math.round(img.width * scale));
  const h = Math.max(1, Math.round(img.height * scale));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) return src;
  if (!keepPng) {
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);
  }
  ctx.drawImage(img, 0, 0, w, h);
  return keepPng ? canvas.toDataURL("image/png") : canvas.toDataURL("image/jpeg", quality);
}

function looksBinary(text: string): boolean {
  const sample = text.slice(0, 4000);
  if (!sample) return false;
  let bad = 0;
  for (let i = 0; i < sample.length; i++) {
    const c = sample.charCodeAt(i);
    if (c === 0) return true;
    if (c < 9 || (c > 13 && c < 32)) bad++;
  }
  return bad / sample.length > 0.05;
}

export async function fileToAttachment(file: File): Promise<ChatAttachment> {
  const ext = extOf(file.name);
  const mime = file.type || "";
  const base = { id: uid(), name: file.name || "pasted-file", mime, size: file.size };

  if (file.size > MAX_BINARY_BYTES) {
    return { ...base, kind: "binary", note: "File is larger than 25 MB and was not attached." };
  }

  if (mime.startsWith("image/") && ext !== "svg") {
    try {
      const raw = await readAsDataURL(file);
      const keepPng = mime === "image/png" || mime === "image/gif" || mime === "image/webp";
      let dataUrl = raw;
      try {
        dataUrl = await resizeImage(raw, 1280, 0.86, keepPng && file.size < 1_500_000);
      } catch {
        dataUrl = raw;
      }
      let thumb = dataUrl;
      try {
        thumb = await resizeImage(raw, 240, 0.7);
      } catch {
        // keep
      }
      return { ...base, kind: "image", dataUrl, thumb };
    } catch {
      return { ...base, kind: "binary", note: "Could not read this image." };
    }
  }

  if (mime.startsWith("audio/")) {
    try {
      const dataUrl = await readAsDataURL(file);
      const fmt = ext === "mp3" ? "mp3" : ext === "wav" ? "wav" : ext || "wav";
      return { ...base, kind: "audio", dataUrl, format: fmt };
    } catch {
      return { ...base, kind: "binary", note: "Could not read this audio file." };
    }
  }

  if (mime.startsWith("video/")) {
    return {
      ...base,
      kind: "video",
      note: "Video input isn't supported by the local llama-server models; only the file info was sent.",
    };
  }

  if (TEXT_EXT.has(ext) || mime.startsWith("text/") || mime === "application/json" || mime === "application/xml") {
    try {
      let text = await file.text();
      if (looksBinary(text)) {
        return { ...base, kind: "binary", note: "This file looks binary; its contents were not sent." };
      }
      let note: string | undefined;
      if (text.length > MAX_TEXT_CHARS) {
        text = text.slice(0, MAX_TEXT_CHARS);
        note = "Truncated to 60,000 characters.";
      }
      return { ...base, kind: "text", text, note };
    } catch {
      return { ...base, kind: "binary", note: "Could not read this file as text." };
    }
  }

  if (ext === "pdf" || mime === "application/pdf") {
    return {
      ...base,
      kind: "binary",
      note: "PDF text extraction isn't available in the browser UI; only the file info was sent.",
    };
  }

  // Unknown: try to read as text, fall back to binary chip
  try {
    const text = await file.text();
    if (!looksBinary(text) && text.trim()) {
      return { ...base, kind: "text", text: text.slice(0, MAX_TEXT_CHARS) };
    }
  } catch {
    // ignore
  }
  return { ...base, kind: "binary", note: "Unsupported file type; only the file info was sent." };
}

function fenceLang(name: string): string {
  const e = extOf(name);
  const map: Record<string, string> = { md: "markdown", py: "python", ts: "typescript", js: "javascript", yml: "yaml", sh: "bash", kt: "kotlin", rs: "rust" };
  return map[e] || e || "";
}

function fmtSize(n: number): string {
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
  return (n / 1024 / 1024).toFixed(1) + " MB";
}

type Part = Record<string, unknown>;

/** Build OpenAI-style message content for a user message with attachments. */
export function buildUserContent(text: string, atts: ChatAttachment[] | undefined): string | Part[] {
  if (!atts || atts.length === 0) return text;
  let body = text;
  const media: Part[] = [];
  for (const a of atts) {
    if (a.kind === "image" && (a.dataUrl || a.thumb)) {
      media.push({ type: "image_url", image_url: { url: a.dataUrl || a.thumb } });
    } else if (a.kind === "audio" && a.dataUrl) {
      const b64 = a.dataUrl.split(",")[1] || "";
      media.push({ type: "input_audio", input_audio: { data: b64, format: a.format || "wav" } });
    } else if (a.kind === "text" && a.text != null) {
      body += (body ? "\n\n" : "") + "Attached file: " + a.name + (a.note ? " (" + a.note + ")" : "") + "\n```" + fenceLang(a.name) + "\n" + a.text + "\n```";
    } else {
      body += (body ? "\n\n" : "") + "[Attached " + a.kind + ": " + a.name + " (" + fmtSize(a.size) + ")" + (a.note ? " — " + a.note : "") + "]";
    }
  }
  if (media.length === 0) return body;
  return [{ type: "text", text: body || "Describe the attached media." }, ...media];
}

export function hasMedia(atts: ChatAttachment[] | undefined): "image" | "audio" | null {
  if (!atts) return null;
  if (atts.some((a) => a.kind === "image")) return "image";
  if (atts.some((a) => a.kind === "audio")) return "audio";
  return null;
}

export function friendlyMediaError(msg: string, media: "image" | "audio" | null): string {
  if (!media) return msg;
  if (/image|audio|multimodal|mmproj|media|vision|unsupported content|content type|invalid.*content/i.test(msg)) {
    return (
      "This model couldn't process the attached " +
      media +
      ". The loaded GGUF probably has no multimodal projector (mmproj) loaded in llama-server, so " +
      media +
      " input isn't available. Remove the attachment or use a vision/audio-capable model. (Server said: " +
      msg +
      ")"
    );
  }
  return msg;
}

/** Strip heavy payloads before persisting to localStorage. */
export function slimSessionsForStorage<T extends { messages: { attachments?: ChatAttachment[] }[] }>(sessions: T[]): T[] {
  return sessions.map((s) => ({
    ...s,
    messages: s.messages.map((m) =>
      m.attachments && m.attachments.length
        ? {
            ...m,
            attachments: m.attachments.map((a) => {
              const { dataUrl, text, ...rest } = a;
              // keep modest text so follow-up turns after reload still have the file content
              return text && text.length <= 20_000 ? { ...rest, text } : rest;
            }),
          }
        : m
    ),
  }));
}
