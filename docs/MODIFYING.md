# Modifying NX-AI

[← Back to README](../README.md)

## Architecture

```
Browser / OpenAI client
        │  HTTP :8100
        ▼
ai-router.py  ── serves ui/ (Next.js static export)
   │  ├─ nx_extensions.py   chats, files, Hugging Face helpers, extra API routes
   │  ├─ nx_jobs.py         background jobs
   │  ├─ nx_video.py        image/video generation with sd-cli
   │  ├─ nx_cancel.py       request cancellation and client-disconnect abort
   │  ├─ nx_downloads.py    download listing, including external .part files
   │  └─ nx_dl_controls.py  Pause / Resume / Retry, speed limits, max concurrency
   ▼
llama-server (Hexagon NPU / GPU / CPU)      sd-cli (Hexagon NPU / Vulkan)
```

On the phone everything lives flat in `/sdcard/Download/ai/`:

```
/sdcard/Download/ai/
  ai-router.py, nx_*.py
  start-ai.sh, stop-ai.sh, nx-ai.env
  models.ini
  models/                 text GGUF files
  image-models/           image-models.json and image model files
  video-models/           video-models.json and video model files
  ui/                     built Next.js export
  logs/                   ai-router.log, llama-worker.log
```

## Router and modules

| File | Role |
|---|---|
| `router/ai-router.py` | HTTP server, static UI, model manager (on-demand load, idle unload), presets, telemetry, swap-assisted RAM guard and KV offload planning, OpenAI `/v1/*` proxying |
| `router/nx_extensions.py` | Chat persistence, file handling, Hugging Face search and downloads, additional routes |
| `router/nx_jobs.py` | Background job tracking |
| `router/nx_video.py` | Image and video generation through `sd-cli` |
| `router/nx_cancel.py` | Cancelling requests from the UI and aborting upstream work when an API client disconnects |
| `router/nx_downloads.py` | Download status aggregation |
| `router/nx_dl_controls.py` | Download controls and persistent state in `download-controls.json` |

### Configuration environment variables

`start-ai.sh` loads `nx-ai.env`, written by `install.sh`.

| Variable | Default | Purpose |
|---|---|---|
| `NX_AI_DIR` | `/sdcard/Download/ai` | Install directory |
| `NX_UI_DIR` | `$NX_AI_DIR/ui` | Built UI directory |
| `NX_PORT` | `8100` | HTTP port |
| `NX_LISTEN_HOST` | `0.0.0.0` | Listen address |
| `NX_BACKEND_PORT` | `8101` | Internal `llama-server` port |
| `NX_LLAMA_HOME` | `/data/local/tmp/llama/llama-b13574` | llama.cpp directory |
| `NX_SD_BIN` | `/data/local/tmp/sd/sd-cli` | Vulkan/CPU `sd-cli` |
| `NX_SD_NPU_BIN` | `/data/local/tmp/sd-npu/sd-cli` | Hexagon NPU `sd-cli` |
| `NX_SD_NPU_DIR` | directory of `NX_SD_NPU_BIN` | Library path for the NPU `sd-cli` |
| `NX_RAM_RESERVE_MB` | `1024` | RAM kept free by the RAM guard |
| `NX_UFS_SWAP_PRIORITY` | `match-zram` | Swap policy: `match-zram` / `balanced`, `ufs-first`, `zram-first`, or a fixed numeric priority |
| `NX_MAX_CONCURRENT_DOWNLOADS` | `2` | Default download concurrency when no saved state exists |

### Changing the router

1. Edit files in `router/`.
2. Check syntax: `python3 -m py_compile router/*.py`.
3. Copy the changed files to `/sdcard/Download/ai/` on the phone.
4. Restart: `sh /sdcard/Download/ai/stop-ai.sh && sh /sdcard/Download/ai/start-ai.sh`.
5. Watch `/sdcard/Download/ai/logs/ai-router.log`.

## Next.js UI

The UI source is in `ui/` (Next.js 15, React 19, Tailwind CSS 4). It builds to a static export (`output: "export"`) that the router serves from `ui/` on the phone.

| Path | Purpose |
|---|---|
| `ui/src/app/` | Pages: `/`, `/admin/` (Dashboard), `/admin/chat/`, `/admin/models/`, `/admin/logs/`, `/admin/settings/` |
| `ui/src/components/` | `ChatView`, `DashboardView`, `ModelsView`, `HFDiscoverView`, `DownloadsView`, `MemoryUsageBars`, `SettingsView`, `LogsView`, `AppShell` |
| `ui/src/lib/` | Shared types, formatting, attachments |
| `ui/src/app/globals.css` | Theme tokens, including the AMOLED black canvas `#0a0a0a` |
| `ui/public/nx-downloads-tab.js` | Adds Pause / Resume / Retry, speed limit, and max concurrency controls to the Downloads tab; loaded from `layout.tsx` |
| `ui/public/nx-npu-groups.js` | Legacy helper kept for compatibility; the React UI renders NPU grouping natively |

Build and deploy:

```bash
cd ui
npm ci
npm run dev        # local development
npm run build      # writes ui/out
```

Copy the export to the phone:

```bash
adb push ui/out/. /sdcard/Download/ai/ui/
```

The static export does not need a restart of the router; reload the page.

## Custom models and manifests

### Text models

Copy a GGUF file into `/sdcard/Download/ai/models/` and tap **Rescan**. Add a section to `models.ini` named after the file without `.gguf`:

```ini
[My-Model-Q4_0]
device = HTP0
n-gpu-layers = 99
ctx-size = 32768
threads = 6
```

`manifests/models.example.ini` is a commented example.

### Image models

Edit `image-models/image-models.json`. Each entry in `models` has an `id`, `name`, `required_files`, `args` (file names relative to `image-models/`), and `defaults` (size, steps, cfg, sampler, backend). See `manifests/image-models.example.json`.

### Video models

Edit `video-models/video-models.json`. Each entry lists `files`, `args` passed to `sd-cli`, and supported `tasks` (`t2v`, `i2v`). See `manifests/video-models.example.json`.

After editing a manifest, reload the Models page or restart the router.
