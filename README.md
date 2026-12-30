# NX-AI — Local AI for Snapdragon Android phones

> **NX-AI is under active development.** Features and APIs can change between commits. Contributions, bug reports, ideas, and benchmark results are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

NX-AI is an oMLX-style local AI router with a Next.js web UI for Android phones powered by Qualcomm Snapdragon. It runs GGUF language models on the Hexagon NPU, Adreno GPU, or CPU, generates images and video with stable-diffusion.cpp, and exposes an OpenAI-compatible API — all on the phone, no cloud required.

## Features

- **On-demand model loading** — models load when a request arrives and unload after an idle timeout.
- **Hexagon NPU first** — `llama-server` runs on HTP0, with Adreno GPU / CPU fallback.
- **Long context (up to 200K+)** — automatic KV-cache placement in swappable CPU memory backed by zram and an optional UFS swapfile.
- **Memory dashboard** — live RAM, UFS swap, and zram bars, CPU/GPU load, thermals, and storage.
- **Request tracking & cancellation** — Recent Requests shows a live Status column with a Cancel button; Chat Stop and disconnected OpenAI clients abort upstream work.
- **OpenAI-compatible API** — `/v1/models`, `/v1/chat/completions`, `/v1/completions`.
- **Image & video generation** — stable-diffusion.cpp on the Hexagon NPU or Adreno Vulkan.
- **Hugging Face Discover & Downloads** — search and download models, with Pause / Resume / Retry, a per-download speed limiter, and a max-concurrency setting.
- **Global model download location** — choose where new models are downloaded and discovered from Settings.
- **AMOLED black UI** — dark `#0a0a0a` theme designed for AMOLED screens.

## Screenshots

| Dashboard | Chat |
|---|---|
| ![NX-AI Dashboard with RAM, UFS swap and zram bars](docs/screenshots/dashboard.png) | ![NX-AI Chat](docs/screenshots/chat.png) |

| Model Library | Downloads manager |
|---|---|
| ![NX-AI Model Library](docs/screenshots/models.png) | ![NX-AI Downloads with Pause, speed limit and max concurrency controls](docs/screenshots/downloads.png) |

## Quick Start

Clone the repository (in Termux on the phone, or on a computer with adb):

```bash
git clone https://github.com/snigdho48/llama-android-npu.git
cd llama-android-npu
```

**Rooted phone (Magisk / KernelSU)** — 16 GB UFS swap, 12 GB zram, start on boot:

```bash
bash install.sh --mode root --ufs-swap 16 --zram 12 --autostart --yes
```

**Non-root phone (Termux only)**:

```bash
bash install.sh --mode non-root --yes
```

Then start it and open the UI:

```bash
sh /sdcard/Download/ai/start-ai.sh
```

- On the phone: <http://127.0.0.1:8100/admin/>
- From another device on the same Wi-Fi: `http://<phone-lan-ip>:8100/admin/`

All installer options are listed in [docs/INSTALL.md](docs/INSTALL.md).

Runtime tuning written to `nx-ai.env`:

