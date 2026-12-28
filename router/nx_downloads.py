# NX-AI Downloads tab support: reports NPU model downloads (run by
# /data/local/tmp/sd-npu/download-npu-verified.sh) plus NX-AI's own Hugging Face downloads.
# Read-only: never starts, stops or deletes downloads.
import os
import re
import time
import threading

AI_DIR = "/sdcard/Download/ai"
IMG_DIR = AI_DIR + "/image-models"
VID_DIR = AI_DIR + "/video-models"
DEFAULT_IMG_DIR = IMG_DIR
DEFAULT_VID_DIR = VID_DIR


def set_storage_paths(image_models_dir=None, video_models_dir=None):
    """Called by ai-router when the global model download location changes."""
    global IMG_DIR, VID_DIR
    if image_models_dir:
        IMG_DIR = image_models_dir
    if video_models_dir:
        VID_DIR = video_models_dir


def _group_dirs(group, d):
    if group == "image":
        cands = [IMG_DIR, DEFAULT_IMG_DIR]
    elif group == "video":
        cands = [VID_DIR, DEFAULT_VID_DIR]
    else:
        cands = [d]
    out = []
    for c in cands:
        if c and c not in out:
            out.append(c)
    return out
NPU_LOG = AI_DIR + "/logs/npu-downloads.log"
NPU_SCRIPT = "/data/local/tmp/sd-npu/download-npu-verified.sh"

# (group, dir, filename, repo, expected size) in the order the downloader runs each group
NPU_FILES = [
    ("video", VID_DIR, "Wan2.1-T2V-1.3B-Q4_0.gguf", "samuelchristlie/Wan2.1-T2V-1.3B-GGUF", 865581280),
    ("video", VID_DIR, "wan2.2-ti2v-5b-q4_0.gguf", "JiangFeng12/wan22-npu-models", 2868746592),
    ("video", VID_DIR, "umt5-xxl-encoder-iq4_nl.gguf", "JiangFeng12/wan22-npu-models", 3196223072),
    ("image", IMG_DIR, "flux2-vae.safetensors", "unsloth/FLUX.2-VAE", 336213556),
    ("image", IMG_DIR, "Qwen3-4B-Q4_0.gguf", "zhiyuanasad/z_image_turbo_adreno", 2262670048),
    ("image", IMG_DIR, "flux-2-klein-4b-fp8.safetensors", "black-forest-labs/FLUX.2-klein-4b-fp8", 4070624520),
    ("image", IMG_DIR, "z-image-turbo_fp8_scaled_e4m3fn_KJ.safetensors", "Kijai/Z-Image_comfy_fp8_scaled", 6158115074),
    ("image", IMG_DIR, "flux1-kontext-dev-Q4_0.gguf", "QuantStack/FLUX.1-Kontext-dev-GGUF", 6797337888),
]

_LOCK = threading.Lock()
_SAMPLES = {}   # path -> list[(t, size)]
_STARTED = {}   # filename -> first time seen downloading


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return None


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return None


def _proc_cmdlines():
    out = []
    try:
        pids = os.listdir("/proc")
    except OSError:
        return out
    for pid in pids:
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            if cmd:
                out.append((int(pid), cmd))
        except OSError:
            continue
    return out


def _log_events():
    """filename -> (last tag, line) from the NPU download log."""
    ev = {}
    try:
        with open(NPU_LOG, "r", errors="replace") as f:
            lines = f.readlines()[-400:]
    except OSError:
        return ev
    for ln in lines:
        m = re.search(r"\[(START|DONE|VERIFIED|RETRY|BAD|FAIL|SKIP)\]\s+(\S+)", ln)
        if not m:
            continue
        name = m.group(2)
        if name.endswith(".part"):
            name = name[:-5]
        ev[name] = (m.group(1), ln.strip())
    finished_all = any("ALL verified NPU downloads complete" in ln for ln in lines)
    ev["__all_done__"] = finished_all
    return ev


def _speed(path, size, now):
    s = _SAMPLES.setdefault(path, [])
    if not s or s[-1][1] != size or now - s[-1][0] > 0.9:
        s.append((now, size))
    # keep ~8 seconds of samples
    while len(s) > 2 and now - s[0][0] > 8:
        s.pop(0)
    if len(s) < 2:
        return 0
    dt = s[-1][0] - s[0][0]
    db = s[-1][1] - s[0][1]
    if dt <= 0 or db < 0:
        return 0
    return int(db / dt)


