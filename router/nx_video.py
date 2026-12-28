"""nx_video.py - local video generation extension for the NX-AI router.

Prepared as a separate module so it can be dropped into /sdcard/Download/ai/ next to
ai-router.py without touching the router while the redesign is in progress.

Router hooks (see video-integration-README.md):
  GET  /api/video/models                 -> list_video_models()
  POST /api/video/generate               -> start_video_generation(req)   (async job)
  GET  /api/video/jobs                   -> list_jobs()
  GET  /api/video/jobs/<job_id>          -> get_job(job_id)
  POST /api/video/jobs/<job_id>/cancel   -> cancel_job(job_id)
  GET  /api/video/files                  -> list_videos()
  GET  /api/video/files/<name>           -> get_video_path(name)   (supports ?download=1, Range)
  POST /api/video/files/delete           -> delete_video(name)
  POST /api/video/files/rename           -> rename_video(old, new)
  /api/models                            -> out.extend(scan_video_models())  (picker entries, type "video")

Videos are written by sd-cli as MJPEG .avi. Browsers cannot play AVI, so when an
ffmpeg binary is available (FFMPEG_BIN, default /data/local/tmp/ffmpeg/ffmpeg) the
module also writes an H.264 .mp4 (for <video> playback) and a .jpg poster frame.
"""
import base64
import json
import os
import random
import re
import signal
import subprocess
import threading
import time
import urllib.parse

AI_DIR = os.environ.get("NX_AI_DIR", "/sdcard/Download/ai")
VIDEO_MODELS_DIR = f"{AI_DIR}/video-models"
VIDEO_MANIFEST_PATH = f"{VIDEO_MODELS_DIR}/video-models.json"
DEFAULT_VIDEO_MODELS_DIR = VIDEO_MODELS_DIR


def set_video_models_dir(path):
    """Called by ai-router when the global model download location changes."""
    global VIDEO_MODELS_DIR, VIDEO_MANIFEST_PATH
    if path:
        VIDEO_MODELS_DIR = path
        VIDEO_MANIFEST_PATH = os.path.join(path, "video-models.json")


def _video_dirs():
    out = []
    for d in (VIDEO_MODELS_DIR, DEFAULT_VIDEO_MODELS_DIR):
        if d and d not in out:
            out.append(d)
    return out


def _video_path(rel):
    """Configured video folder first, then the default folder (keeps installed models usable)."""
    for d in _video_dirs():
        fp = os.path.join(d, rel)
        if os.path.exists(fp) or os.path.exists(fp + ".part"):
            return fp
    return os.path.join(VIDEO_MODELS_DIR, rel)
VIDEO_OUT_DIR = f"{AI_DIR}/generated/video"
JOBS_PATH = f"{VIDEO_OUT_DIR}/jobs.json"
SD_BIN = os.environ.get("NX_SD_BIN", "/data/local/tmp/sd/sd-cli")
SD_NPU_BIN = os.environ.get("NX_SD_NPU_BIN", "/data/local/tmp/sd-npu/sd-cli")
SD_NPU_DIR = os.path.dirname(SD_NPU_BIN)
FFMPEG_BIN = os.environ.get("NX_FFMPEG_BIN", "/data/local/tmp/ffmpeg/ffmpeg")
LOG_PATH = f"{AI_DIR}/logs/video-gen.log"

_LOCK = threading.Lock()
_JOBS = {}
_PROCS = {}
_WORKER_LOCK = threading.Lock()  # one video generation at a time

# Hooks the router may set so video generation shares the image-generation lock
# and unloads the chat model first (memory).
SHARED_LOCK = None          # e.g. IMAGE_GEN_LOCK
BEFORE_RUN = None           # e.g. MANAGER.unload
LOG_FN = None               # e.g. router log()


def _log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        if LOG_FN:
            LOG_FN(f"[video] {msg}")
    except Exception:
        pass
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _ensure_dirs():
    os.makedirs(VIDEO_OUT_DIR, exist_ok=True)


def load_manifest():
    for p in [VIDEO_MANIFEST_PATH] + [os.path.join(d, "video-models.json") for d in _video_dirs()]:
        try:
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            continue
    return {"models": []}


