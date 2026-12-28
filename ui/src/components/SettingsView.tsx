"use client";

import React, { useEffect, useState } from "react";
import { Check, Copy, Cpu, FolderOpen, HardDrive, Moon, Power, RefreshCw, RotateCcw, Save, Sun } from "lucide-react";
import { formatBytes } from "@/lib/format";
import { useTelemetry } from "./TelemetryProvider";
import { copyToClipboard } from "@/lib/format";

interface StorageInfo {
  models_dir: string;
  mmproj_dir: string;
  image_models_dir: string;
  video_models_dir: string;
  default_models_dir: string;
  is_default: boolean;
  free_bytes: number;
  total_bytes: number;
  models_in_download_dir: number;
}

export function SettingsView() {
  const { status, models, theme, toggleTheme, unloadModel, restartRouter, toast } = useTelemetry();
  const [idleMinutes, setIdleMinutes] = useState<string>("15");
  const [hfToken, setHfToken] = useState<string>("");
  const [hasHfToken, setHasHfToken] = useState<boolean>(false);
  const [savingToken, setSavingToken] = useState<boolean>(false);
  const [saving, setSaving] = useState(false);
  const [snippetTab, setSnippetTab] = useState<"curl" | "python">("curl");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [storage, setStorage] = useState<StorageInfo | null>(null);
  const [modelsDir, setModelsDir] = useState<string>("");
  const [storageBusy, setStorageBusy] = useState<"save" | "reset" | null>(null);
  const [storageMsg, setStorageMsg] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [showPaths, setShowPaths] = useState(false);

  useEffect(() => {
    if (status?.idle_minutes != null) {
      setIdleMinutes(String(status.idle_minutes));
    }
  }, [status?.idle_minutes]);

  useEffect(() => {
    fetch("/api/settings")
      .then((r) => r.json())
      .then((d) => setHasHfToken(Boolean(d.has_hf_token)))
      .catch(() => {});
  }, []);

  const applyStorage = (st: StorageInfo | null | undefined) => {
    if (!st) return;
    setStorage(st);
    setModelsDir(st.models_dir || "");
  };

  useEffect(() => {
    fetch("/api/storage", { cache: "no-store" })
      .then((r) => r.json())
      .then((d) => applyStorage(d as StorageInfo))
      .catch(() => {});
  }, []);

  const saveModelsDir = async (reset = false) => {
    const value = modelsDir.trim();
    if (!reset) {
      if (!value) {
        setStorageMsg({ kind: "error", text: "Enter an absolute folder path, e.g. /sdcard/Download/ai/models" });
        return;
      }
      if (!value.startsWith("/")) {
        setStorageMsg({ kind: "error", text: "Path must be absolute (start with /)" });
        return;
      }
    }
    setStorageBusy(reset ? "reset" : "save");
    setStorageMsg(null);
    try {
      const res = await fetch("/api/storage", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(reset ? { reset: true } : { models_dir: value }),
      });
      const d = await res.json().catch(() => ({}));
      if (!res.ok) {
        setStorageMsg({ kind: "error", text: d.error || "Failed to save download location" });
        return;
      }
      applyStorage(d as StorageInfo);
      setStorageMsg({
        kind: "success",
        text: reset
          ? `Reset to default: ${d.models_dir}`
          : `Saved. New downloads go to ${d.models_dir} (applied now, no restart needed).`,
      });
    } catch (e) {
      setStorageMsg({ kind: "error", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setStorageBusy(null);
    }
  };

  const handleSaveToken = async (clear = false) => {
    setSavingToken(true);
    try {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ hf_token: clear ? "" : hfToken.trim() }),
      });
      const d = await res.json();
      if (!res.ok) {
        toast(d.error || "Failed to save token", "error");
        return;
      }
      setHasHfToken(Boolean(d.has_hf_token));
      setHfToken("");
      toast(clear ? "Hugging Face token cleared" : "Hugging Face token saved", "success");
    } finally {
      setSavingToken(false);
    }
  };

  const port = status?.port ?? 8100;
  const localBase = `http://127.0.0.1:${port}/v1`;
  const lanBase = status?.lan_ip ? `http://${status.lan_ip}:${port}/v1` : null;
  const sampleModel = status?.loaded_model || models[0]?.id || "gemma-4-E2B-it-heretic.i1-Q4_0";

  const curlSnippet = `curl ${lanBase || localBase}/chat/completions \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "${sampleModel}",
    "messages": [{"role": "user", "content": "Hello from LAN!"}],
    "stream": true
  }'`;

  const pythonSnippet = `from openai import OpenAI

client = OpenAI(base_url="${lanBase || localBase}", api_key="not-needed")
resp = client.chat.completions.create(
    model="${sampleModel}",
    messages=[{"role": "user", "content": "Hello from Python!"}],
)
print(resp.choices[0].message.content)`;

  const copy = async (key: string, text: string) => {
    if (await copyToClipboard(text)) {
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1600);
    }
  };

  const handleSaveIdle = async () => {
    const num = Number(idleMinutes);
    if (!Number.isFinite(num) || num < 0 || num > 10080) {
      toast("Idle timeout must be between 0 and 10080 minutes", "error");
      return;
    }
    setSaving(true);
    try {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ idle_minutes: num }),
      });
      if (!res.ok) {
        const d = await res.json();
        toast(d.error || "Failed to save settings", "error");
        return;
      }
      toast(num === 0 ? "Idle auto-unload disabled" : `Idle auto-unload set to ${num} min`, "success");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="w-full space-y-5 sm:space-y-6">
      <div>
        <p className="text-[11px] font-bold uppercase tracking-widest text-fg-3 mb-1.5">
          Configuration
        </p>
        <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-fg">
          Settings &amp; API
        </h1>
        <p className="text-xs text-fg-2 mt-1">
          OpenAI-compatible server endpoints, idle memory management, and hardware accelerators.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 sm:gap-5 items-start min-w-0">
      {/* API Endpoints */}
      <section className="min-w-0 bg-surface-1 rounded-2xl border border-line overflow-hidden">
        <div className="px-5 py-3.5 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800">
          <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
            OpenAI-Compatible Endpoints
          </span>
        </div>
        <div className="p-5 space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="p-3.5 rounded-xl border border-line bg-neutral-50/60 dark:bg-neutral-900/40 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-neutral-400">On Phone (Local)</p>
                <p className="text-xs font-mono truncate mt-1">{localBase}</p>
              </div>
              <button
                onClick={() => copy("local", localBase)}
                className="p-2 rounded-lg hover:bg-neutral-200/70 dark:hover:bg-neutral-800 cursor-pointer shrink-0"
              >
                {copiedKey === "local" ? <Check className="w-4 h-4 text-emerald-500" /> : <Copy className="w-4 h-4 text-neutral-400" />}
              </button>
            </div>

            <div className="p-3.5 rounded-xl border border-line bg-neutral-50/60 dark:bg-neutral-900/40 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-neutral-400">From PC / LAN</p>
                <p className="text-xs font-mono truncate mt-1">{lanBase || "Wi-Fi not detected"}</p>
              </div>
              {lanBase && (
                <button
                  onClick={() => copy("lan", lanBase)}
                  className="p-2 rounded-lg hover:bg-neutral-200/70 dark:hover:bg-neutral-800 cursor-pointer shrink-0"
                >
                  {copiedKey === "lan" ? <Check className="w-4 h-4 text-emerald-500" /> : <Copy className="w-4 h-4 text-neutral-400" />}
                </button>
              )}
            </div>
          </div>

          {/* Code Snippet */}
          <div className="min-w-0 rounded-xl border border-line overflow-hidden bg-[#0c0c0c]">
            <div className="px-3.5 py-2 border-b border-neutral-800 flex items-center justify-between">
              <div className="flex items-center gap-1">
                {(["curl", "python"] as const).map((t) => (
                  <button
                    key={t}
                    onClick={() => setSnippetTab(t)}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-medium cursor-pointer ${
                      snippetTab === t ? "bg-neutral-800 text-white" : "text-neutral-400 hover:text-neutral-200"
                    }`}
                  >
                    {t === "curl" ? "cURL" : "Python OpenAI SDK"}
                  </button>
                ))}
              </div>
              <button
                onClick={() => copy("snippet", snippetTab === "curl" ? curlSnippet : pythonSnippet)}
                className="inline-flex items-center gap-1 text-[11px] text-neutral-400 hover:text-white cursor-pointer"
              >
                {copiedKey === "snippet" ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
                Copy
              </button>
            </div>
            <pre className="p-4 text-[11.5px] font-mono text-neutral-200 overflow-x-auto whitespace-pre leading-relaxed min-w-0 max-w-full">
              {snippetTab === "curl" ? curlSnippet : pythonSnippet}
            </pre>
          </div>
        </div>
      </section>

      {/* Idle Auto-Unload */}
      <section className="min-w-0 bg-surface-1 rounded-2xl border border-line overflow-hidden">
        <div className="px-5 py-3.5 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800">
          <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
            Memory &amp; Idle Auto-Unload
          </span>
        </div>
        <div className="p-5 space-y-4">
          <p className="text-xs text-fg-2">
            Automatically unload the active model after inactivity to keep phone RAM free. Set to 0 to never unload.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="number"
              min={0}
              max={10080}
              value={idleMinutes}
              onChange={(e) => setIdleMinutes(e.target.value)}
              className="w-28 px-3 py-2 rounded-xl text-xs tabular-nums bg-surface-2 border border-line focus:outline-none focus:border-neutral-500"
            />
            <span className="text-xs text-neutral-500">minutes</span>
            <button
              onClick={handleSaveIdle}
              disabled={saving}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-accent text-on-accent hover:bg-accent-hover transition-colors cursor-pointer disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              Save
            </button>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {[
              { label: "Never (0)", v: "0" },
              { label: "5 min", v: "5" },
              { label: "15 min", v: "15" },
              { label: "30 min", v: "30" },
              { label: "60 min", v: "60" },
            ].map((p) => (
              <button
                key={p.v}
                onClick={() => setIdleMinutes(p.v)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border cursor-pointer transition-colors ${
                  idleMinutes === p.v
                    ? "bg-accent text-on-accent border-transparent"
                    : "border-line text-neutral-500 hover:text-neutral-900 dark:hover:text-white"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>

          <div className="pt-4 mt-2 border-t border-neutral-200/70 dark:border-neutral-800 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-fg">
                Hugging Face Token (Optional)
              </span>
              {hasHfToken && (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                  Saved
                </span>
              )}
            </div>
            <p className="text-[11px] text-fg-2">
              Only needed for gated Hugging Face repos. Stored locally in router-settings.json.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="password"
                value={hfToken}
                onChange={(e) => setHfToken(e.target.value)}
                placeholder={hasHfToken ? "Paste new hf_... token to replace" : "hf_..."}
                className="flex-1 min-w-[160px] px-3 py-2 rounded-xl text-xs bg-surface-2 border border-line focus:outline-none focus:border-neutral-500"
              />
              <button
                onClick={() => handleSaveToken(false)}
                disabled={savingToken || !hfToken.trim()}
                className="px-3.5 py-2 rounded-xl text-xs font-semibold bg-accent text-on-accent hover:bg-accent-hover transition-colors disabled:opacity-40 cursor-pointer"
              >
                Save Token
              </button>
              {hasHfToken && (
                <button
                  onClick={() => handleSaveToken(true)}
                  disabled={savingToken}
                  className="px-3 py-2 rounded-xl text-xs font-medium border border-line hover:bg-red-500/10 hover:text-red-500 cursor-pointer"
                >
                  Clear
                </button>
              )}
            </div>
          </div>
        </div>
      </section>

      </div>

      {/* Model Download Location */}
      <section
        id="download-location"
        data-nx-storage-card="1"
        className="bg-surface-1 rounded-2xl border border-line overflow-hidden"
      >
        <div className="px-5 py-3.5 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <FolderOpen className="w-3.5 h-3.5 text-neutral-500" />
            <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
              Model Download Location
            </span>
          </div>
          {storage && storage.free_bytes > 0 && (
            <span
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium border border-line bg-surface-2 text-fg-2"
              title={`${formatBytes(storage.free_bytes)} free of ${formatBytes(storage.total_bytes)}`}
            >
              <HardDrive className="w-3 h-3" />
              {formatBytes(storage.free_bytes)} free
            </span>
          )}
        </div>
        <div className="p-4 sm:p-5 space-y-3">
          <p className="text-xs text-fg-2">
            Global folder for new model downloads and model discovery. Models already installed in the default
            folder stay listed and usable.
          </p>
          <label className="block text-[11px] font-semibold uppercase tracking-wider text-fg-3" htmlFor="nx-models-dir">
            Models download folder
          </label>
          <div className="flex flex-col sm:flex-row gap-2">
            <input
              id="nx-models-dir"
              type="text"
              inputMode="text"
              spellCheck={false}
              autoCapitalize="off"
              autoCorrect="off"
              value={modelsDir}
              placeholder={storage?.default_models_dir || "/sdcard/Download/ai/models"}
              onChange={(e) => {
                setModelsDir(e.target.value);
                setStorageMsg(null);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") saveModelsDir(false);
              }}
              className="flex-1 min-w-0 px-3 py-2 rounded-xl border border-line bg-surface-2 text-xs font-mono text-fg placeholder:text-fg-3 focus:outline-none focus:border-accent"
            />
            <div className="flex gap-2">
              <button
                onClick={() => saveModelsDir(false)}
                disabled={storageBusy !== null || (storage != null && modelsDir.trim() === storage.models_dir)}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-accent text-on-accent hover:bg-accent-hover transition-colors cursor-pointer disabled:opacity-50"
              >
                <Save className="w-3.5 h-3.5" />
                {storageBusy === "save" ? "Saving…" : "Save"}
              </button>
              <button
                onClick={() => saveModelsDir(true)}
                disabled={storageBusy !== null || Boolean(storage?.is_default)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-line hover:bg-surface-2 cursor-pointer disabled:opacity-50"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                {storageBusy === "reset" ? "Resetting…" : "Reset to Default"}
              </button>
            </div>
          </div>
          {storageMsg && (
            <p
              role="status"
              className={`text-xs ${storageMsg.kind === "success" ? "text-emerald-500" : "text-red-500"}`}
            >
              {storageMsg.text}
            </p>
          )}
          {storage && (
            <div className="text-[11px] text-fg-3 flex flex-wrap gap-x-3 gap-y-1">
              <span>
                Current: <span className="font-mono text-fg-2 break-all">{storage.models_dir}</span>
                {storage.is_default ? " (default)" : ""}
              </span>
              <span>{storage.models_in_download_dir} model{storage.models_in_download_dir === 1 ? "" : "s"} in this folder</span>
            </div>
          )}
          <button
            onClick={() => setShowPaths((v) => !v)}
            className="text-[11px] font-medium text-accent hover:underline cursor-pointer"
            aria-expanded={showPaths}
          >
            {showPaths ? "Hide" : "Show"} where each download type goes
          </button>
          {showPaths && storage && (
            <dl className="grid grid-cols-1 sm:grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[11px] rounded-xl border border-line bg-surface-2/60 p-3">
              {([
                ["Text models", storage.models_dir],
                ["Vision (mmproj)", storage.mmproj_dir],
                ["Image models", storage.image_models_dir],
                ["Video models", storage.video_models_dir],
              ] as [string, string][]).map(([label, path]) => (
                <div key={label} className="contents">
                  <dt className="font-semibold text-fg-2">{label}</dt>
                  <dd className="font-mono text-fg-3 break-all">{path}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      </section>

      {/* Hardware & Controls */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 sm:gap-5 items-start min-w-0">
        <section className="bg-surface-1 rounded-2xl border border-line overflow-hidden">
          <div className="px-5 py-3.5 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800 flex items-center gap-2">
            <Cpu className="w-3.5 h-3.5 text-neutral-500" />
            <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
              Hardware Devices
            </span>
          </div>
          <div className="p-4 space-y-2 text-xs">
            {status?.devices && status.devices.length > 0 ? (
              status.devices.map((d) => (
                <div
                  key={d.name}
                  className="p-2.5 rounded-xl bg-surface-2/60 border border-neutral-200/70 dark:border-neutral-800 flex items-center justify-between gap-2"
                >
                  <span className="font-mono font-semibold">{d.name}</span>
                  <span className="text-fg-2 truncate">{d.desc}</span>
                </div>
              ))
            ) : (
              <p className="text-neutral-500 py-2">HTP0 (Hexagon v79 NPU) · GPUOpenCL · CPU</p>
            )}
          </div>
        </section>

        <section className="bg-surface-1 rounded-2xl border border-line overflow-hidden">
          <div className="px-5 py-3.5 bg-neutral-50/80 dark:bg-neutral-900/60 border-b border-neutral-200/80 dark:border-neutral-800">
            <span className="text-xs font-bold uppercase tracking-wider text-neutral-600 dark:text-neutral-300">
              Appearance &amp; Server Control
            </span>
          </div>
          <div className="p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium">Theme</span>
              <button
                onClick={toggleTheme}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border border-line hover:bg-surface-2 cursor-pointer"
              >
                {theme === "dark" ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
                {theme === "dark" ? "Switch to Light" : "Switch to Dark"}
              </button>
            </div>
            <div className="pt-2 border-t border-neutral-200/70 dark:border-neutral-800 flex flex-wrap gap-2">
              <button
                onClick={() => unloadModel()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-line hover:bg-surface-2 cursor-pointer"
              >
                <Power className="w-3.5 h-3.5" />
                Unload Model
              </button>
              <button
                onClick={restartRouter}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border border-red-500/30 text-red-600 dark:text-red-400 hover:bg-red-500/10 cursor-pointer"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                Restart Router
              </button>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