- `--ram-reserve-mb 1024` (alias `--min-free-mb`): main RAM (MemAvailable) the router keeps free during and after model loads. Default 1024 MB. If free RAM cannot be kept above the reserve, the load is stopped with a message instead of letting the phone run out of memory; context sizes are not lowered.
- `--npu-cache-type-k f16`: K cache type for Hexagon NPU models. Default `f16`; `q8_0` and `q4_0` are allowed. Keep `f16`, because a `q8_0` K cache garbles long-context output on the Hexagon NPU. This is separate from the model's weight quantization.
- `--ufs-swap-priority match-zram` (alias `balanced`): default. The UFS swapfile uses the same priority as zram, read at runtime, so the kernel spreads swapped pages across both. Alternatives: `ufs-first` gives more RAM headroom because storage swap leaves RAM, but is slower; `zram-first` is faster because zram keeps compressed pages in RAM. See [the swap policy](docs/INSTALL.md#ufs-swap).

## Measured Performance (tok/s)

Measured on a RedMagic 10 Pro (Snapdragon 8 Elite, Hexagon NPU / HTP0) with llama.cpp b13574. Full hardware, quantization, and methodology details: [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

| Model | Quant | Context | Prompt processing (tok/s) | Generation (tok/s) | Source |
|---|---|---|---|---|---|
| Qwen3.5 9B | Q4_0 | pp512 / tg128 | 2200.02 ± 0.75 | 12.80 ± 0.00 | `llama-bench` |
| Qwen3.5 0.8B | Q8_0 | 32768 | — | 57.5 | `llama-server` median |
| Qwen3.5 4B Heretic | Q4_0 | 32768 | 2206 | 18.9 | `llama-server` median |
| Gemma 4 E2B Heretic | Q4_0 | 100000 | 3869 | 25.8 | `llama-server` median |
| DeepSeek V4 Pro Qwen3.5 9B Heretic | Q4_0 | 32768 | 1623 | 12.4 | `llama-server` median |
| Qwen3.5 9B Defiant Fable Heretic | IQ4_NL | 32768 | 980 | 10.2 | `llama-server` median |

## Tokens, API Access & Storage

| What | Where | Notes |
|---|---|---|
| **Hugging Face token** | UI: **Settings → Hugging Face Token**. Stored on the phone in `<install-dir>/router-settings.json` (git-ignored). | Optional. Only needed for gated or private repositories; NX-AI sends it as `Authorization: Bearer <token>` to Hugging Face. Never commit a real token. |
| **OpenAI-compatible API** | `http://<phone-ip>:8100/v1` (on the phone: `http://127.0.0.1:8100/v1`) | Endpoints: `/v1/models`, `/v1/chat/completions`, `/v1/completions`. **No API key is required or checked**; clients that insist on a key can use any non-empty value. The port changes with `install.sh --port`. The API has no authentication, so keep it on a trusted network. The endpoint auto-adapts messages for models with strict chat templates (for example Mistral-family models), so Cursor and similar clients work without HTTP 400 template errors; see [docs/USAGE.md](docs/USAGE.md#cursor-and-other-openai-compatible-clients). |
| **Model download location** | UI: **Settings → Model Download Location**. API: GET/POST `/api/storage` (also readable via GET `/api/settings`). Stored in `<install-dir>/storage-config.json`. | Default `/sdcard/Download/ai/models`. Vision projectors go to `<models folder>/mmproj`; image and video models go to the sibling `image-models` / `video-models` folders. Changes apply immediately without a restart, and models already in the default folder stay listed. `install.sh --dir <path>` moves the whole install directory (models default to `<install-dir>/models`); there is no separate installer flag for the models folder. |

Examples:

```bash
# Read the current download location
curl http://127.0.0.1:8100/api/storage

# Change it (absolute path; created if missing)
curl -X POST http://127.0.0.1:8100/api/storage -H 'Content-Type: application/json' \
  -d '{"models_dir": "/sdcard/Download/ai/models"}'

# Reset to the default
curl -X POST http://127.0.0.1:8100/api/storage -H 'Content-Type: application/json' -d '{"reset": true}'
```

## Documentation

| Document | Contents |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | Full `install.sh` flag table and examples, UFS swap & zram setup, boot autostart, llama.cpp / sd-cli binaries |
| [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) | Supported Snapdragon SoCs and backends, NPU-friendly quantizations, root vs. non-root |
| [docs/BENCHMARKS.md](docs/BENCHMARKS.md) | Measured prompt and generation token rates on the RedMagic 10 Pro, and how to contribute benchmarks |
| [docs/USAGE.md](docs/USAGE.md) | Chat, Models, Discover, Downloads controls, long-context KV offload, OpenAI API examples |
| [docs/MODIFYING.md](docs/MODIFYING.md) | Architecture, router and module breakdown, rebuilding the UI, custom model manifests |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute issues, pull requests, and benchmarks |

## Repository layout

```
install.sh            One-script installer (Termux on the phone, or adb from a computer)
router/               ai-router.py and nx_*.py helper modules
scripts/              start-ai.sh, stop-ai.sh, boot UFS swap script, model download helpers
manifests/            Example models.ini and image/video model manifests
ui/                   Next.js UI source (static export served by the router)
docs/                 Detailed documentation and screenshots
```

## License

[MIT](LICENSE)