def _file_state(rel):
    fp = _video_path(rel)
    if os.path.isfile(fp) and os.path.getsize(fp) > 1024:
        return "ready", os.path.getsize(fp)
    pp = fp + ".part"
    if os.path.isfile(pp):
        return "downloading", os.path.getsize(pp)
    return "missing", 0


def _active_model_states():
    with _LOCK:
        states = {}
        for j in _JOBS.values():
            st = j.get("status")
            mid = j.get("model")
            if st in ("running", "converting"):
                states[mid] = "loaded"
            elif st == "queued" and states.get(mid) != "loaded":
                states[mid] = "loading"
        return states


def _active_model_ids():
    return set(_active_model_states().keys())


def cancel_model_jobs(model_id):
    with _LOCK:
        jids = [j["id"] for j in _JOBS.values() if j.get("model") == model_id and j.get("status") in ("queued", "running", "converting")]
    stopped = 0
    for jid in jids:
        code, _ = cancel_job(jid)
        if code == 200:
            stopped += 1
    return stopped


def scan_video_models(selected_id=None):
    """Picker entries shaped like scan_image_models(), with type 'video'."""
    out = []
    active_states = _active_model_states()
    for e in load_manifest().get("models", []):
        files = e.get("files") or []
        missing, downloading, total = [], False, 0
        for fn in files:
            st, sz = _file_state(fn)
            total += sz
            if st == "missing":
                missing.append(fn)
            elif st == "downloading":
                missing.append(fn)
                downloading = True
        ready = bool(files) and not missing
        tasks = e.get("tasks") or ["t2v"]
        out.append({
            "id": e.get("id"),
            "name": e.get("name") or e.get("id"),
            "filename": files[0] if files else e.get("id"),
            "type": "video",
            "mode": "i2v" if tasks == ["i2v"] else ("ti2v" if "i2v" in tasks else "t2v"),
            "tasks": tasks,
            "param_size": e.get("params"),
            "uncensored": e.get("uncensored") is True,
            "description": (e.get("role") or "") + (". " + e["notes"] if e.get("notes") else ""),
            "size": total,
            "quant": (re.search(r"(IQ4_NL|Q\d_K(?:_[SM])?|Q\d_\d|F16)", files[0], re.I).group(1).upper() if files and re.search(r"(IQ4_NL|Q\d_K(?:_[SM])?|Q\d_\d|F16)", files[0], re.I) else "GGUF"),
            "configured": bool(_saved_settings(e.get("id"))),
            "device": e.get("device") or ("Hexagon NPU (HTP v79)" if (e.get("defaults") or {}).get("backend") == "npu" else "CPU (Oryon) / Vulkan"),
            "ctx_size": None, "n_gpu_layers": None, "ubatch_size": None, "cache_ram": None, "threads": None,
            "ram_estimate": total,
            "ready": ready,
            "downloading": downloading,
            "missing_files": missing,
            "defaults": e.get("defaults") or {},
            "needs_image": tasks == ["i2v"],
            "supports_image": "i2v" in tasks,
            "selected": bool(selected_id and selected_id == e.get("id")),
            "resident": False,
            "status": active_states.get(e.get("id"), "unloaded"),
        })
    return out


def list_video_models(selected_id=None):
    return 200, {"models": scan_video_models(selected_id=selected_id), "ffmpeg": os.path.isfile(FFMPEG_BIN), "sd_cli": os.path.isfile(SD_BIN)}


# ---------------- jobs ----------------

def _save_jobs():
    try:
        _ensure_dirs()
        with _LOCK:
            data = list(_JOBS.values())
        tmp = JOBS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, JOBS_PATH)
    except Exception:
        pass


def _load_jobs():
    try:
        with open(JOBS_PATH, "r", encoding="utf-8") as f:
            for j in json.load(f):
                if j.get("status") in ("queued", "running", "converting"):
                    j["status"] = "failed"
                    j["error"] = "Interrupted by router restart"
                _JOBS[j["id"]] = j
    except Exception:
        pass


_load_jobs()


def _public_job(j):
    d = dict(j)
    d.pop("_cancel", None)
    return d


