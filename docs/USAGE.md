# Usage

[← Back to README](../README.md)

Start NX-AI with `sh /sdcard/Download/ai/start-ai.sh` and open <http://127.0.0.1:8100/admin/> on the phone, or `http://<phone-lan-ip>:8100/admin/` from another device on the same network. Stop it with `sh /sdcard/Download/ai/stop-ai.sh`.

## Chat

![NX-AI Chat](screenshots/chat.png)

- Pick a text, image, or video model from the model selector at the top.
- Type a message and send it. Text models are loaded on demand the first time they are needed.
- Attach files with **File**, or use **Web** to search the web and **Agent** for agent-style tasks.
- **Stop** cancels the current generation immediately, including while the prompt is still being processed. Closing or refreshing the tab lets the job finish.
- Chats are saved on the phone under `chats/` and listed in the sidebar.

## Dashboard

![NX-AI Dashboard](screenshots/dashboard.png)

The Dashboard shows the active model, serving status, and memory usage with separate **RAM**, **UFS swap**, and **zram** bars, plus CPU / Adreno GPU load, thermals, storage, and live charts.

![Recent Requests with Status column](screenshots/dashboard-requests.png)

**Recent Requests** lists inference requests with a live **Status** column: `Processing`, `Queued`, `Completed`, `Canceled`, or `Failed`. Active rows have a **Cancel** button.

## Models

![Model Library](screenshots/models.png)

- **Installed** lists local text, image, and video models with status, processor, quantization, size, estimated RAM, and context.
- **Load** loads a model now; **Chat** opens it in Chat; **Configure** edits per-model settings stored in `models.ini` (context size, device, threads, batch sizes, and more).
- **Rescan** looks for new files in `models/`.

