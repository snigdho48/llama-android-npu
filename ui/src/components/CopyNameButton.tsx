"use client";

import React, { useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";
import { copyToClipboard } from "@/lib/format";

/** One-click copy button with HTTP fallback (via copyToClipboard) and brief "Copied" feedback. */
export function CopyNameButton({ text, label }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state === "idle") return;
    const t = window.setTimeout(() => setState("idle"), 1600);
    return () => window.clearTimeout(t);
  }, [state]);
  const onCopy = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const ok = await copyToClipboard(text);
    setState(ok ? "copied" : "failed");
  };
  const title = state === "copied" ? "Copied!" : state === "failed" ? "Copy failed" : "Copy " + (label || "name");
  return (
    <button
      type="button"
      onClick={onCopy}
      aria-label={title + ": " + text}
      title={title}
      data-nx-copy={text}
      data-nx-copied={state === "copied" ? "1" : "0"}
      className={
        "inline-flex items-center gap-1 shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-medium transition-colors cursor-pointer " +
        (state === "copied"
          ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
          : "border-line bg-surface-2/60 text-fg-3 hover:text-fg hover:bg-surface-2")
      }
    >
      {state === "copied" ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
      {state === "copied" && <span>Copied</span>}
      <span className="sr-only" aria-live="polite">{state === "copied" ? "Copied to clipboard" : ""}</span>
    </button>
  );
}