def get_job(job_id):
    with _LOCK:
        j = _JOBS.get(job_id)
        return (200, _public_job(j)) if j else (404, {"error": "Job not found"})


def list_jobs():
    with _LOCK:
        jobs = sorted((_public_job(j) for j in _JOBS.values()), key=lambda x: x.get("created_at", 0), reverse=True)
    return 200, {"jobs": jobs[:100]}


def cancel_job(job_id):
    with _LOCK:
        j = _JOBS.get(job_id)
        if not j:
            return 404, {"error": "Job not found"}
        if j["status"] not in ("queued", "running", "converting"):
            return 409, {"error": f"Job is already {j['status']}"}
        j["_cancel"] = True
        p = _PROCS.get(job_id)
    if p and p.poll() is None:
        def _kill(p=p, job_id=job_id):
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            except Exception:
                try:
                    p.terminate()
                except Exception:
                    pass
            for _ in range(40):
                if p.poll() is not None:
                    return
                time.sleep(0.05)
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        threading.Thread(target=_kill, daemon=True).start()
    with _LOCK:
        if j["status"] == "queued":
            j["status"] = "cancelled"
    _log(f"{job_id} cancel requested")
    return 200, {"ok": True, "job_id": job_id}


MEDIA_SETTINGS_PATH = f"{AI_DIR}/media-settings.json"