Put text GGUF models in `/sdcard/Download/ai/models/`. NPU-friendly quantizations are listed in [COMPATIBILITY.md](COMPATIBILITY.md#quantizations).

## Discover (Hugging Face)

![Hugging Face Discover](screenshots/discover.png)

Search Hugging Face for GGUF repositories, open a repository to see its files, and download a file directly to the phone. You can also paste an `owner/repo` name or a direct URL. An optional Hugging Face token can be saved in Settings for gated repositories.

## Downloads

![Downloads manager with Pause, speed limit and max concurrency](screenshots/downloads.png)

The **Downloads** tab shows every download with progress, speed, and ETA.

- **Pause** stops an active download and keeps the partial file.
- **Resume** continues a paused download from where it stopped.
- **Retry** restarts a failed or stopped download, resuming the partial file when possible.
- **Speed limit** sets a per-download limit: Unlimited (default), 500 KB/s, 1 MB/s, 2 MB/s, 5 MB/s, 10 MB/s, or a custom value.
- **Max concurrent downloads** limits how many downloads run at the same time (default 2). Extra downloads wait in the queue.
- **Saving to** shows the current global model download folder next to the concurrency setting and links to Settings.

These controls are built into the Downloads tab itself.

The same controls are available through the API:

```bash
curl http://127.0.0.1:8100/api/downloads
curl http://127.0.0.1:8100/api/downloads/config
curl -X POST http://127.0.0.1:8100/api/downloads/config -H 'Content-Type: application/json' -d '{"max_concurrent": 2}'
curl -X POST http://127.0.0.1:8100/api/downloads/pause  -H 'Content-Type: application/json' -d '{"id": "<download-id>"}'
curl -X POST http://127.0.0.1:8100/api/downloads/resume -H 'Content-Type: application/json' -d '{"id": "<download-id>"}'
curl -X POST http://127.0.0.1:8100/api/downloads/retry  -H 'Content-Type: application/json' -d '{"id": "<download-id>"}'
curl -X POST http://127.0.0.1:8100/api/downloads/limit  -H 'Content-Type: application/json' -d '{"id": "<download-id>", "speed_limit_bps": 1048576}'
```

## Model download location

**Settings → Model Download Location** sets the global folder for new model downloads and model discovery (default `/sdcard/Download/ai/models`). Enter an absolute path and press **Save**, or use **Reset to Default**. The change applies immediately, without restarting the router. The folder is created if it does not exist, and relative paths or system paths such as `/`, `/system`, `/vendor`, `/proc`, and `/dev` are rejected.

Derived folders:

- Vision projectors (`mmproj`): `<models folder>/mmproj`
- Image models: `image-models` next to the models folder when it is named `models`, otherwise `<models folder>/image-models`
- Video models: same rule as image models, using `video-models`

Models already installed in the default folder stay listed and usable after you point downloads to a new folder. The setting is saved in `storage-config.json` in the install directory.

```bash
curl http://127.0.0.1:8100/api/storage
curl -X POST http://127.0.0.1:8100/api/storage -H 'Content-Type: application/json' -d '{"models_dir": "/sdcard/AI/models"}'
curl -X POST http://127.0.0.1:8100/api/storage -H 'Content-Type: application/json' -d '{"reset": true}'
```

## Hugging Face token

Save an optional Hugging Face token in **Settings → Hugging Face Token** to download gated or private repositories. It is stored on the phone in `router-settings.json`, which is not part of this repository. Do not commit tokens.

## Long context and KV swap offload

Per-model context size is set in `models.ini` (`ctx-size`) or from **Configure**. For large contexts (for example 100K–200K+), NX-AI can keep the requested context but place the KV cache in swappable CPU memory (`--no-kv-offload`), which can spill into zram and the UFS swapfile instead of failing to load. On rooted phones the swap-assisted RAM guard also uses cgroup limits and proactive reclaim to keep some main RAM free.

### RAM reserve

The router keeps at least **1024 MB** of main RAM free (MemAvailable), during loading and while a model is loaded. Change it with `bash install.sh --ram-reserve-mb 1536` (or `--min-free-mb`), which writes `NX_RAM_RESERVE_MB` to `nx-ai.env`. The minimum accepted value is 256 MB; keeping it below 1024 MB is not recommended.

- Before a long-context load, idle app pages are moved to zram/UFS swap, and the llama-server memory cgroup is capped (4096 MB for long-context loads) so its pages go to swap while the model and KV cache are allocated.
- If MemAvailable still falls under the reserve, the router reclaims memory in the background. If it falls under half the reserve (512 MB by default), or stays under the reserve for a few seconds, the load is stopped and the error says how much RAM was free.
- The requested `ctx-size` is never lowered to make a model fit.
- Loads that spill into the UFS swapfile are slower. For example, Mistral-Nemo 12B at 100K context took about 7-8 minutes to load, and Spark-X2.5 4B at 200K about 3 minutes 20 seconds, compared with about 35 seconds before the cap.

### NPU K cache type

Hexagon NPU models use a **16-bit (f16) K cache** by default. Set another type with `bash install.sh --npu-cache-type-k q8_0` (allowed: `f16`, `q8_0`, `q4_0`; written as `NX_NPU_CACHE_TYPE_K` in `nx-ai.env`), or per model with `cache-type-k` in `models.ini`, which wins over the global setting. This is separate from the weight quantization: a Q8_0 or Q4_0 model file keeps its weights as they are.

A `q8_0` K cache garbles long-context output on the Hexagon NPU when the KV cache is kept in CPU RAM (`--no-kv-offload`), which is why f16 is the default.

The UFS swapfile requires root; see [INSTALL.md](INSTALL.md#ufs-swap).

## NPU, GPU, and CPU

- Text models default to the Hexagon NPU (`device = HTP0` in `models.ini`).
- Image and video models use the Hexagon NPU `sd-cli` when the manifest selects the NPU backend, otherwise the Vulkan/CPU `sd-cli`.
- See [COMPATIBILITY.md](COMPATIBILITY.md) for backend and quantization details.

## OpenAI-compatible API

The API is served on the same port as the UI. If a client disconnects, NX-AI aborts the upstream work, including during prompt processing.

List models:

```bash
curl http://127.0.0.1:8100/v1/models
```

Chat completion:

```bash
curl http://127.0.0.1:8100/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "Qwen3.5-4B-heretic.i1-Q4_0",
    "messages": [{"role": "user", "content": "Explain KV cache offload in one paragraph."}],
    "max_tokens": 256,
    "stream": false
  }'
```

Streaming:

```bash
curl -N http://127.0.0.1:8100/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model": "Qwen3.5-4B-heretic.i1-Q4_0", "messages": [{"role": "user", "content": "Hello"}], "stream": true}'
```

Text completion:

```bash
curl http://127.0.0.1:8100/v1/completions \
  -H 'Content-Type: application/json' \
  -d '{"model": "Qwen3.5-4B-heretic.i1-Q4_0", "prompt": "Once upon a time", "max_tokens": 64}'
```

Health:

```bash
curl http://127.0.0.1:8100/health
```

Cancel a running request:

```bash
curl -X POST http://127.0.0.1:8100/api/cancel -H 'Content-Type: application/json' -d '{"request_id": "<request-id>"}'
```

### Cursor and other OpenAI-compatible clients

In any client that supports a custom OpenAI base URL:

- **Base URL:** `http://<phone-lan-ip>:8100/v1`
- **API key:** any non-empty value (NX-AI does not require a key)
- **Model:** a model id from `/v1/models`

The phone and the client must be on the same network, and the router listens on `0.0.0.0` by default.

**Strict chat templates.** Some models (many Mistral-family fine-tunes, for example) ship a chat template that rejects anything except an optional first system message followed by strictly alternating user/assistant turns. Clients such as Cursor send system or developer messages in the middle of the conversation, consecutive messages from the same role, `tool` results, assistant `tool_calls`, and message content as arrays of parts, which makes llama.cpp answer HTTP 400 (`Unable to generate parser for this template`). NX-AI handles this automatically: `/v1/chat/completions` first forwards the request unchanged, and only if the model rejects it with a template error does it retry with normalized messages. Normalization merges all system/developer messages into one at the start, flattens text content parts (images are kept only when the model has a vision projector loaded), turns tool calls and tool results into plain text, merges consecutive same-role turns, and keeps strict user/assistant alternation. If the template also rejects the `tools` list, the tools are described in the system message instead. The router remembers which mode worked for each model, so later requests go straight to it, and models with tolerant templates keep native tool calling. Each normalization writes one `chatfix` line with counts (no message content) to the router log.
