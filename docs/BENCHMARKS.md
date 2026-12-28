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
