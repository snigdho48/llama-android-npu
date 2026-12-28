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