def _saved_settings(model_id):
    """Per-model overrides saved from the Models page Configure drawer (media-settings.json)."""
    try:
        with open(MEDIA_SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        v = data.get(model_id) if isinstance(data, dict) else None
        return dict(v) if isinstance(v, dict) else {}
    except Exception:
        return {}


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _decode_image(b64, prefix):
    raw, ext = b64, "png"
    if "," in raw and raw.startswith("data:"):
        hdr, raw = raw.split(",", 1)
        if "jpeg" in hdr or "jpg" in hdr:
            ext = "jpg"
        elif "webp" in hdr:
            ext = "webp"
    data = base64.b64decode(raw)
    path = f"/data/local/tmp/sd/{prefix}_{int(time.time()*1000)}.{ext}"
    with open(path, "wb") as f:
        f.write(data)
    return path


def start_video_generation(req):
    prompt = (req.get("prompt") or "").strip()
    model_id = req.get("model") or "vid:wan2.1-t2v-1.3b"
    if not prompt:
        return 400, {"error": "Prompt is required"}
    if not os.path.isfile(SD_BIN):
        return 503, {"error": f"sd-cli binary not installed at {SD_BIN}"}
    entry = next((e for e in load_manifest().get("models", []) if e.get("id") == model_id), None)
    if not entry:
        return 404, {"error": f"Unknown video model: {model_id}"}
    target = next(m for m in scan_video_models() if m["id"] == model_id)
    if not target["ready"]:
        return 409, {"error": f"{target['name']} is not fully downloaded ({len(target['missing_files'])} file(s) remaining)", "missing_files": target["missing_files"]}

    tasks = entry.get("tasks") or ["t2v"]
    img_b64 = req.get("image")
    if not img_b64 and isinstance(req.get("images"), list) and req["images"]:
        img_b64 = req["images"][0]
    if tasks == ["i2v"] and not img_b64:
        return 400, {"error": f"{target['name']} is image-to-video only: attach a start image"}

    d = dict(entry.get("defaults") or {})
    # Saved Configure settings override manifest defaults; explicit request values win.
    saved = _saved_settings(model_id)
    for k, v in saved.items():
        if v is not None:
            d[k] = v
    multiple = 32 if "wan2.2_vae" in " ".join(entry.get("files") or []) else 16
    try:
        width = int(req.get("width") or d.get("width") or 832)
        height = int(req.get("height") or d.get("height") or 480)
        width = _clamp((width // multiple) * multiple, 128, 1280)
        height = _clamp((height // multiple) * multiple, 128, 1280)
        frames = _clamp(int(req.get("frames") or req.get("video_frames") or d.get("frames") or 33), 5, 121)
        frames = ((frames - 1) // 4) * 4 + 1  # Wan requires 4n+1 frames
        fps = _clamp(int(req.get("fps") or d.get("fps") or 16), 4, 30)
        steps = _clamp(int(req.get("steps") or d.get("steps") or 30), 1, 50)
        cfg = float(req.get("cfg_scale") if req.get("cfg_scale") is not None else d.get("cfg_scale", 6))
        seed = int(req["seed"]) if req.get("seed") not in (None, "", -1) else random.randint(1, 2147483647)
    except (TypeError, ValueError) as e:
        return 400, {"error": f"Invalid parameter: {e}"}
    # Default CPU: on this phone the Adreno Vulkan driver lost the device while encoding the
    # UMT5 prompt for Wan 2.1 1.3B (2026-12-22 06:40), so "auto" means CPU. Vulkan only if asked.
    backend = str(req.get("backend") or saved.get("backend") or d.get("backend") or "cpu").lower()
    if backend == "auto" and d.get("backend") == "npu":
        backend = "npu"
    try:
        threads = _clamp(int(saved.get("threads") or 6), 1, 8)
    except (TypeError, ValueError):
        threads = 6
    if backend not in ("auto", "npu", "cpu", "vulkan"):
        backend = "auto"

    with _LOCK:
        busy = [j for j in _JOBS.values() if j["status"] in ("queued", "running", "converting")]
    if busy and not req.get("queue"):
        return 409, {"error": "Another video generation is running", "job_id": busy[0]["id"]}

    _ensure_dirs()
    job_id = f"vid_{int(time.time()*1000)}_{seed}"
    job = {
        "id": job_id, "model": model_id, "model_name": target["name"], "prompt": prompt,
        "negative_prompt": (req.get("negative_prompt") or "").strip(),
        "width": width, "height": height, "frames": frames, "fps": fps, "steps": steps,
        "cfg_scale": cfg, "seed": seed, "backend_requested": backend, "threads": threads,
        "sampling_method": str(d.get("sampling_method") or "euler"),
        "status": "queued", "created_at": int(time.time()), "progress": None,
        "chat_id": req.get("chat_id"),
        "assistant_id": req.get("assistant_id"),
    }
    tmp_inputs = []
    try:
        if img_b64 and "i2v" in tasks:
            job["_init_img"] = _decode_image(img_b64, "vin")
            tmp_inputs.append(job["_init_img"])
    except Exception as e:
        return 400, {"error": f"Invalid input image data: {e}"}
    with _LOCK:
        _JOBS[job_id] = job
    _save_jobs()
    threading.Thread(target=_run_job, args=(job_id, entry), daemon=True).start()
    return 202, {"ok": True, "job_id": job_id, "status": "queued", "job_url": f"/api/video/jobs/{job_id}",
                 "width": width, "height": height, "frames": frames, "fps": fps, "steps": steps, "seed": seed}


def _build_cmd(entry, job, backend, out_path):
    files = entry.get("files") or []
    if backend == "npu" and os.path.isfile(SD_NPU_BIN):
        cmd = [SD_NPU_BIN, "-M", "vid_gen", "--diffusion-fa", "--vae-tiling", "--vae-tile-size", "256x256", "-t", str(job.get("threads") or 6)]
    else:
        cmd = [SD_BIN, "-M", "vid_gen", "--backend", "cpu" if backend == "cpu" else "diffusion=vulkan0",
               "--diffusion-fa", "--vae-tiling", "--vae-tile-size", "256x256", "-t", str(job.get("threads") or 6)]
    lora_dir = None
    for fn in files:
        full = _video_path(fn)
        if fn.startswith("loras/"):
            lora_dir = os.path.dirname(full)
        elif "vae" in os.path.basename(fn).lower():
            cmd += ["--vae", full]
        elif "umt5" in fn or "t5" in fn:
            cmd += ["--t5xxl", full]
        else:
            cmd += ["--diffusion-model", full]
    if lora_dir:
        cmd += ["--lora-model-dir", lora_dir]
    prompt = job["prompt"]
    if entry.get("prompt_suffix") and entry["prompt_suffix"] not in prompt:
        prompt = f"{prompt} {entry['prompt_suffix']}"
    d = entry.get("defaults") or {}
    cmd += ["-p", prompt, "-o", out_path, "-W", str(job["width"]), "-H", str(job["height"]),
            "--video-frames", str(job["frames"]), "--fps", str(job["fps"]), "--steps", str(job["steps"]),
            "--cfg-scale", str(job["cfg_scale"]), "--sampling-method", str(job.get("sampling_method") or d.get("sampling_method") or "euler"),
            "-s", str(job["seed"])]
    if job.get("negative_prompt") and float(job["cfg_scale"]) > 1.0:
        cmd += ["-n", job["negative_prompt"]]
    if d.get("flow_shift") is not None:
        cmd += ["--flow-shift", str(d["flow_shift"])]
    if d.get("sigmas"):
        cmd += ["--sigmas", str(d["sigmas"])]
    if job.get("_init_img"):
        cmd += ["-i", job["_init_img"]]
    return cmd


_PROGRESS_RE = re.compile(r"(\d+)\s*/\s*(\d+)\s*-\s*[\d.]+s/it")


def _exec(job_id, cmd, env, log_file):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                         cwd=VIDEO_MODELS_DIR, start_new_session=True)
    with _LOCK:
        _PROCS[job_id] = p
        _already_cancelled = bool(_JOBS.get(job_id, {}).get("_cancel"))
    if _already_cancelled:
        # Cancel arrived between the job starting and the process being registered.
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        except Exception:
            try:
                p.terminate()
            except Exception:
                pass
    buf = b""
    tail = []
    with open(log_file, "ab") as lf:
        while True:
            chunk = p.stdout.read(256)
            if not chunk:
                break
            lf.write(chunk)
            buf += chunk
            parts = re.split(rb"[\r\n]", buf)
            buf = parts.pop()
            for part in parts:
                s = part.decode("utf-8", "replace")
                if s.strip():
                    tail.append(s)
                    tail = tail[-40:]
                m = _PROGRESS_RE.search(s)
                if m:
                    with _LOCK:
                        _JOBS[job_id]["progress"] = {"step": int(m.group(1)), "steps": int(m.group(2))}
    p.wait()
    with _LOCK:
        _PROCS.pop(job_id, None)
    return p.returncode, "\n".join(tail)


def _convert(avi_path):
    """Return (mp4_path or None, poster_path or None)."""
    if not os.path.isfile(FFMPEG_BIN):
        return None, None
    base = avi_path[:-4]
    mp4, poster = base + ".mp4", base + ".jpg"
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = os.path.dirname(FFMPEG_BIN) + ":" + env.get("LD_LIBRARY_PATH", "")
    try:
        subprocess.run([FFMPEG_BIN, "-y", "-loglevel", "error", "-i", avi_path, "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4],
                       capture_output=True, timeout=600, env=env)
        subprocess.run([FFMPEG_BIN, "-y", "-loglevel", "error", "-i", avi_path, "-frames:v", "1", "-q:v", "3", poster],
                       capture_output=True, timeout=120, env=env)
    except Exception as e:
        _log(f"ffmpeg conversion error: {e}")
    return (mp4 if os.path.isfile(mp4) else None), (poster if os.path.isfile(poster) else None)


def _run_job(job_id, entry):
    lock = SHARED_LOCK or _WORKER_LOCK
    with lock:
        with _LOCK:
            job = _JOBS[job_id]
            if job.get("_cancel"):
                job["status"] = "cancelled"
                _save_jobs()
                return
            job["status"] = "running"
            job["started_at"] = int(time.time())
        try:
            if BEFORE_RUN:
                BEFORE_RUN()
        except Exception:
            pass
        t0 = time.monotonic()
        base = os.path.join(VIDEO_OUT_DIR, job_id)
        avi = base + ".avi"
        log_file = base + ".log"
        try:
            order = {"auto": ["cpu"], "npu": ["npu", "cpu"], "vulkan": ["vulkan", "cpu"], "cpu": ["cpu"]}[job["backend_requested"]]
            rc, tail, used = None, "", None
            for be in order:
                env = dict(os.environ)
                if be == "npu":
                    env["LD_LIBRARY_PATH"] = f"{SD_NPU_DIR}:{env.get('LD_LIBRARY_PATH', '')}"
                    env["ADSP_LIBRARY_PATH"] = f"{SD_NPU_DIR};/vendor/lib/rfsa/adsp;/system/lib/rfsa/adsp;/dsp"
                elif be == "cpu":
                    env["GGML_VK_VISIBLE_DEVICES"] = "-1"
                _log(f"{job_id} start model={job['model']} {job['width']}x{job['height']} frames={job['frames']} steps={job['steps']} backend={be}")
                rc, tail = _exec(job_id, _build_cmd(entry, job, be, avi), env, log_file)
                used = be
                with _LOCK:
                    cancelled = job.get("_cancel")
                if cancelled or (rc == 0 and os.path.isfile(avi) and os.path.getsize(avi) > 0):
                    break
                _log(f"{job_id} backend {be} failed rc={rc}")
                if os.path.isfile(avi):
                    os.remove(avi)
            dur = round(time.monotonic() - t0, 1)
            with _LOCK:
                cancelled = job.get("_cancel")
            if cancelled:
                for ext in (".avi",):
                    if os.path.isfile(base + ext):
                        os.remove(base + ext)
                with _LOCK:
                    job["status"] = "cancelled"
                    job["generation_time_s"] = dur
                return
            if rc != 0 or not os.path.isfile(avi):
                with _LOCK:
                    job["status"] = "failed"
                    job["error"] = f"sd-cli exit {rc}"
                    job["detail"] = "\n".join(tail.splitlines()[-12:])
                    job["generation_time_s"] = dur
                _log(f"{job_id} failed rc={rc}")
                return
            with _LOCK:
                job["status"] = "converting"
            mp4, poster = _convert(avi)
            q = urllib.parse.quote
            result = {
                "filename": os.path.basename(avi),
                "avi_url": f"/api/video/files/{q(os.path.basename(avi))}",
                "download_url": f"/api/video/files/{q(os.path.basename(avi))}?download=1",
                "size": os.path.getsize(avi),
            }
            if mp4:
                result["mp4_filename"] = os.path.basename(mp4)
                result["video_url"] = f"/api/video/files/{q(os.path.basename(mp4))}"
                result["mp4_download_url"] = f"/api/video/files/{q(os.path.basename(mp4))}?download=1"
                result["mp4_size"] = os.path.getsize(mp4)
            if poster:
                result["poster_url"] = f"/api/video/files/{q(os.path.basename(poster))}"
            with _LOCK:
                job.update(result)
                job["status"] = "done"
                job["backend"] = "Hexagon NPU (HTP v79)" if used == "npu" else (f"Oryon CPU ({job.get('threads') or 6}t)" if used == "cpu" else "Vulkan (Adreno 830)")
                job["generation_time_s"] = dur
                job["finished_at"] = int(time.time())
            _log(f"{job_id} done in {dur}s on {used}")
        except Exception as e:
            with _LOCK:
                job["status"] = "failed"
                job["error"] = str(e)
            _log(f"{job_id} error {e}")
        finally:
            init = job.pop("_init_img", None)
            if init and os.path.exists(init):
                try:
                    os.remove(init)
                except Exception:
                    pass
            job.pop("_cancel", None)
            _save_jobs()
            try:
                cb = globals().get("ON_JOB_FINISHED")
                if cb:
                    cb(_public_job(job))
            except Exception:
                pass


# ---------------- generated video files (CRUD) ----------------

_NAME_RE = re.compile(r"^[A-Za-z0-9._ -]{1,120}\.(avi|mp4|jpg|gif|webm)$", re.I)
_MIME = {".avi": "video/x-msvideo", ".mp4": "video/mp4", ".jpg": "image/jpeg", ".gif": "image/gif", ".webm": "video/webm"}


def _safe_name(name):
    name = os.path.basename(urllib.parse.unquote(name or ""))
    return name if _NAME_RE.match(name) else None


def get_video_path(name):
    n = _safe_name(name)
    if not n:
        return None, None
    p = os.path.join(VIDEO_OUT_DIR, n)
    if not os.path.isfile(p):
        return None, None
    return p, _MIME.get(os.path.splitext(n)[1].lower(), "application/octet-stream")


def list_videos():
    _ensure_dirs()
    items = []
    jobs_by_id = {}
    with _LOCK:
        for j in _JOBS.values():
            jobs_by_id[j["id"]] = j
    # Group by stem and prefer .mp4 over .avi so each video appears once
    by_stem = {}
    for fn in os.listdir(VIDEO_OUT_DIR):
        low = fn.lower()
        if not low.endswith((".avi", ".mp4")):
            continue
        stem, ext = os.path.splitext(fn)
        ext = ext.lower()
        entry = by_stem.setdefault(stem, {})
        entry[ext] = fn
    for stem, exts in by_stem.items():
        fn = exts.get(".mp4") or exts.get(".avi")
        if not fn:
            continue
        fp = os.path.join(VIDEO_OUT_DIR, fn)
        st = os.stat(fp)
        j = jobs_by_id.get(stem) or {}
        q = urllib.parse.quote(fn)
        item = {"filename": fn, "url": f"/api/video/files/{q}", "download_url": f"/api/video/files/{q}?download=1",
                "size": st.st_size, "created_at": int(st.st_mtime), "model": j.get("model"),
                "model_name": j.get("model_name"), "prompt": j.get("prompt"), "width": j.get("width"),
                "height": j.get("height"), "frames": j.get("frames"), "fps": j.get("fps")}
        if ".avi" in exts:
            item["avi_url"] = f"/api/video/files/{urllib.parse.quote(exts['.avi'])}"
        poster = os.path.join(VIDEO_OUT_DIR, stem + ".jpg")
        if os.path.isfile(poster):
            item["poster_url"] = f"/api/video/files/{urllib.parse.quote(stem + '.jpg')}"
        items.append(item)
    items.sort(key=lambda x: x["created_at"], reverse=True)
    return 200, {"videos": items}


def delete_video(name):
    n = _safe_name(name)
    if not n:
        return 400, {"error": "Invalid filename"}
    stem = os.path.splitext(n)[0]
    removed = []
    # deleting one rendition removes all siblings (.avi/.mp4/.jpg/.log/_strip*.png) so nothing is orphaned
    for ext in (".avi", ".mp4", ".jpg", ".log"):
        sp = os.path.join(VIDEO_OUT_DIR, stem + ext)
        if os.path.isfile(sp):
            os.remove(sp)
            removed.append(stem + ext)
    for extra in os.listdir(VIDEO_OUT_DIR):
        if extra.startswith(stem + "_strip") and extra.endswith(".png"):
            sp = os.path.join(VIDEO_OUT_DIR, extra)
            if os.path.isfile(sp):
                os.remove(sp)
                removed.append(extra)
    if not removed:
        return 404, {"error": "Video not found"}
    return 200, {"ok": True, "removed": removed}


def rename_video(old, new):
    o = _safe_name(old)
    if not o:
        return 400, {"error": "Invalid filename"}
    new = os.path.basename(str(new or "")).strip()
    new_stem = os.path.splitext(new)[0] if new.lower().endswith((".avi", ".mp4")) else new
    new_stem = re.sub(r"[^A-Za-z0-9._ -]", "_", new_stem).strip(" .")
    if not new_stem or len(new_stem) > 100:
        return 400, {"error": "Invalid new name"}
    o_stem = os.path.splitext(o)[0]
    if not os.path.isfile(os.path.join(VIDEO_OUT_DIR, o)):
        return 404, {"error": "Video not found"}
    if any(os.path.exists(os.path.join(VIDEO_OUT_DIR, new_stem + e)) for e in (".mp4", ".avi")):
        return 409, {"error": "A video with that name already exists"}
    renamed = {}
    for ext in (".avi", ".mp4", ".jpg", ".log"):
        src = os.path.join(VIDEO_OUT_DIR, o_stem + ext)
        if os.path.isfile(src):
            os.rename(src, os.path.join(VIDEO_OUT_DIR, new_stem + ext))
            renamed[o_stem + ext] = new_stem + ext
    with _LOCK:
        if o_stem in _JOBS:
            j = _JOBS.pop(o_stem)
            j["id"] = new_stem
            for k in ("filename", "mp4_filename"):
                if j.get(k):
                    j[k] = new_stem + os.path.splitext(j[k])[1]
            _JOBS[new_stem] = j
    _save_jobs()
    return 200, {"ok": True, "renamed": renamed}
