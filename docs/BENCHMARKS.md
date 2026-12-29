# Benchmarks

[← Back to README](../README.md)

All numbers below are **real measurements** taken from the phone's `llama-server` logs (`/sdcard/Download/ai/logs/llama-worker.log`) and one `llama-bench` run (`logs/bench-9b.log`). Nothing is estimated.

**Test device:** Nubia RedMagic 10 Pro (NX789J), Qualcomm Snapdragon 8 Elite (SM8750, Hexagon HTP v79), 16 GB RAM + 12 GB zram + 16 GB UFS swap, llama.cpp b13574.

## llama-bench

| Model | Quantization | Backend | Context test | Prompt processing (tok/s) | Generation (tok/s) |
|---|---|---|---|---|---|
| Qwen3.5 9B | Q4_0 | Hexagon NPU (HTP0, OpenCL+HTP build) | pp512 / tg128 | 2200.02 ± 0.75 | 12.80 ± 0.00 |

## llama-server request timings

Values are the **median** of `slot print_timing` lines in `llama-worker.log`, with the best observed value and sample count in parentheses. Generation uses requests that produced at least 64 tokens; prompt processing uses prompts of at least 512 tokens. All logged runs used `--device HTP0` (Hexagon NPU). These are real chat and API requests with varying prompt lengths and system load, not controlled benchmark runs.

| Model | Quantization | Backend | Context size | Prompt processing (tok/s) | Generation (tok/s) |
|---|---|---|---|---|---|
| Qwen3.5 0.8B | Q8_0 | Hexagon NPU | 32768 | — (no prompts ≥ 512 tokens) | 57.5 (best 70.2, n=12) |
| Qwen3.5 4B Heretic | Q4_0 | Hexagon NPU | 32768 | 2206 (best 2570, n=9) | 18.9 (best 21.7, n=10) |
| Qwen3.5 4B Heretic | Q4_0 | Hexagon NPU | 64000 | 725 (best 2283, n=13) | 12.1 (best 22.3, n=34) |
| Qwen3.5 4B Heretic | Q4_0 | Hexagon NPU | 100000 | 1089 (best 2238, n=14) | 14.2 (best 18.9, n=39) |
| Qwen3.5 4B Heretic | Q4_0 | Hexagon NPU | 170000 | 408 (best 1389, n=20) | 10.2 (best 12.0, n=23) |
| Gemma 4 E2B Heretic | Q4_0 | Hexagon NPU | 100000 | 3869 (best 5089, n=2) | 25.8 (best 26.2, n=9) |
| DeepSeek V4 Pro Qwen3.5 9B Heretic | Q4_0 | Hexagon NPU | 32768 | 1623 (best 1797, n=4) | 12.4 (best 12.8, n=5) |
| DeepSeek V4 Pro Qwen3.5 9B Heretic | Q4_0 | Hexagon NPU | 64000 | 516 (best 1102, n=50) | 6.9 (best 7.7, n=93) |
| Qwen3.5 9B Defiant Fable Heretic | IQ4_NL | Hexagon NPU | 32768 | 980 (best 980, n=1) | 10.2 (best 10.2, n=2) |

The saved logs contain **no GPU-only or CPU-only runs**, so no GPU or CPU token rates are listed. Speed generally drops as the configured context grows and as the KV cache fills.

The Dashboard shows live generation speed, prefill speed, and time to first token:

![Dashboard performance cards and Recent Requests](screenshots/dashboard-requests.png)

## Contributing benchmarks

Community benchmarks from other devices are welcome via pull requests. Please include:

- Device model, SoC, RAM, zram size, and UFS swap size (if any)
- Android version / ROM and root solution
- llama.cpp build number and backend (Hexagon NPU, Adreno GPU, or CPU)
- Model name, quantization, and context size
- Prompt processing and generation tok/s, and how they were measured (`llama-bench` settings or `llama-server` timing lines)
- The raw log excerpt, with personal data removed

## Long-context NPU checks with the RAM reserve (Dec 29, 2026)

Same device, llama.cpp b13574, Hexagon NPU (HTP0), f16 K cache, KV cache in CPU RAM for long contexts, 1024 MB RAM reserve, UFS swapfile at priority 32760 (above zram at 32758). Each model was loaded on demand through the router, then asked "The capital of France is" (completion) and "What is the capital of France? Answer in one word." (chat). tok/s are the `timings` reported by llama-server for those short requests. Minimum MemAvailable is the lowest value sampled during the whole test, including loading.

| Model | Quantization | Context | Load time | Min MemAvailable (MiB) | Generation (tok/s) | Output |
|---|---|---|---|---|---|---|
| Mistral-Nemo 12B Thinking Heretic | i1-Q4_0 | 100000 | 10.2 s (was 472.6 s) | 4062 (was 1108) | 8.8 (completion), 8.8 (chat) | Coherent ("Paris") |
| Spark-X2.5-4B Heretic (`-ot '.*attn_qkv\.weight=CPU'`) | Q8_0 | 200000 | 6.7 s (was 199.3 s) | 5694 (was 1528) | 11.6 (completion), 12.6 (chat) | Coherent ("Paris") |
| DeepSeek V4 Pro Qwen3.5 9B Heretic | i1-Q4_0 | 100000 | 8.3 s (was 14.8 s) | 4173 (was 1514) | 10.1 (completion), 9.3 (chat) | Coherent ("Paris") |
| Qwen3.5 4B Heretic | i1-Q4_0 | 100000 | 7.1 s | 3222 | 13.6 (completion), 14.0 (chat) | Coherent ("Paris") |
| Gemma 4 E2B Heretic | i1-Q4_0 | 100000 | 6.9 s | 5850 | 37.9 (completion), 37.6 (chat) | Coherent ("Paris") |

All five long-context models stayed well above the 1024 MiB reserve with phone storage available throughout. Two root causes were fixed after the initial Dec 29 measurements:

1. **Lazy KV clear (`libnx_fastclear.so`) + dynamic cgroup cap:** `llama-server` previously zeroed the full CPU KV cache twice at load time, pushing ~15 GiB to UFS swap on Mistral-Nemo 12B (472.6 s) and ~6 GiB on Spark-X2.5-4B (199.3 s). Using `madvise(MADV_DONTNEED)` on large private anonymous CPU buffer clears cut Mistral 100K load time to **10.2 s** (min MemAvailable 4062 MiB), Spark 200K to **6.7 s** (min MemAvailable 5694 MiB), and DeepSeek 9B 100K to **8.3 s** (min MemAvailable 4173 MiB).
2. **Spark-X2.5-4B fused `attn_qkv.weight` override:** Moving only `.*attn_qkv\.weight=CPU` via `--override-tensor` while keeping FFN/output/gate on HTP0 fixed the garbled output at full 200K context. See [COMPATIBILITY.md](COMPATIBILITY.md#long-context-on-the-hexagon-npu).