def npu_downloads():
    now = time.time()
    mono = time.monotonic()
    cmds = _proc_cmdlines()
    downloader_running = any("download-npu-verified" in c for _, c in cmds)
    curl_targets = [c for _, c in cmds if "curl" in c]
    events = _log_events()
    items = []
    with _LOCK:
        for group, d, fname, repo, expected in NPU_FILES:
            dst = os.path.join(d, fname)
            # Prefer whichever folder (configured or default) actually holds the file / .part.
            for _gd in _group_dirs(group, d):
                _c = os.path.join(_gd, fname)
                if os.path.exists(_c) or os.path.exists(_c + ".part"):
                    dst = _c
                    break
            else:
                dst = os.path.join(_group_dirs(group, d)[0], fname)
            part = dst + ".part"
            dsz = _size(dst)
            psz = _size(part)
            active = any(part in c for c in curl_targets)
            tag = (events.get(fname) or (None, ""))[0]
            err = None
            speed = 0
            eta = None
            if dsz is not None and dsz == expected:
                status = "done"
                downloaded = dsz
                updated = _mtime(dst) or now
            elif dsz is not None and dsz != expected:
                status = "error"
                downloaded = dsz
                err = "File size %d does not match source %d" % (dsz, expected)
                updated = _mtime(dst) or now
            elif psz is not None:
                downloaded = psz
                updated = _mtime(part) or now
                if active:
                    status = "downloading"
                    speed = _speed(part, psz, mono)
                    if speed > 0 and expected > psz:
                        eta = round((expected - psz) / speed, 1)
                    _STARTED.setdefault(fname, now)
                elif downloader_running and tag in ("START", "RETRY", "BAD", None):
                    # between curl retries, or verifying checksum after the transfer
                    if psz >= expected:
                        status = "downloading"
                        err = None
                    else:
                        status = "downloading"
                    speed = _speed(part, psz, mono)
                else:
                    status = "error"
                    err = "Download stopped at %d of %d bytes (downloader not running)" % (psz, expected)
                    if tag == "FAIL":
                        err = "Download failed after retries (%d of %d bytes)" % (psz, expected)
            else:
                downloaded = 0
                updated = now
                if tag == "FAIL":
                    status = "error"
                    err = "Download failed after retries"
                elif downloader_running:
                    status = "queued"
                elif events.get("__all_done__"):
                    status = "error"
                    err = "Not downloaded"
                else:
                    status = "queued"
                    err = None
            total = expected
            pct = round(min(100.0, downloaded * 100.0 / total), 1) if total else 0
            items.append({
                "id": "npu-" + fname,
                "repo_id": repo,
                "filename": fname,
                "basename": fname,
                "url": "",
                "status": status,
                "downloaded": int(downloaded),
                "total": int(total),
                "percent": pct,
                "speed_bps": int(speed),
                "eta_s": eta,
                "error": err,
                "started_at": _STARTED.get(fname, updated),
                "updated_at": updated,
                "source": "npu",
                "group": group,
                "external": True,
                "cancelable": False,
                "path": dst,
            })
    return items, downloader_running


def all_downloads(hf_jobs):
    out = []
    for j in hf_jobs or []:
        j = dict(j)
        j.setdefault("source", "huggingface")
        j["external"] = False
        j["cancelable"] = j.get("status") == "downloading"
        t = j.get("total") or 0
        j["percent"] = round(min(100.0, (j.get("downloaded") or 0) * 100.0 / t), 1) if t else (100.0 if j.get("status") == "done" else 0)
        out.append(j)
    npu, running = npu_downloads()
    hf_names = {j.get("basename", "").lower() for j in out}
    for n in npu:
        if n["basename"].lower() in hf_names:
            continue
        out.append(n)
    counts = {}
    for j in out:
        counts[j.get("status")] = counts.get(j.get("status"), 0) + 1
    return {"downloads": out, "npu_downloader_running": running, "counts": counts, "server_time": time.time()}
