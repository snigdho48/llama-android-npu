# Device compatibility

[← Back to README](../README.md)

NX-AI targets ARM64 Android phones. It was developed and tested on the **Nubia RedMagic 10 Pro (NX789J)** with a **Qualcomm Snapdragon 8 Elite (SM8750, Hexagon HTP v79)** and Adreno 830 GPU.

## SoCs and backends

| Device / SoC | Hexagon NPU | Adreno GPU | ARM64 CPU | Status |
|---|---|---|---|---|
| RedMagic 10 Pro (NX789J), Snapdragon 8 Elite, HTP v79 | Yes (HTP0) | Vulkan / OpenCL | Yes | **Tested** |
| Other Snapdragon 8 Elite devices (HTP v79) | Expected | Expected | Yes | Not yet tested |
| Snapdragon 8 Gen 3 (HTP v75) | Expected, depends on llama.cpp Hexagon support | Expected | Yes | Not yet tested |
| Snapdragon 8s Gen 3 | Expected, depends on llama.cpp Hexagon support | Expected | Yes | Not yet tested |
| Snapdragon 8 Gen 2 (HTP v73) | Expected, depends on llama.cpp Hexagon support | Expected | Yes | Not yet tested |
| Other Snapdragon HTP generations supported by the llama.cpp Hexagon backend | Depends on build | Expected | Yes | Not yet tested |
| Other ARM64 Android phones | No | If Vulkan/OpenCL works | Yes | CPU fallback |

"Expected" means the backend exists in llama.cpp / stable-diffusion.cpp for that hardware, but NX-AI has not been verified on it. Compatibility reports are welcome — see [CONTRIBUTING.md](../CONTRIBUTING.md).

| Backend | Engine | Notes |
|---|---|---|
| Hexagon NPU (HTP0) | `llama-server` with the Hexagon backend | Default for text models (`device = HTP0` in `models.ini`) |
| Adreno GPU | Vulkan (stable-diffusion.cpp), OpenCL (llama.cpp builds that include it) | Image/video generation; GPU offload for text models |
| CPU | ARM64 NEON / i8mm / dotprod | Fallback everywhere, including non-root installs |

## Quantizations

The Hexagon backend accelerates some quantization formats natively. NX-AI marks these as NPU-optimal in Discover: **Q4_0, IQ4_NL, IQ4_XS, Q8_0**. FP8 is used by the Hexagon NPU builds of the image models.

| Quantization | Hexagon NPU | Adreno GPU / CPU |
|---|---|---|
| Q4_0 | Native | Yes |
| Q8_0 | Native | Yes |
| IQ4_NL | Native | Yes |
| IQ4_XS | Native | Yes |
| FP8 (image diffusion models) | Native on NPU sd-cli builds | Yes |
| Q4_K / Q4_K_M | Not native | Yes |
| Q5_K_M | Not native | Yes |
| Q6_K | Not native | Yes |

K-quants can still run, but on the GPU or CPU rather than being accelerated by the NPU. Prefer NPU-native quantizations for the best speed on Hexagon.

## Root vs. non-root

| Capability | Non-root (Termux only) | Root (Magisk / KernelSU) |
|---|---|---|
| Run `ai-router.py` and the Next.js UI | Yes | Yes |
| Hugging Face Discover and Downloads | Yes | Yes |
| OpenAI-compatible `/v1/*` API | Yes | Yes |
| CPU inference | Yes | Yes |
| Adreno Vulkan / OpenCL inference | Yes, if the driver is accessible to Termux | Yes |
| Hexagon NPU | Only if the DSP (`/dev/fastrpc-*`) is accessible without root | Yes, including when SELinux restricts DSP access for apps |
| Binaries in `/data/local/tmp` | Usually not writable; put binaries in `$HOME` / `$PREFIX` and pass `--llama-dir`, `--sd-dir`, `--sd-npu-dir` | Yes |
| Memory | Android RAM + existing zram | RAM + zram, plus optional UFS swapfile |
| UFS swapfile (`/data/local/swapfile`) for 200K context KV offload and large models | No | Yes (`--ufs-swap 16`) |
| Resize zram | No | Yes (`--zram 12`) |
| cgroup memory limits and proactive reclaim for large models | No | Yes |
| Boot scripts in `/data/adb/service.d/` | No | Yes (`--autostart`) |

### Non-root (Termux only)

```bash
pkg install python curl git
git clone https://github.com/snigdho48/llama-android-npu.git
cd llama-android-npu
bash install.sh --mode non-root --llama-dir $HOME/llama --yes
sh /sdcard/Download/ai/start-ai.sh
```

Termux needs storage access for `/sdcard/Download/ai` (`termux-setup-storage`). Non-root installs use the phone's existing RAM and zram.

### Root (Magisk / KernelSU)

```bash
git clone https://github.com/snigdho48/llama-android-npu.git
cd llama-android-npu
bash install.sh --mode root --ufs-swap 16 --zram 12 --autostart --yes
sh /sdcard/Download/ai/start-ai.sh
```

Root unlocks `/data/local/tmp` binaries, Hexagon DSP access when it is restricted, the UFS swapfile used for long-context KV offload and large models, cgroup-based memory guarding, and boot autostart.

## Long context on the Hexagon NPU

- **K cache type.** Long-context models keep their KV cache in swappable CPU RAM (`--no-kv-offload`). With a `q8_0` K cache in CPU RAM, Hexagon NPU (HTP0) models produced garbled output at long context. NX-AI therefore defaults the NPU K cache to **f16**. The default can be changed with `install.sh --npu-cache-type-k f16|q8_0|q4_0`, or per model with `cache-type-k` in `models.ini`. The K cache type is separate from the weight quantization of the GGUF file.
- **Spark-X2.5-4B-Heretic-jp Q8_0 at 200K (fixed).** The `spark2_5` architecture uses a fused `attn_qkv.weight` projection. When `--no-kv-offload` keeps the KV cache in CPU RAM while `attn_qkv.weight` runs on HTP0, the HTP0-to-CPU KV handoff corrupts the K/V values and produces garbled output (even at 8K). Keeping only `attn_qkv.weight` on CPU (`-ot '.*attn_qkv\.weight=CPU'`, or `override-tensor = .*attn_qkv\.weight=CPU` in `models.ini`) leaves all FFN, output, and gate tensors on HTP0 and produces coherent output at full 200K context (~11.6-12.6 tok/s). NX-AI applies this override automatically for `spark2_5` models on HTP0 with `--no-kv-offload`.
- **RAM reserve and fast lazy KV clear.** The router keeps at least 1024 MB of MemAvailable free by default (`install.sh --ram-reserve-mb`) and sizes the `llama-server` cgroup `memory.high` cap dynamically from `MemAvailable - est_htp - reserve - 512 MiB`. On long-context `--no-kv-offload` loads, `llama.cpp` normally zeroes the full CPU KV buffer twice at startup, which previously forced up to 15 GiB of UFS swap I/O and ~8-minute loads on Mistral-Nemo 12B. NX-AI ships an `LD_PRELOAD` helper (`router/nx_fastclear.c` -> `libnx_fastclear.so`) that intercepts `ggml_backend_buffer_clear(..., 0)` on private anonymous CPU buffers >= 64 MiB and uses `madvise(MADV_DONTNEED)` for demand-zero allocation, cutting Mistral-Nemo 100K load time from 472.6 s to 10.2 s and Spark-X2.5 200K from 199.3 s to 6.7 s while keeping full context capacity.
