"use client";

import React, { useEffect, useState } from "react";
import { Check, Copy, Cpu, Moon, Power, RefreshCw, Save, Sun } from "lucide-react";
import { useTelemetry } from "./TelemetryProvider";
import { copyToClipboard } from "@/lib/format";

export function SettingsView() {
  const { status, models, theme, toggleTheme, unloadModel, restartRouter, toast } = useTelemetry();
  const [idleMinutes, setIdleMinutes] = useState<string>("15");
  const [hfToken, setHfToken] = useState<string>("");
  const [hasHfToken, setHasHfToken] = useState<boolean>(false);
  const [savingToken, setSavingToken] = useState<boolean>(false);
  const [saving, setSaving] = useState(false);
  const [snippetTab, setSnippetTab] = useState<"curl" | "python">("curl");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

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
