# Contributing to NX-AI

NX-AI is **still under active development**. Contributions of every size are welcome: bug reports, fixes, new features, documentation, UI improvements, device compatibility reports, and benchmarks.

## Ways to contribute

- **Report a bug** — open an issue with your device model, SoC, Android version, root solution (Magisk / KernelSU / none), and the relevant lines from `logs/ai-router.log` or `logs/llama-worker.log`. Remove tokens, IP addresses, and personal chat content before posting logs.
- **Suggest a feature** — open an issue describing the use case.
- **Send a pull request** — fork the repository, create a branch, make your change, and open a PR against `master`.
- **Share benchmarks** — see [docs/BENCHMARKS.md](docs/BENCHMARKS.md#contributing-benchmarks).
- **Report device compatibility** — tell us which SoC, backend, and quantization worked for you so [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) can be updated.

## Development setup

```bash
git clone https://github.com/snigdho48/llama-android-npu.git
cd llama-android-npu

# UI
cd ui && npm ci && npm run build && cd ..

# Router syntax check
python3 -m py_compile router/*.py

# Installer syntax check
bash -n install.sh
```

See [docs/MODIFYING.md](docs/MODIFYING.md) for the architecture and how to change the router or UI.

## Pull request checklist

- Keep changes focused and describe what changed and why.
- Do not commit model weights (`*.gguf`, `*.safetensors`), logs, backups, `node_modules`, build output, or runtime state such as `download-controls.json`.
- Do not commit secrets: Hugging Face tokens, passwords, API keys, personal IP addresses, or chat history.
- If you change the UI, make sure `npm run build` succeeds.
- If you change the router, make sure `python3 -m py_compile router/*.py` succeeds.
- Update the relevant docs when behavior or flags change.

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
