# Installation

[← Back to README](../README.md)

`install.sh` installs the router, helper modules, scripts, example manifests, and the web UI into `/sdcard/Download/ai` (or a directory you choose). It can run **on the phone inside Termux**, or **on a computer** that has `adb` connected to the phone.

## Prerequisites

- An ARM64 Android phone. Snapdragon with a Hexagon NPU gives the best performance; see [COMPATIBILITY.md](COMPATIBILITY.md).
- [Termux](https://termux.dev/) with Python and curl:
  ```bash
  pkg update && pkg install python curl git
  ```
- `llama.cpp` built for Android ARM64 with the Hexagon and/or Adreno backends. The default location is `/data/local/tmp/llama/llama-b13574` with `bin/llama-server`.
- For image and video generation: stable-diffusion.cpp `sd-cli` builds. Defaults:
  - Vulkan / CPU build: `/data/local/tmp/sd/sd-cli`
  - Hexagon NPU build: `/data/local/tmp/sd-npu/sd-cli`
- Optional, for building the UI: Node.js 20+ and npm (on the phone in Termux, or on a computer).
- Optional, for root features: Magisk or KernelSU.

## One-line installs

Rooted phone, with 16 GB UFS swap, 12 GB zram, and boot autostart:

```bash
git clone https://github.com/snigdho48/llama-android-npu.git && cd llama-android-npu && bash install.sh --mode root --ufs-swap 16 --zram 12 --autostart --yes
```

Non-root Termux install:

```bash
git clone https://github.com/snigdho48/llama-android-npu.git && cd llama-android-npu && bash install.sh --mode non-root --yes
```

From a computer over adb (build the UI on the computer first if the phone has no Node.js):

```bash
cd ui && npm ci && npm run build && cd ..
bash install.sh --serial <adb-serial> --mode root --ufs-swap 16 --yes
```

## What the installer does

1. Parses and validates all flags before changing anything.
2. Detects whether it is running on the phone or on a computer (adb), and whether root is available.
3. Checks for Termux Python 3.8+ (and offers to install it with `pkg` on the phone).
4. Builds the Next.js UI if npm is available and `ui/out` does not exist yet.
5. Copies `router/*.py`, `start-ai.sh`, and `stop-ai.sh` into the install directory. Existing `models.ini` and image/video manifests are kept; examples are copied only when missing.
6. Writes `nx-ai.env` with the chosen port, host, mode, binary paths, RAM reserve, NPU K cache type, swap settings, and download concurrency. The router reads `nx-ai.env` itself, so the settings also apply when it is started directly. `start-ai.sh` loads this file.
7. Checks that `llama-server` and `sd-cli` exist at the configured locations and warns if not.
8. Optionally creates the UFS swapfile (after checking free space), resizes zram, and installs boot scripts.
9. Prints how to start NX-AI and the URLs to open.

The installer never stops or restarts a running router unless you pass `--restart`.

## Options

| Flag | Default | Description |
|---|---|---|
| `--dir <path>` | `/sdcard/Download/ai` | Install directory |
| `--port <port>` | `8100` | HTTP port for the UI and OpenAI API |
| `--host <host>` | `0.0.0.0` | Listen address |
| `--mode auto\|root\|non-root` | `auto` | Privilege mode. `auto` uses root when `su` works |
| `--root` / `--no-root` | — | Shortcuts for `--mode root` / `--mode non-root` |
| `--ufs-swap <GB>` | unchanged | Create the UFS swapfile, e.g. `16` or `8`. `0` skips. Root only |
| `--ufs-swap-path <path>` | `/data/local/swapfile` | Swapfile path. Must be a file, never a raw block device or LUN |
| `--ufs-swap-priority <mode|int>` | `match-zram` | Swap policy: `match-zram` / `balanced` (use UFS and zram together), `ufs-first`, `zram-first`, or a fixed numeric `swapon` priority |
| `--zram <GB>` | unchanged | Resize zram, e.g. `12`. Root only |
| `--zram-algo <lz4\|zstd\|lzo-rle>` | unchanged | zram compression algorithm (used together with `--zram`) |
| `--ram-reserve-mb <MB>` (alias `--min-free-mb`) | `1024` | Main RAM (MemAvailable, MB) the RAM guard keeps free during and after model loads |
| `--npu-cache-type-k <type>` | `f16` | K cache type for Hexagon NPU (HTP0) models: `f16`, `q8_0` or `q4_0`. Keep `f16`: a `q8_0` K cache garbles long-context NPU output |
| `--max-concurrent-downloads <n>` | `2` | Simultaneous downloads for new installs. `0` means unlimited |
| `--llama-dir <path>` | `/data/local/tmp/llama/llama-b13574` | llama.cpp directory containing `bin/llama-server` |
| `--sd-dir <path>` | `/data/local/tmp/sd` | stable-diffusion.cpp directory containing the Vulkan/CPU `sd-cli` |
| `--sd-npu-dir <path>` | `/data/local/tmp/sd-npu` | Directory containing the Hexagon NPU `sd-cli` |
| `--autostart` | off | Install boot scripts in `/data/adb/service.d/`. Root only |
| `--build-ui` | auto | Build the UI; fails if npm is missing |
| `--skip-ui-build` | — | Do not build the UI |
| `--restart` | off | Restart the router after installing if it is already running |
| `--serial <adb-serial>` | — | adb device serial when running from a computer |
| `--adb` | — | Force adb mode |
| `--yes`, `-y` | off | Non-interactive; confirms prompts |
| `--dry-run` | off | Show what would happen without changing anything |
| `--help`, `-h` | — | Show usage and examples |

## Examples

```bash
# Rooted: full memory setup and autostart
bash install.sh --mode root --ufs-swap 16 --zram 12 --zram-algo lz4 --autostart --yes

# Rooted: choose another swap policy (balanced is the default)
bash install.sh --root --ufs-swap-priority ufs-first --autostart --yes
bash install.sh --root --ufs-swap-priority zram-first --autostart --yes

# Rooted: 8 GB UFS swap only, custom priority
bash install.sh --root --ufs-swap 8 --ufs-swap-priority -2 --yes

# Non-root Termux, custom port, binaries in the Termux home
bash install.sh --no-root --port 8200 --llama-dir $HOME/llama --sd-dir $HOME/sd --yes

# Custom install directory and download concurrency
bash install.sh --dir /sdcard/Download/nxai --max-concurrent-downloads 3 --ram-reserve-mb 1536 --yes

# Preview without changing anything
bash install.sh --mode root --ufs-swap 16 --dry-run
```

## UFS swap

UFS swap is a swapfile on internal storage. NX-AI uses it together with zram so large models and long-context KV caches can spill out of RAM instead of being killed.

- Created only when `--ufs-swap <GB>` is given and root is available.
- The installer checks free space on the swapfile's filesystem and requires the requested size plus a 2 GB margin.
- If the swapfile is already active at the requested size or larger, it is left unchanged. If it is active at a different size, the installer refuses to resize it; run `swapoff` on it yourself first.
- The swapfile path must be a regular file such as `/data/local/swapfile`. Never point it at a raw UFS LUN (for example LUN 5).
- The installer writes the policy as `NX_UFS_SWAP_PRIORITY` in `nx-ai.env`. By default it is balanced: `match-zram` (or `balanced`). The boot script, `start-ai.sh` and the router read zram's current priority from `/proc/swaps` and give the UFS swapfile the same priority, so the kernel spreads newly swapped pages across both. If zram is not active when the swapfile is first enabled, the fallback is 32758. Model loads keep the same policy.

| Value | Behavior and trade-off |
|---|---|
| `match-zram` / `balanced` | **Default.** Equal priorities; UFS and zram are used together, balancing speed and RAM usage. |
| `ufs-first` | UFS gets a higher priority than zram. Pages written to storage leave RAM, giving more RAM headroom, but storage swap is slower. |
| `zram-first` | zram gets a higher priority than UFS. Faster, but compressed pages remain in RAM, leaving less free RAM. |
| Positive integer | Fixed `swapon` priority, up to 32767. |
| Zero or negative integer | Used when first enabling the swapfile; an already active swapfile keeps its priority. |

- Changing the priority of an active swapfile requires turning it off and on again. The boot script, `start-ai.sh` and the router do this only if the swapfile holds less than 512 MB and MemAvailable can absorb that data while remaining comfortably above the RAM reserve (at least 1024 MB, plus 256 MB). Otherwise the change waits until it is safe. Pages already in swap stay where they are until reclaimed.
- The RAM reserve guard applies in every mode. Older installations may have a fixed `NX_UFS_SWAP_PRIORITY=32767` in `nx-ai.env`; rerun the installer, or set `NX_UFS_SWAP_PRIORITY=match-zram` there, to switch to the balanced default.

Check swap status:

```bash
su -c cat /proc/swaps
```

On the reference device the layout is 12 GB zram plus a 16 GB UFS swapfile:

![Dashboard showing RAM, UFS swap and zram usage](screenshots/dashboard.png)

## zram

`--zram <GB>` reconfigures `/dev/block/zram0`: it turns zram swap off, resets the device, optionally sets `--zram-algo`, sets the new size, and turns it back on. This briefly disables zram, so avoid running it while models are loaded. Some kernels or ROMs restrict changing zram while it is in use.

## Boot autostart

`--autostart` (root, Magisk or KernelSU) installs:

- `/data/adb/service.d/nx-ufs-swap.sh` — activates the UFS swapfile at boot if it exists and is not already active, and keeps its priority consistent with the configured swap policy.
- `/data/adb/service.d/nx-ai-autostart.sh` — starts the router about 30 seconds after boot.

## llama.cpp and sd-cli binaries

NX-AI does not bundle binaries. Install them separately:

| Component | Default path | Used for |
|---|---|---|
| `llama-server` | `/data/local/tmp/llama/llama-b13574/bin/llama-server` | Text models on Hexagon NPU / GPU / CPU |
| `sd-cli` (Vulkan/CPU) | `/data/local/tmp/sd/sd-cli` | Image and video generation |
| `sd-cli` (Hexagon NPU) | `/data/local/tmp/sd-npu/sd-cli` | NPU image and video generation |

Use `--llama-dir`, `--sd-dir`, and `--sd-npu-dir` if your binaries live elsewhere, for example in the Termux home on a non-root phone. `scripts/download-image-models.sh` and `scripts/download-video-models.sh` are helper scripts that download the image and video model files listed in the manifests.

## Model download location

By default, text models are stored in `<install-dir>/models` (`/sdcard/Download/ai/models`). To use a different folder, open **Settings → Model Download Location** in the UI or call `POST /api/storage` with `{"models_dir": "<absolute path>"}`. `--dir <path>` changes the install directory itself, and the default models folder follows it (`<install-dir>/models`). See [USAGE.md](USAGE.md#model-download-location).

## Start and stop

```bash
sh /sdcard/Download/ai/start-ai.sh
sh /sdcard/Download/ai/stop-ai.sh
```

Then open <http://127.0.0.1:8100/admin/> on the phone, or `http://<phone-lan-ip>:8100/admin/` from another device on the same network.

## Manual installation

```bash
mkdir -p /sdcard/Download/ai/{models,image-models,video-models,logs,ui}
cp router/*.py scripts/start-ai.sh scripts/stop-ai.sh /sdcard/Download/ai/
cp manifests/models.example.ini /sdcard/Download/ai/models.ini
cp manifests/image-models.example.json /sdcard/Download/ai/image-models/image-models.json
cp manifests/video-models.example.json /sdcard/Download/ai/video-models/video-models.json
cd ui && npm ci && npm run build && cd ..
cp -r ui/out/. /sdcard/Download/ai/ui/
sh /sdcard/Download/ai/start-ai.sh
```
