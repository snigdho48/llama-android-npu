#!/data/data/com.termux/files/usr/bin/python3
"""
NX789J Local AI Router + Real-Time oMLX-Style Next.js Admin UI
RedMagic 10 Pro (Snapdragon 8 Elite / Hexagon v79 NPU), llama.cpp b13574.

- Serves static Next.js export from /sdcard/Download/ai/ui/
- Real-time SSE telemetry (/api/events) & live log streaming (/api/logs/stream)
- Scans /sdcard/Download/ai/models/*.gguf on demand
- Per-model presets in /sdcard/Download/ai/models.ini (editable from UI)
- Single-model mode with idle auto-unload
- OpenAI-compatible API: /v1/models, /v1/chat/completions, /v1/completions, /health
"""

import collections
import glob
import http.client
import json
import mimetypes
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import concurrent.futures
import ssl
import urllib.error
import urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import nx_extensions as NX_EXT
except Exception as _nx_ext_err:
    NX_EXT = None
try:
    import nx_jobs as NX_JOBS
except Exception:
    NX_JOBS = None

try:
    import nx_video as NX_VIDEO
except Exception as _nx_vid_err:
    NX_VIDEO = None
try:
    import nx_cancel as NX_CANCEL
except Exception as _nx_cancel_err:
    NX_CANCEL = None

if NX_CANCEL is not None:
    NX_CANCEL.LOG_FN = lambda msg: log(msg)
if NX_VIDEO is not None and NX_JOBS is not None:
    NX_VIDEO.ON_JOB_FINISHED = lambda job: _nx_video_finished(job)

try:
    import nx_downloads as NX_DL
except Exception as _nx_dl_err:
    NX_DL = None

try:
    import nx_chatfix as NX_CHATFIX
except Exception as _nx_chatfix_err:
    NX_CHATFIX = None

import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def _nx_load_env_file():
    """Read installer settings from nx-ai.env (written by install.sh). Variables already present in
    the process environment win, so an explicit export still overrides the file."""
    base = os.environ.get("NX_AI_DIR", "/sdcard/Download/ai")
    path = os.environ.get("NX_ENV_FILE", os.path.join(base, "nx-ai.env"))
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k.startswith("NX_") and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


_nx_load_env_file()

LLAMA_HOME = os.environ.get("NX_LLAMA_HOME", "/data/local/tmp/llama/llama-b13574")
LLAMA_SERVER = f"{LLAMA_HOME}/bin/llama-server"
LLAMA_LIB = f"{LLAMA_HOME}/lib"
AI_DIR = os.environ.get("NX_AI_DIR", "/sdcard/Download/ai")
FASTCLEAR_SRC = f"{AI_DIR}/nx_fastclear.c"
FASTCLEAR_SO = f"{LLAMA_LIB}/libnx_fastclear.so"
UI_DIR = os.environ.get("NX_UI_DIR", f"{AI_DIR}/ui")
MODELS_DIR = f"{AI_DIR}/models"
IMAGE_MODELS_DIR = f"{AI_DIR}/image-models"
GENERATED_DIR = f"{AI_DIR}/generated"
IMAGE_MANIFEST_PATH = f"{IMAGE_MODELS_DIR}/image-models.json"
SD_BIN = "/data/local/tmp/sd/sd-cli"
SD_NPU_BIN = "/data/local/tmp/sd-npu/sd-cli"
SD_NPU_DIR = "/data/local/tmp/sd-npu"
IMAGE_GEN_LOCK = threading.Lock()
IMAGE_GEN_PROC_LOCK = threading.Lock()
IMAGE_GEN_PROC = None
IMAGE_GEN_CANCELED = False
IMAGE_GEN_ACTIVE = {"running": False, "model": None, "started_at": None}
SELECTED_MEDIA_LOCK = threading.Lock()
SELECTED_MEDIA_MODEL = None


def get_selected_media_model():
    with SELECTED_MEDIA_LOCK:
        return SELECTED_MEDIA_MODEL


def set_selected_media_model(mid):
    global SELECTED_MEDIA_MODEL
    with SELECTED_MEDIA_LOCK:
        SELECTED_MEDIA_MODEL = mid


# ---------------- media (image/video) generation settings ----------------
MEDIA_SETTINGS_PATH = os.path.join(AI_DIR, "media-settings.json")
MEDIA_SETTINGS_LOCK = threading.Lock()

IMAGE_SETTING_FIELDS = [
    {"key": "width", "label": "Width (px)", "hint": "256 - 1024, rounded down to a multiple of 64", "type": "number", "min": 256, "max": 1024, "step": 64},
    {"key": "height", "label": "Height (px)", "hint": "256 - 1024, rounded down to a multiple of 64", "type": "number", "min": 256, "max": 1024, "step": 64},
    {"key": "steps", "label": "Steps", "hint": "1 - 50 sampling steps", "type": "number", "min": 1, "max": 50, "step": 1},
    {"key": "cfg_scale", "label": "CFG Scale", "hint": "0 - 30 (distilled models usually use 1)", "type": "number", "min": 0, "max": 30, "step": 0.5},
    {"key": "guidance", "label": "Guidance (distilled)", "hint": "0 - 30 distilled guidance value", "type": "number", "min": 0, "max": 30, "step": 0.5},
    {"key": "strength", "label": "Img2Img Strength", "hint": "0 - 1, used when an input image is attached", "type": "number", "min": 0, "max": 1, "step": 0.05},
    {"key": "sampling_method", "label": "Sampler", "hint": "Sampling method passed to sd-cli", "type": "select",
     "options": [{"value": v, "label": v} for v in ("euler", "euler_a", "heun", "dpm2", "dpm++2m", "dpm++2s_a", "lcm", "ddim_trailing", "tcd")]},
    {"key": "threads", "label": "CPU Threads", "hint": "1 - 8 threads for sd-cli", "type": "number", "min": 1, "max": 8, "step": 1},
    {"key": "backend", "label": "Backend", "hint": "Auto = model default (NPU for NPU entries, Vulkan/CPU for others). NPU = Hexagon HTP v79. CPU = Oryon CPU only. Vulkan = Adreno GPU.", "type": "select",
     "options": [{"value": "auto", "label": "Auto (default)"}, {"value": "npu", "label": "NPU - Hexagon HTP v79"}, {"value": "cpu", "label": "CPU - Oryon cores"}, {"value": "vulkan", "label": "Vulkan - Adreno GPU"}]},
]
VIDEO_SETTING_FIELDS = [
    {"key": "width", "label": "Width (px)", "hint": "128 - 1280, rounded to a multiple of 16/32", "type": "number", "min": 128, "max": 1280, "step": 16},
    {"key": "height", "label": "Height (px)", "hint": "128 - 1280, rounded to a multiple of 16/32", "type": "number", "min": 128, "max": 1280, "step": 16},
    {"key": "frames", "label": "Frames", "hint": "5 - 121, rounded to 4n+1", "type": "number", "min": 5, "max": 121, "step": 4},
    {"key": "fps", "label": "FPS", "hint": "4 - 30", "type": "number", "min": 4, "max": 30, "step": 1},
    {"key": "steps", "label": "Steps", "hint": "1 - 50 sampling steps", "type": "number", "min": 1, "max": 50, "step": 1},
    {"key": "cfg_scale", "label": "CFG Scale", "hint": "0 - 30 (distilled models usually use 1)", "type": "number", "min": 0, "max": 30, "step": 0.5},
    {"key": "sampling_method", "label": "Sampler", "hint": "Sampling method passed to sd-cli", "type": "select",
     "options": [{"value": v, "label": v} for v in ("euler", "euler_a", "heun", "dpm2", "dpm++2m", "dpm++2s_a", "lcm", "ddim_trailing", "tcd")]},
    {"key": "threads", "label": "CPU Threads", "hint": "1 - 8 threads for sd-cli (default 6)", "type": "number", "min": 1, "max": 8, "step": 1},
    {"key": "backend", "label": "Backend", "hint": "Auto = model default (NPU for NPU entries, CPU for others). NPU = Hexagon HTP v79. CPU = Oryon CPU. Vulkan = Adreno GPU.", "type": "select",
     "options": [{"value": "auto", "label": "Auto (model default)"}, {"value": "npu", "label": "NPU - Hexagon HTP v79"}, {"value": "cpu", "label": "CPU - Oryon cores"}, {"value": "vulkan", "label": "Vulkan - Adreno GPU"}]},
]


def is_media_id(mid):
    return isinstance(mid, str) and (mid.startswith("img:") or mid.startswith("vid:"))


def load_media_settings():
    try:
        with open(MEDIA_SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def media_overrides(mid):
    with MEDIA_SETTINGS_LOCK:
        v = load_media_settings().get(mid)
    return dict(v) if isinstance(v, dict) else {}


def write_media_overrides(mid, values, reset=False):
    with MEDIA_SETTINGS_LOCK:
        data = load_media_settings()
        if reset:
            data.pop(mid, None)
        else:
            cur = dict(data.get(mid) or {})
            cur.update(values)
            data[mid] = cur
        tmp = MEDIA_SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, MEDIA_SETTINGS_PATH)


def _media_entry(mid):
    if mid.startswith("img:"):
        for e in load_image_manifest().get("models", []):
            if e.get("id") == mid:
                return "image", e
    elif mid.startswith("vid:") and NX_VIDEO:
        for e in NX_VIDEO.load_manifest().get("models", []):
            if e.get("id") == mid:
                return "video", e
    return None, None


def media_builtin_defaults(kind, entry):
    d = dict(entry.get("defaults") or {})
    if kind == "image":
        base = {"width": 512, "height": 512, "steps": 8, "cfg_scale": 1.0, "strength": 0.65,
                "sampling_method": "euler", "threads": 6, "backend": "auto"}
    else:
        base = {"width": 832, "height": 480, "frames": 33, "fps": 16, "steps": 30, "cfg_scale": 6,
                "sampling_method": "euler", "threads": 6, "backend": "cpu"}
    for k, v in base.items():
        d.setdefault(k, v)
    if kind == "image" and "guidance" not in d:
        d["guidance"] = None
    return d


def validate_media_setting(field, value):
    key = field["key"]
    if field["type"] == "select":
        v = str(value).strip().lower() if key == "backend" else str(value).strip()
        allowed = [o["value"] for o in field["options"]]
        if v not in allowed:
            raise ValueError(f"{key} must be one of {', '.join(allowed)}")
        return v
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a number")
    if key in ("cfg_scale", "guidance", "strength"):
        if not (field["min"] <= num <= field["max"]):
            raise ValueError(f"{key} must be between {field['min']} and {field['max']}")
        return round(num, 3)
    num = int(round(num))
    if not (field["min"] <= num <= field["max"]):
        raise ValueError(f"{key} must be between {field['min']} and {field['max']}")
    return num


def media_settings_response(mid):
    kind, entry = _media_entry(mid)
    if not entry:
        return 404, {"error": f"Unknown media model: {mid}"}
    fields = IMAGE_SETTING_FIELDS if kind == "image" else VIDEO_SETTING_FIELDS
    defaults = media_builtin_defaults(kind, entry)
    own = media_overrides(mid)
    keys = [f["key"] for f in fields]
    eff = {k: own.get(k, defaults.get(k)) for k in keys}
    return 200, {
        "model": mid, "media": True, "kind": kind, "name": entry.get("name") or mid,
        "fields": fields,
        "settings": eff,
        "overrides": {k: v for k, v in own.items() if k in keys},
        "defaults": {k: defaults.get(k) for k in keys},
        "sources": {k: ("model" if k in own else "builtin") for k in keys},
    }


def save_media_settings_request(req):
    mid = str(req.get("model") or "").strip()
    kind, entry = _media_entry(mid)
    if not entry:
        return 404, {"error": f"Unknown media model: {mid}"}
    fields = {f["key"]: f for f in (IMAGE_SETTING_FIELDS if kind == "image" else VIDEO_SETTING_FIELDS)}
    try:
        if req.get("reset"):
            write_media_overrides(mid, {}, reset=True)
        else:
            updates = {}
            for k, v in (req.get("settings") or {}).items():
                if k not in fields:
                    return 400, {"error": f"Setting not editable for {kind} models: {k}"}
                if v is None or str(v).strip() == "":
                    continue
                updates[k] = validate_media_setting(fields[k], v)
            if not updates:
                return 400, {"error": "No settings to save"}
            write_media_overrides(mid, updates)
    except ValueError as e:
        return 400, {"error": str(e)}
    except Exception as e:
        return 500, {"error": f"Could not write media-settings.json: {e}"}
    log(f"Saved {kind} settings for {mid}: {media_overrides(mid)}")
    notify_events()
    code, payload = media_settings_response(mid)
    payload["success"] = True
    payload["reload_required"] = False
    return code, payload


NX_VIDEO_REQ_JOBS = {}
NX_VIDEO_REC_JOBS = {}


def _nx_video_finished(job):
    try:
        if NX_JOBS is not None:
            NX_JOBS.attach_video_job(job)
    except Exception:
        pass
    try:
        jid = (job or {}).get("id")
        st = (job or {}).get("status")
        code = 200 if st == "done" else (499 if st in ("cancelled", "canceled") else 500)
        dur = float((job or {}).get("generation_time_s") or 0)
        record_request((job or {}).get("model") or "video", dur, code, {"mode": "video"})
        if NX_CANCEL is not None and jid:
            NX_CANCEL.unregister_job(jid)
        NX_VIDEO_REC_JOBS.pop(jid, None)
    except Exception:
        pass


def _nx_kill_video_later(jid):
    try:
        NX_VIDEO.cancel_job(jid)
    except Exception:
        pass


def cancel_image_generation(model_id=None):
    global IMAGE_GEN_CANCELED
    with IMAGE_GEN_PROC_LOCK:
        if model_id and IMAGE_GEN_ACTIVE.get("model") != model_id:
            return False
        p = IMAGE_GEN_PROC
        if p is None or p.poll() is not None:
            return False
        IMAGE_GEN_CANCELED = True
    try:
        os.killpg(os.getpgid(p.pid), signal.SIGTERM)
    except Exception:
        try:
            p.terminate()
        except Exception:
            pass
    for _ in range(20):
        if p.poll() is not None:
            return True
        time.sleep(0.1)
    try:
        os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass
    return True
import base64 as _base64
import random as _random
CACHE_DIR = f"{AI_DIR}/cache"
LOG_DIR = f"{AI_DIR}/logs"
PRESET_FILE = f"{AI_DIR}/models.ini"
SETTINGS_FILE = f"{AI_DIR}/router-settings.json"
ROUTER_LOG = f"{LOG_DIR}/ai-router.log"
WORKER_LOG = f"{LOG_DIR}/llama-worker.log"
BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = int(os.environ.get("NX_BACKEND_PORT", "8101"))
LISTEN_HOST = os.environ.get("NX_LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("NX_PORT", "8100"))
VERSION = "3.2-omlx-hf"

for d in (MODELS_DIR, CACHE_DIR, LOG_DIR):
    os.makedirs(d, exist_ok=True)
try:
    os.makedirs("/data/local/tmp/llama/tmp", exist_ok=True)
except Exception:
    pass

mimetypes.add_type("application/javascript; charset=utf-8", ".js")
mimetypes.add_type("application/javascript; charset=utf-8", ".mjs")
mimetypes.add_type("text/css; charset=utf-8", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("application/json; charset=utf-8", ".json")

BUILTIN_DEFAULTS = {
    "device": "HTP0",
    "n-gpu-layers": "99",
    "flash-attn": "on",
    "ubatch-size": "1024",
    "threads": "4",
    "ctx-size": "32768",
    "jinja": "true",
    "cache-prompt": "true",
    "cache-ram": "2048",
    "cache-disk": CACHE_DIR,
    "cache-disk-max-size": "4096",
    "sleep-idle-seconds": "900",
}

EDITABLE_KEYS = ["ctx-size", "device", "n-gpu-layers", "ubatch-size", "cache-ram", "threads"]
DEVICE_CHOICES = ["HTP0", "GPUOpenCL", "CPU"]

PRESET_LOCK = threading.RLock()
EVENT_LOCK = threading.Lock()
EVENT_COND = threading.Condition(EVENT_LOCK)
EVENT_SEQ = 0


def notify_events():
    global EVENT_SEQ
    with EVENT_COND:
        EVENT_SEQ += 1
        EVENT_COND.notify_all()


def log(msg):
    print(f"[router] {msg}", flush=True)


# ---------------------------------------------------------------- settings
def load_settings():
    s = {"idle_minutes": 15, "hf_token": ""}
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    try:
        s["idle_minutes"] = max(0, float(s.get("idle_minutes", 15)))
    except Exception:
        s["idle_minutes"] = 15
    return s


def save_settings(s):
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)


SETTINGS = load_settings()

def public_settings():
    out = {
        "idle_minutes": SETTINGS.get("idle_minutes", 15),
        "has_hf_token": bool(SETTINGS.get("hf_token")),
    }
    try:
        out["storage"] = storage_info()
        out["models_dir"] = out["storage"]["models_dir"]
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- global model download location
# The global "Model Download Location" (models_dir) is persisted in storage-config.json and applied
# at runtime without a restart. Derived folders:
#   mmproj : <models_dir>/mmproj
#   image  : <parent of models_dir>/image-models when models_dir ends in "models", else <models_dir>/image-models
#   video  : same rule as image, with "video-models"
# Models already installed in the default folders stay visible: scanners look in the configured
# folder first and then in the default folder.
STORAGE_CONFIG_FILE = f"{AI_DIR}/storage-config.json"
DEFAULT_MODELS_DIR = MODELS_DIR
DEFAULT_MMPROJ_DIR = f"{DEFAULT_MODELS_DIR}/mmproj"
DEFAULT_IMAGE_MODELS_DIR = IMAGE_MODELS_DIR
DEFAULT_VIDEO_MODELS_DIR = f"{AI_DIR}/video-models"
STORAGE_LOCK = threading.RLock()
_STORAGE_CFG = {"models_dir": DEFAULT_MODELS_DIR}
_STORAGE_BLOCKED = ("/", "/system", "/vendor", "/proc", "/dev", "/sys", "/acct", "/apex", "/odm",
                    "/product", "/system_ext", "/metadata", "/config", "/debug_ramdisk", "/init",
                    "/linkerconfig", "/bootstrap-apex")


class StorageConfigError(ValueError):
    pass


def _norm_dir(p):
    p = str(p or "").strip()
    p = os.path.normpath(p)
    return p.rstrip("/") or "/"


def _same_dir(a, b):
    try:
        return _norm_dir(a) == _norm_dir(b)
    except Exception:
        return a == b


def validate_storage_path(p):
    if not isinstance(p, str):
        raise StorageConfigError("models_dir must be a string")
    p = p.strip()
    if not p:
        raise StorageConfigError("Path is empty")
    if "\0" in p or "\n" in p or "\r" in p:
        raise StorageConfigError("Path contains invalid characters")
    if len(p) > 512:
        raise StorageConfigError("Path is too long")
    if not p.startswith("/"):
        raise StorageConfigError("Path must be absolute (start with /)")
    if ".." in p.split("/"):
        raise StorageConfigError("Path must not contain '..'")
    n = os.path.normpath(p).rstrip("/") or "/"
    real = os.path.realpath(n)
    for cand in (n, real):
        c = cand.rstrip("/") or "/"
        for b in _STORAGE_BLOCKED:
            if c == b or (b != "/" and c.startswith(b + "/")):
                raise StorageConfigError(f"Refusing system path: {p}")
        if c in ("/storage", "/storage/emulated", "/data", "/mnt"):
            raise StorageConfigError(f"Refusing overly broad path: {p}")
    if os.path.exists(n) and not os.path.isdir(n):
        raise StorageConfigError(f"Path exists and is not a directory: {p}")
    return n


def _derive_media_dir(models_dir, name):
    base = models_dir.rstrip("/")
    if os.path.basename(base) == "models":
        return os.path.join(os.path.dirname(base), name)
    return os.path.join(base, name)


def _storage_paths_for(cfg):
    md = cfg.get("models_dir") or DEFAULT_MODELS_DIR
    return {
        "models_dir": md,
        "mmproj_dir": cfg.get("mmproj_dir") or os.path.join(md, "mmproj"),
        "image_models_dir": cfg.get("image_models_dir") or _derive_media_dir(md, "image-models"),
        "video_models_dir": cfg.get("video_models_dir") or _derive_media_dir(md, "video-models"),
    }


def _load_storage_cfg():
    cfg = {"models_dir": DEFAULT_MODELS_DIR}
    try:
        with open(STORAGE_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k in ("models_dir", "mmproj_dir", "image_models_dir", "video_models_dir"):
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    try:
                        cfg[k] = validate_storage_path(v)
                    except StorageConfigError:
                        pass
    except Exception:
        pass
    return cfg


def _save_storage_cfg(cfg):
    tmp = STORAGE_CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, STORAGE_CONFIG_FILE)


def _ensure_writable_dir(p):
    try:
        os.makedirs(p, exist_ok=True)
    except OSError as e:
        raise StorageConfigError(f"Could not create directory {p}: {e.strerror or e}")
    probe = os.path.join(p, ".nx-write-test-%d" % os.getpid())
    try:
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
    except OSError as e:
        try:
            os.remove(probe)
        except OSError:
            pass
        raise StorageConfigError(f"Directory is not writable: {p} ({e.strerror or e})")


def apply_storage_paths():
    """Push the configured folders into every module global used by scanners and downloaders."""
    global MODELS_DIR, MMPROJ_DIR, IMAGE_MODELS_DIR, IMAGE_MANIFEST_PATH
    paths = _storage_paths_for(_STORAGE_CFG)
    MODELS_DIR = paths["models_dir"]
    MMPROJ_DIR = paths["mmproj_dir"]
    IMAGE_MODELS_DIR = paths["image_models_dir"]
    IMAGE_MANIFEST_PATH = os.path.join(IMAGE_MODELS_DIR, "image-models.json")
    try:
        if NX_DLC is not None and hasattr(NX_DLC, "set_storage_paths"):
            NX_DLC.set_storage_paths(models_dir=MODELS_DIR, mmproj_dir=MMPROJ_DIR,
                                     image_models_dir=IMAGE_MODELS_DIR, video_models_dir=paths["video_models_dir"])
    except Exception as e:
        log(f"storage: download controls update failed: {e}")
    try:
        if NX_DL is not None and hasattr(NX_DL, "set_storage_paths"):
            NX_DL.set_storage_paths(image_models_dir=IMAGE_MODELS_DIR, video_models_dir=paths["video_models_dir"])
    except Exception as e:
        log(f"storage: downloads scanner update failed: {e}")
    try:
        if NX_VIDEO is not None and hasattr(NX_VIDEO, "set_video_models_dir"):
            NX_VIDEO.set_video_models_dir(paths["video_models_dir"])
    except Exception as e:
        log(f"storage: video module update failed: {e}")
    return paths


def _dir_space(p):
    probe = p
    while probe and not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    try:
        st = os.statvfs(probe)
        return {"free": st.f_frsize * st.f_bavail, "total": st.f_frsize * st.f_blocks}
    except Exception:
        return {"free": 0, "total": 0}


def _count_models_in(d):
    try:
        return sum(1 for fn in os.listdir(d) if not fn.startswith(".") and fn.lower().endswith(".gguf") and "mmproj" not in fn.lower())
    except OSError:
        return 0


def storage_info():
    with STORAGE_LOCK:
        paths = _storage_paths_for(_STORAGE_CFG)
        cfg = dict(_STORAGE_CFG)
    sp = _dir_space(paths["models_dir"])
    scan = model_scan_dirs()
    return dict(paths, **{
        "default_models_dir": DEFAULT_MODELS_DIR,
        "default_mmproj_dir": DEFAULT_MMPROJ_DIR,
        "default_image_models_dir": DEFAULT_IMAGE_MODELS_DIR,
        "default_video_models_dir": DEFAULT_VIDEO_MODELS_DIR,
        "is_default": _same_dir(paths["models_dir"], DEFAULT_MODELS_DIR),
        "exists": os.path.isdir(paths["models_dir"]),
        "writable": os.access(paths["models_dir"], os.W_OK) if os.path.isdir(paths["models_dir"]) else False,
        "free_bytes": sp["free"],
        "total_bytes": sp["total"],
        "overrides": {k: cfg[k] for k in ("mmproj_dir", "image_models_dir", "video_models_dir") if cfg.get(k)},
        "scan_dirs": scan,
        "models_in_download_dir": _count_models_in(paths["models_dir"]),
        "config_file": STORAGE_CONFIG_FILE,
    })


def update_storage(req):
    """Validate, create, persist and apply a new global model download location."""
    global _STORAGE_CFG
    req = req or {}
    with STORAGE_LOCK:
        new = dict(_STORAGE_CFG)
        if req.get("reset") in (True, "true", 1, "1"):
            new = {"models_dir": DEFAULT_MODELS_DIR}
        else:
            if "models_dir" in req:
                new["models_dir"] = validate_storage_path(req.get("models_dir"))
            for k in ("mmproj_dir", "image_models_dir", "video_models_dir"):
                if k in req:
                    v = req.get(k)
                    if v in (None, "", "default"):
                        new.pop(k, None)
                    else:
                        new[k] = validate_storage_path(v)
            if "models_dir" not in req and not any(k in req for k in ("mmproj_dir", "image_models_dir", "video_models_dir")):
                raise StorageConfigError("Missing models_dir")
        paths = _storage_paths_for(new)
        for k in ("models_dir", "mmproj_dir", "image_models_dir", "video_models_dir"):
            _ensure_writable_dir(paths[k])
        _save_storage_cfg(new)
        _STORAGE_CFG = new
        apply_storage_paths()
    try:
        refresh_known_models()
    except Exception:
        pass
    notify_events()
    log("Model download location set to %s" % paths["models_dir"])
    return storage_info()


def model_scan_dirs():
    out = []
    for d in (MODELS_DIR, DEFAULT_MODELS_DIR):
        if d and not any(_same_dir(d, x) for x in out):
            out.append(d)
    return out


def mmproj_scan_dirs():
    out = []
    for d in (MMPROJ_DIR, MODELS_DIR, DEFAULT_MMPROJ_DIR, DEFAULT_MODELS_DIR):
        if d and not any(_same_dir(d, x) for x in out):
            out.append(d)
    return out


def image_model_dirs():
    out = []
    for d in (IMAGE_MODELS_DIR, DEFAULT_IMAGE_MODELS_DIR):
        if d and not any(_same_dir(d, x) for x in out):
            out.append(d)
    return out


def image_model_path(fn):
    """Resolve an image model file: configured image folder first, then the default folder."""
    for d in image_model_dirs():
        fp = os.path.join(d, fn)
        if os.path.exists(fp):
            return fp
    return os.path.join(IMAGE_MODELS_DIR, fn)


def init_storage():
    global _STORAGE_CFG
    with STORAGE_LOCK:
        _STORAGE_CFG = _load_storage_cfg()
        paths = _storage_paths_for(_STORAGE_CFG)
        for k in ("models_dir", "mmproj_dir"):
            try:
                os.makedirs(paths[k], exist_ok=True)
            except OSError:
                pass
        apply_storage_paths()
    if not _same_dir(paths["models_dir"], DEFAULT_MODELS_DIR):
        log(f"Model download location: {paths['models_dir']} (default {DEFAULT_MODELS_DIR} still scanned)")


# ---------------------------------------------------------------- Hugging Face & Download Manager
HF_API_BASE = "https://huggingface.co"
HF_UA = f"NX-AI-Router/{VERSION}"
_HF_SSL_CTX = ssl.create_default_context()


def _hf_headers(extra=None):
    h = {"User-Agent": HF_UA, "Accept": "application/json"}
    tok = (SETTINGS.get("hf_token") or "").strip()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    if extra:
        h.update(extra)
    return h


def _hf_get_bytes(url, timeout=20, extra_headers=None, max_bytes=None):
    req = urllib.request.Request(url, headers=_hf_headers(extra_headers))
    with urllib.request.urlopen(req, timeout=timeout, context=_HF_SSL_CTX) as resp:
        return resp.read(max_bytes) if max_bytes else resp.read()


def _hf_get_json(url, timeout=20):
    data = _hf_get_bytes(url, timeout=timeout)
    return json.loads(data.decode("utf-8", errors="replace"))


def _normalize_hf_model(item):
    rid = item.get("id") or item.get("modelId") or ""
    author = item.get("author") or (rid.split("/")[0] if "/" in rid else "")
    tags = item.get("tags") or []
    return {
        "id": rid,
        "author": author,
        "downloads": int(item.get("downloads") or 0),
        "likes": int(item.get("likes") or 0),
        "last_modified": item.get("lastModified") or item.get("createdAt") or "",
        "tags": tags[:16],
        "pipeline_tag": item.get("pipeline_tag") or "",
        "gated": bool(item.get("gated")),
        "private": bool(item.get("private")),
    }


def _hf_get_json_with_headers(url, timeout=20):
    req = urllib.request.Request(url, headers=_hf_headers())
    with urllib.request.urlopen(req, timeout=timeout, context=_HF_SSL_CTX) as resp:
        data = resp.read()
        headers = resp.headers
    return json.loads(data.decode("utf-8", errors="replace")), headers


def _hf_next_cursor(link_header):
    """Extract the cursor query param from a HF Link: <...>; rel="next" header."""
    if not link_header:
        return None
    for part in str(link_header).split(","):
        if 'rel="next"' not in part and "rel=next" not in part:
            continue
        a, b = part.find("<"), part.find(">")
        if a < 0 or b < 0:
            continue
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(part[a + 1:b]).query)
        cur = (qs.get("cursor") or [None])[0]
        if cur:
            return cur
    return None


def hf_search(q="", sort="downloads", limit=24, cursor=None):
    sort_map = {
        "downloads": "downloads",
        "likes": "likes",
        "lastModified": "lastModified",
        "trendingScore": "trendingScore",
    }
    sort_key = sort_map.get(sort, "downloads")
    try:
        limit = int(limit or 24)
    except (TypeError, ValueError):
        limit = 24
    limit = max(1, min(100, limit))
    q = (q or "").strip()
    cursor = (cursor or "").strip()
    if cursor and (len(cursor) > 4096 or not re.fullmatch(r"[A-Za-z0-9_=+/.-]+", cursor)):
        raise ValueError("Invalid pagination cursor")
    params = {"filter": "gguf", "sort": sort_key, "direction": "-1", "limit": str(limit)}
    if q:
        params["search"] = q
    if cursor:
        params["cursor"] = cursor
    url = f"{HF_API_BASE}/api/models?{urllib.parse.urlencode(params)}"
    raw, headers = _hf_get_json_with_headers(url, timeout=20)
    seen = set()
    results = []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not (x.get("id") or x.get("modelId")):
            continue
        m = _normalize_hf_model(x)
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        results.append(m)
    page_count = len(results)

    # If user typed an exact owner/repo and it wasn't top hit, try direct lookup (first page only)
    if not cursor and "/" in q and " " not in q and not any(r["id"].lower() == q.lower() for r in results):
        try:
            direct = _hf_get_json(f"{HF_API_BASE}/api/models/{urllib.parse.quote(q, safe='/')}", timeout=12)
            if isinstance(direct, dict) and (direct.get("id") or direct.get("modelId")):
                results.insert(0, _normalize_hf_model(direct))
        except Exception:
            pass

    next_cursor = _hf_next_cursor(headers.get("Link") if headers else None)
    # HF omits Link when there is no next page; also stop if the page came back empty.
    has_more = bool(next_cursor) and page_count > 0 and next_cursor != cursor
    if not has_more:
        next_cursor = None
    return {
        "results": results,
        "models": results,
        "next_cursor": next_cursor,
        "has_more": has_more,
        "page_size": limit,
        "count": len(results),
        "sort": sort_key,
        "query": q,
    }


def _strip_frontmatter(md):
    if md.startswith("---"):
        parts = md.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return md.strip()


def hf_model_detail(repo_id):
    repo_id = (repo_id or "").strip().strip("/")
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo_id):
        raise ValueError("Invalid Hugging Face repo id (expected owner/name)")
    qrepo = urllib.parse.quote(repo_id, safe="/")

    def fetch_meta():
        return _hf_get_json(f"{HF_API_BASE}/api/models/{qrepo}", timeout=20)

    def fetch_tree():
        return _hf_get_json(f"{HF_API_BASE}/api/models/{qrepo}/tree/main?recursive=true", timeout=25)

    def fetch_readme():
        try:
            raw = _hf_get_bytes(
                f"{HF_API_BASE}/{qrepo}/raw/main/README.md",
                timeout=15,
                extra_headers={"Accept": "text/plain"},
                max_bytes=24000,
            )
            return _strip_frontmatter(raw.decode("utf-8", errors="replace"))[:12000]
        except Exception:
            return ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_meta = pool.submit(fetch_meta)
        f_tree = pool.submit(fetch_tree)
        f_readme = pool.submit(fetch_readme)
        meta = f_meta.result()
        tree = f_tree.result()
        readme = f_readme.result()

    installed_files = {v["filename"].lower() for v in scan_models().values()}
    files = []
    for entry in (tree if isinstance(tree, list) else []):
        if entry.get("type") != "file":
            continue
        fpath = entry.get("path") or ""
        if not fpath.lower().endswith(".gguf"):
            continue
        bname = os.path.basename(fpath)
        lfs = entry.get("lfs") or {}
        size = int(lfs.get("size") or entry.get("size") or 0)
        q = quant_of(bname[:-5])
        is_mmproj = "mmproj" in bname.lower()
        npu_optimal = (not is_mmproj) and (q in ("Q4_0", "IQ4_NL", "IQ4_XS", "Q8_0"))
        files.append({
            "path": fpath,
            "filename": bname,
            "size": size,
            "ram_estimate": size + (0 if is_mmproj else 512 * 1024 * 1024),
            "quant": "MMPROJ" if is_mmproj else q,
            "is_mmproj": is_mmproj,
            "npu_optimal": npu_optimal,
            "sha256": lfs.get("oid"),
            "installed": bname.lower() in installed_files,
            "url": f"{HF_API_BASE}/{qrepo}/resolve/main/{urllib.parse.quote(fpath, safe='/')}",
        })
    files.sort(key=lambda x: (x["is_mmproj"], not x["npu_optimal"], x["size"]))

    card = meta.get("cardData") or {}
    tags = meta.get("tags") or []
    lic = card.get("license")
    if isinstance(lic, list):
        lic = ", ".join(str(x) for x in lic)
    if not lic:
        for t in tags:
            if isinstance(t, str) and t.startswith("license:"):
                lic = t.split(":", 1)[1]
                break

    return {
        "id": meta.get("id") or repo_id,
        "author": meta.get("author") or repo_id.split("/")[0],
        "downloads": int(meta.get("downloads") or 0),
        "likes": int(meta.get("likes") or 0),
        "last_modified": meta.get("lastModified") or "",
        "pipeline_tag": meta.get("pipeline_tag") or "",
        "license": lic or "",
        "gated": bool(meta.get("gated")),
        "tags": tags[:24],
        "readme": readme,
        "files": files,
    }


class DownloadManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = {}
        self.cancel_flags = {}
        self.seq = 0

    def list(self):
        with self.lock:
            items = list(self.jobs.values())
        items.sort(key=lambda x: x["started_at"], reverse=True)
        return items[:20]

    def start(self, repo_id=None, filename=None, url=None):
        if repo_id and filename:
            repo_id = repo_id.strip().strip("/")
            if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo_id):
                raise ValueError("Invalid repo_id")
            clean_rel = filename.strip().lstrip("/")
            bname = os.path.basename(clean_rel)
            if not bname.lower().endswith(".gguf"):
                raise ValueError("Filename must end with .gguf")
            dl_url = f"{HF_API_BASE}/{urllib.parse.quote(repo_id, safe='/')}/resolve/main/{urllib.parse.quote(clean_rel, safe='/')}"
        elif url:
            dl_url = url.strip()
            if not re.match(r"^https?://", dl_url, re.I):
                raise ValueError("URL must start with http:// or https://")
            parsed_path = urllib.parse.urlparse(dl_url).path
            bname = os.path.basename(filename.strip() if filename else urllib.parse.unquote(parsed_path))
            if not bname.lower().endswith(".gguf"):
                raise ValueError("Target filename must end with .gguf")
            repo_id = repo_id or ""
        else:
            raise ValueError("Provide repo_id + filename, or a direct GGUF url")

        if not bname or "/" in bname or chr(92) in bname or ".." in bname:
            raise ValueError("Invalid target filename")

        with self.lock:
            for j in self.jobs.values():
                if j["basename"].lower() == bname.lower() and j["status"] == "downloading":
                    return dict(j)
            self.seq += 1
            jid = f"dl-{self.seq}-{int(time.time())}"
            job = {
                "id": jid,
                "repo_id": repo_id or "",
                "filename": filename or bname,
                "basename": bname,
                "url": dl_url,
                "status": "downloading",
                "downloaded": 0,
                "total": 0,
                "speed_bps": 0,
                "eta_s": None,
                "error": None,
                "started_at": time.time(),
                "updated_at": time.time(),
            }
            self.jobs[jid] = job
            ev = threading.Event()
            self.cancel_flags[jid] = ev

        notify_events()
        threading.Thread(target=self._run, args=(jid, ev), daemon=True).start()
        return dict(job)

    def cancel(self, jid):
        with self.lock:
            ev = self.cancel_flags.get(jid)
            job = self.jobs.get(jid)
            if not job:
                return False
            if ev:
                ev.set()
            if job["status"] == "downloading":
                job["status"] = "canceled"
                job["updated_at"] = time.time()
        notify_events()
        return True

    def _run(self, jid, cancel_ev):
        with self.lock:
            job = self.jobs[jid]
            bname = job["basename"]
            dl_url = job["url"]
        final_path = os.path.join(MODELS_DIR, bname)
        part_path = final_path + ".part"
        try:
            existing = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
            headers = {"Accept": "*/*"}
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"
            req = urllib.request.Request(dl_url, headers=_hf_headers(headers))
            with urllib.request.urlopen(req, timeout=30, context=_HF_SSL_CTX) as resp:
                status = getattr(resp, "status", 200)
                if status == 206:
                    mode = "ab"
                    downloaded = existing
                    cr = resp.headers.get("Content-Range", "")
                    m = re.search(r"/(\d+)$", cr)
                    total = int(m.group(1)) if m else existing + int(resp.headers.get("Content-Length") or 0)
                else:
                    mode = "wb"
                    downloaded = 0
                    total = int(resp.headers.get("Content-Length") or 0)

                with self.lock:
                    job["downloaded"] = downloaded
                    job["total"] = total
                    job["updated_at"] = time.time()
                notify_events()

                t_last = time.monotonic()
                bytes_last = downloaded
                with open(part_path, mode) as out:
                    while True:
                        if cancel_ev.is_set():
                            raise RuntimeError("__CANCELED__")
                        chunk = resp.read(262144)
                        if not chunk:
                            break
                        out.write(chunk)
                        downloaded += len(chunk)
                        now = time.monotonic()
                        dt = now - t_last
                        if dt >= 0.5:
                            speed = (downloaded - bytes_last) / dt
                            rem = max(0, total - downloaded) if total > 0 else 0
                            eta = round(rem / speed, 1) if (speed > 0 and total > 0) else None
                            with self.lock:
                                job["downloaded"] = downloaded
                                job["total"] = total
                                job["speed_bps"] = int(speed)
                                job["eta_s"] = eta
                                job["updated_at"] = time.time()
                            notify_events()
                            t_last = now
                            bytes_last = downloaded

            if cancel_ev.is_set():
                raise RuntimeError("__CANCELED__")

            os.replace(part_path, final_path)
            with self.lock:
                job["downloaded"] = downloaded
                job["total"] = max(total, downloaded)
                job["speed_bps"] = 0
                job["eta_s"] = 0
                job["status"] = "done"
                job["updated_at"] = time.time()
            log(f"Download complete: {bname} ({downloaded} bytes)")
            refresh_known_models()
            notify_events()
        except urllib.error.HTTPError as e:
            msg = f"HTTP {e.code}: {e.reason}"
            if e.code in (401, 403):
                msg += " (gated model — add your Hugging Face token in Settings)"
            with self.lock:
                job["status"] = "error"
                job["error"] = msg
                job["speed_bps"] = 0
                job["updated_at"] = time.time()
            log(f"Download failed for {bname}: {msg}")
            notify_events()
        except Exception as e:
            if str(e) == "__CANCELED__" or cancel_ev.is_set():
                try:
                    if os.path.isfile(part_path):
                        os.remove(part_path)
                except Exception:
                    pass
                with self.lock:
                    job["status"] = "canceled"
                    job["speed_bps"] = 0
                    job["updated_at"] = time.time()
                log(f"Download canceled: {bname}")
            else:
                with self.lock:
                    job["status"] = "error"
                    job["error"] = str(e)
                    job["speed_bps"] = 0
                    job["updated_at"] = time.time()
                log(f"Download failed for {bname}: {e}")
            notify_events()


DOWNLOADS = DownloadManager()


# ---- NX download controls (pause/resume/retry, per-download speed limit, max concurrent) ----
try:
    import nx_dl_controls as NX_DLC
except Exception as _e:  # pragma: no cover
    NX_DLC = None
    print("nx_dl_controls unavailable:", _e, flush=True)

if NX_DLC is not None:
    _DLC_LEGACY_CANCEL = DOWNLOADS.cancel

    def _dlc_start(repo_id=None, filename=None, url=None, speed_limit=None):
        return NX_DLC.start_managed(repo_id=repo_id, filename=filename, url=url, speed_limit=speed_limit)

    def _dlc_cancel(jid):
        if NX_DLC.cancel_managed(jid):
            return True
        return _DLC_LEGACY_CANCEL(jid)

    def _dlc_list():
        return NX_DLC.list_managed()

    DOWNLOADS.start = _dlc_start
    DOWNLOADS.cancel = _dlc_cancel
    DOWNLOADS.list = _dlc_list

# Apply the persisted global model download location (storage-config.json) to all scanners/downloaders.
try:
    init_storage()
except Exception as _e:
    print("storage config init failed:", _e, flush=True)


def models_dir_signature():
    sig = []
    for d in model_scan_dirs():
        if not os.path.isdir(d):
            continue
        try:
            for fn in sorted(os.listdir(d)):
                if fn.startswith(".") or not fn.lower().endswith(".gguf"):
                    continue
                full = os.path.join(d, fn)
                try:
                    st = os.stat(full)
                    if os.path.isfile(full):
                        sig.append((d, fn, st.st_size, int(st.st_mtime)))
                except OSError:
                    continue
        except OSError:
            pass
    return tuple(sig)


def refresh_known_models():
    global KNOWN_MODELS
    models = scan_models()
    with KNOWN_LOCK:
        added = sorted(set(models) - KNOWN_MODELS)
        removed = sorted(KNOWN_MODELS - set(models))
        KNOWN_MODELS = set(models)
    return models, added, removed



# ---------------------------------------------------------------- presets (models.ini)
def parse_presets():
    defaults = dict(BUILTIN_DEFAULTS)
    sections = {}
    if not os.path.isfile(PRESET_FILE):
        return defaults, sections
    current = None
    with PRESET_LOCK:
        with open(PRESET_FILE, "r", encoding="utf-8", errors="ignore") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith(";") or line.startswith("#"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    current = line[1:-1].strip()
                    sections.setdefault(current, {})
                    continue
                if "=" in line and current is not None:
                    k, v = line.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if current == "*":
                        defaults[k] = v
                    else:
                        sections[current][k] = v
    return defaults, sections


def effective_config(mid):
    defaults, sections = parse_presets()
    cfg = dict(defaults)
    cfg.update(sections.get(mid, {}))
    return cfg, sections.get(mid, {})


def _atomic_write_text(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def update_preset(section, updates, deletes=()):
    with PRESET_LOCK:
        if os.path.isfile(PRESET_FILE):
            shutil.copy2(PRESET_FILE, PRESET_FILE + ".bak")
            with open(PRESET_FILE, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.read().splitlines()
        else:
            lines = ["version = 1", "", "[*]"]

        start = None
        end = len(lines)
        cur = None
        for i, raw in enumerate(lines):
            s = raw.strip()
            if s.startswith("[") and s.endswith("]"):
                name = s[1:-1].strip()
                if start is not None and cur == section:
                    end = i
                    break
                cur = name
                if name == section and start is None:
                    start = i
        if start is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.append(f"[{section}]")
            start = len(lines) - 1
            end = len(lines)

        remaining = dict(updates)
        out = []
        for i in range(start + 1, end):
            s = lines[i].strip()
            if s and not s.startswith((";", "#")) and "=" in s:
                k = s.split("=", 1)[0].strip()
                if k in deletes:
                    continue
                if k in remaining:
                    out.append(f"{k} = {remaining.pop(k)}")
                    continue
            out.append(lines[i])
        tail = []
        while out and not out[-1].strip():
            tail.insert(0, out.pop())
        for k, v in remaining.items():
            out.append(f"{k} = {v}")
        if tail:
            out.extend(tail)
        elif end < len(lines):
            out.append("")
        new_lines = lines[: start + 1] + out + lines[end:]
        _atomic_write_text(PRESET_FILE, "\n".join(new_lines) + "\n")


def validate_setting(key, value):
    v = str(value).strip()
    if key == "device":
        m = {
            "htp0": "HTP0", "htp": "HTP0",
            "opencl": "GPUOpenCL", "gpuopencl": "GPUOpenCL", "gpu": "GPUOpenCL",
            "cpu": "CPU", "none": "CPU",
        }
        if v.lower() not in m:
            raise ValueError(f"device must be one of HTP0, GPUOpenCL, CPU (got {v!r})")
        return m[v.lower()]
    ranges = {
        "ctx-size": (256, 262144),
        "n-gpu-layers": (0, 999),
        "ubatch-size": (1, 8192),
        "cache-ram": (0, 16384),
        "threads": (1, 8),
    }
    if key in ranges:
        try:
            n = int(v)
        except Exception:
            raise ValueError(f"{key} must be an integer (got {v!r})")
        lo, hi = ranges[key]
        if not (lo <= n <= hi):
            raise ValueError(f"{key} must be between {lo} and {hi} (got {n})")
        return str(n)
    raise ValueError(f"Unknown setting: {key}")


# ---------------------------------------------------------------- models
def quant_of(mid):
    m = re.findall(r"(IQ\d(?:_[A-Z0-9]+)*|Q\d(?:_[A-Z0-9]+)*|BF16|F16|F32)", mid, re.I)
    return m[-1].upper() if m else "GGUF"


def scan_models():
    models = {}
    _, sections = parse_presets()
    for scan_dir in model_scan_dirs():
      if not os.path.isdir(scan_dir):
        continue
      for fn in sorted(os.listdir(scan_dir)):
        if not fn.startswith(".") and fn.lower().endswith(".gguf") and "mmproj" not in fn.lower():
            full = os.path.join(scan_dir, fn)
            if os.path.isfile(full) and fn[:-5] not in models:
                  mid = fn[:-5]
                  st = os.stat(full)
                  models[mid] = {
                      "id": mid,
                      "filename": fn,
                      "path": full,
                      "size": st.st_size,
                      "created": int(st.st_mtime),
                      "configured": mid in sections,
                  }
    return models


MMPROJ_DIR = f"{MODELS_DIR}/mmproj"


def find_mmproj_for(mid, cfg=None):
    # Per-model opt-out: "mmproj = none" (or off/false/0) in models.ini skips the vision
    # projector for that model, e.g. for text-only loading of very large models.
    if cfg and str(cfg.get("mmproj", "")).strip().lower() in ("none", "off", "false", "0", "no"):
        return None
    if cfg and cfg.get("mmproj"):
        p = str(cfg.get("mmproj"))
        if os.path.isfile(p):
            return p
    low = (mid or "").lower()
    candidates = []
    if ("qwen3.5" in low or "qwen-3.5" in low) and "0.8b" in low:
        candidates += ["mmproj-qwen3.5-0.8b.gguf", "mmproj-Qwen3.5-0.8B-Q8_0.gguf", "mmproj-Qwen3.5-0.8B-BF16.gguf"]
    elif ("qwen3.5" in low or "qwen-3.5" in low) and "4b" in low:
        candidates += ["mmproj-qwen3.5-4b.gguf"]
    elif (("qwen3.5" in low or "qwen-3.5" in low or "deepseek-v4" in low or "defiant-fable" in low) and "9b" in low):
        candidates += ["mmproj-qwen3.5-9b.gguf"]
    elif "gemma-4" in low and "e2b" in low:
        candidates += ["mmproj-gemma-4-e2b.gguf"]
    elif ("qwen3.8" in low or "cold-fusion" in low) and "27b" in low:
        candidates += ["mmproj-qwen3.8-27b.gguf"]
    for folder in mmproj_scan_dirs():
        if not os.path.isdir(folder):
            continue
        for c in candidates:
            fp = os.path.join(folder, c)
            if os.path.isfile(fp) and os.path.getsize(fp) > 1024:
                return fp
    return None


def resolve_model(mid, models=None):
    models = models if models is not None else scan_models()
    if mid in models:
        return mid
    mid_s = urllib.parse.unquote(str(mid or "")).strip()
    mid_plus = mid_s.replace(" ", "+")
    for k, v in models.items():
        if mid_s in (v["filename"], v["path"]) or mid_plus in (v["filename"], v["path"]) or k.lower() in (mid_s.lower(), mid_plus.lower()):
            return k
    return None


# ---------------------------------------------------------------- system stats & telemetry
def read_meminfo():
    info = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                parts = v.strip().split()
                if parts:
                    info[k.strip()] = int(parts[0]) * 1024
    except Exception:
        pass
    return info


def read_swaps():
    devices = []
    try:
        with open("/proc/swaps", "r") as f:
            lines = f.read().splitlines()[1:]
        for line in lines:
            parts = line.split()
            if len(parts) >= 5:
                path = parts[0]
                kind = "zram" if "zram" in path else parts[1]
                total = int(parts[2]) * 1024
                used = int(parts[3]) * 1024
                prio = int(parts[4])
                devices.append({
                    "path": path,
                    "kind": kind,
                    "total": total,
                    "used": used,
                    "priority": prio,
                })
    except Exception:
        pass
    return devices


def read_gpu_info():
    busy_pct = None
    freq_mhz = None
    try:
        with open("/sys/class/kgsl/kgsl-3d0/gpubusy", "r") as f:
            parts = f.read().strip().split()
        if len(parts) >= 2:
            busy, total = int(parts[0]), int(parts[1])
            if total > 0:
                busy_pct = round(max(0.0, min(100.0, (busy / total) * 100.0)), 1)
    except Exception:
        pass
    try:
        with open("/sys/class/kgsl/kgsl-3d0/gpuclk", "r") as f:
            hz = int(f.read().strip())
        if hz > 0:
            freq_mhz = round(hz / 1_000_000)
    except Exception:
        pass
    return {"busy_pct": busy_pct, "freq_mhz": freq_mhz}


def read_battery_info():
    temp_c = None
    pct = None
    try:
        with open("/sys/class/power_supply/battery/temp", "r") as f:
            raw = float(f.read().strip())
        temp_c = round(raw / 10.0 if raw > 100 else raw, 1)
    except Exception:
        pass
    try:
        with open("/sys/class/power_supply/battery/capacity", "r") as f:
            pct = int(float(f.read().strip()))
    except Exception:
        pass
    return {"temp_c": temp_c, "percent": pct}


def read_storage_info():
    try:
        st = os.statvfs(AI_DIR)
        total = st.f_frsize * st.f_blocks
        free = st.f_frsize * st.f_bavail
        used = max(0, total - free)
        return {"total": total, "free": free, "used": used}
    except Exception:
        return {"total": 0, "free": 0, "used": 0}


def load_image_manifest():
    cands = [IMAGE_MANIFEST_PATH] + [os.path.join(d, "image-models.json") for d in image_model_dirs()]
    for p in cands:
        try:
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            continue
    return {"models": []}


def scan_image_models():
    manifest = load_image_manifest()
    out = []
    for entry in manifest.get("models", []):
        req_files = entry.get("required_files") or []
        ready_count = 0
        downloading = False
        total_bytes = 0
        missing = []
        for fn in req_files:
            fp = image_model_path(fn)
            pp = fp + ".part"
            if os.path.isfile(fp) and os.path.getsize(fp) > 1024:
                ready_count += 1
                total_bytes += os.path.getsize(fp)
            else:
                missing.append(fn)
                if os.path.isfile(pp):
                    downloading = True
                    total_bytes += os.path.getsize(pp)
        ready = len(req_files) > 0 and ready_count == len(req_files)
        is_running = IMAGE_GEN_ACTIVE.get("running") and IMAGE_GEN_ACTIVE.get("model") == entry.get("id")
        out.append({
            "id": entry.get("id"),
            "name": entry.get("name") or entry.get("id"),
            "filename": req_files[0] if req_files else entry.get("id"),
            "type": "image",
            "mode": entry.get("mode", "img2img"),
            "param_size": entry.get("param_size"),
            "uncensored": bool(entry.get("uncensored", False)),
            "description": entry.get("description", ""),
            "size": total_bytes,
            "quant": ("FP8" if (req_files and "fp8" in req_files[0].lower()) else (re.search(r"(IQ4_NL|Q\d_K(?:_[SM])?|Q\d_\d|F16)", req_files[0], re.I).group(1).upper() if (req_files and re.search(r"(IQ4_NL|Q\d_K(?:_[SM])?|Q\d_\d|F16)", req_files[0], re.I)) else ("GGUF" if (req_files and req_files[0].endswith(".gguf")) else "Safetensors"))),
            "configured": bool(media_overrides(entry.get("id"))),
            "device": entry.get("device") or ("Hexagon NPU (HTP v79)" if (entry.get("defaults") or {}).get("backend") == "npu" else "Vulkan (Adreno 830)"),
            "ctx_size": None,
            "n_gpu_layers": None,
            "ubatch_size": None,
            "cache_ram": None,
            "threads": None,
            "ram_estimate": total_bytes,
            "ready": ready,
            "downloading": downloading,
            "missing_files": missing,
            "defaults": entry.get("defaults") or {},
            "args": entry.get("args") or {},
            "selected": get_selected_media_model() == entry.get("id"),
            "resident": False,
            "status": "loaded" if is_running else "unloaded",
        })
    return out



# ---------------------------------------------------------------- external .part download detection
# Downloads started outside NX-AI (e.g. curl on the phone) write <file>.part. Detect the ones that
# are actively growing / held open and report them in the Downloads tab.
PART_ACTIVE_WINDOW_S = 180
_PART_SEEN = {}  # path -> (last_size, last_change_time)


def _open_part_paths():
    """Paths of *.part files currently held open by any process (via /proc/*/fd)."""
    opened = set()
    try:
        pids = os.listdir("/proc")
    except OSError:
        return opened
    for pid in pids:
        if not pid.isdigit():
            continue
        fdd = "/proc/%s/fd" % pid
        try:
            fds = os.listdir(fdd)
        except OSError:
            continue
        for fd in fds:
            try:
                tgt = os.readlink(os.path.join(fdd, fd))
            except OSError:
                continue
            if tgt.endswith(".part"):
                opened.add(os.path.realpath(tgt))
    return opened


def _curl_cmdlines():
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
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if "curl" in cmd or "wget" in cmd or "aria2" in cmd:
            out.append(cmd)
    return out


# ------------------------------------------------ external .part speed / total size
# External downloads (curl/wget/aria2c/python started outside NX-AI) only leave a growing
# <file>.part on disk. Estimate live speed from size samples, and find the total size from a
# sidecar file or from the source URL in the downloader's command line (HTTP HEAD / range GET,
# done in a background thread so the API never blocks).
_EXT_LOCK = threading.Lock()
_EXT_SPEED = {}    # path -> {"samples": deque[(mono_ts, size)], "last_change": mono_ts}
_EXT_TOTAL = {}    # path -> {"url": str, "total": int, "pending": bool, "fails": int, "next_try": mono_ts}
_EXT_URL_RE = re.compile(r"https?://[^\s'\"<>]+")
EXT_SPEED_WINDOW_S = 12.0
EXT_SPEED_STALL_S = 10.0


def _ext_speed(path, size, now):
    with _EXT_LOCK:
        ent = _EXT_SPEED.get(path)
        if ent is None:
            ent = {"samples": collections.deque(maxlen=16), "last_change": now}
            _EXT_SPEED[path] = ent
        s = ent["samples"]
        if not s:
            s.append((now, size))
        elif size != s[-1][1]:
            if size < s[-1][1]:
                s.clear()  # file truncated / restarted
            s.append((now, size))
            ent["last_change"] = now
        elif now - s[-1][0] >= 0.5:
            s.append((now, size))
        # drop samples older than the window, keeping one anchor at/just before it
        while len(s) > 2 and now - s[1][0] > EXT_SPEED_WINDOW_S:
            s.popleft()
        if now - ent["last_change"] > EXT_SPEED_STALL_S:
            return 0
        if len(s) < 2:
            return 0
        dt = s[-1][0] - s[0][0]
        db = s[-1][1] - s[0][1]
        if dt <= 0.2 or db <= 0:
            return 0
        return max(0, int(db / dt))


def _ext_sidecar_total(path):
    meta = path + ".meta"
    try:
        if os.path.isfile(meta) and os.path.getsize(meta) < 65536:
            with open(meta, "r", errors="replace") as f:
                raw = f.read().strip()
            val = None
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict):
                    for k in ("total", "size", "total_bytes", "content_length", "expected"):
                        if obj.get(k):
                            val = obj.get(k)
                            break
                elif isinstance(obj, (int, float)):
                    val = obj
            except ValueError:
                val = raw
            if val is not None and str(val).strip().isdigit() and int(str(val).strip()) > 0:
                return int(str(val).strip())
    except OSError:
        pass
    try:
        sz = path + ".size"
        if os.path.isfile(sz) and os.path.getsize(sz) < 4096:
            with open(sz, "r", errors="replace") as f:
                raw = f.read().strip()
            if raw.isdigit() and int(raw) > 0:
                return int(raw)
    except OSError:
        pass
    return 0


def _ext_pids_holding(path):
    """PIDs that currently have this .part file open."""
    real = os.path.realpath(path)
    pids = []
    try:
        allp = os.listdir("/proc")
    except OSError:
        return pids
    for pid in allp:
        if not pid.isdigit():
            continue
        fdd = "/proc/%s/fd" % pid
        try:
            fds = os.listdir(fdd)
        except OSError:
            continue
        for fd in fds:
            try:
                tgt = os.readlink(os.path.join(fdd, fd))
            except OSError:
                continue
            if tgt.endswith(".part") and (tgt == path or os.path.realpath(tgt) == real):
                pids.append(pid)
                break
    return pids


def _ext_read_cmdline(pid):
    try:
        with open("/proc/%s/cmdline" % pid, "rb") as f:
            return f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        return ""


def _ext_find_url(path):
    """Find the source URL of the process downloading this .part file, if visible."""
    fn = os.path.basename(path)
    base = fn[:-5] if fn.endswith(".part") else fn
    holders = []   # cmdlines of processes holding the .part open (and their parents)
    named = []     # cmdlines of downloader processes that mention the file name
    for pid in _ext_pids_holding(path):
        holders.append(_ext_read_cmdline(pid))
        try:
            with open("/proc/%s/stat" % pid, "r") as f:
                ppid = f.read().rsplit(")", 1)[1].split()[1]
            if ppid.isdigit() and ppid != "1":
                pc = _ext_read_cmdline(ppid)
                if fn in pc or base in pc:
                    holders.append(pc)
        except (OSError, IndexError):
            pass
    try:
        allp = os.listdir("/proc")
    except OSError:
        allp = []
    for pid in allp:
        if not pid.isdigit():
            continue
        cmd = _ext_read_cmdline(pid)
        if not cmd or "http" not in cmd:
            continue
        if (fn in cmd or base in cmd) and re.search(r"curl|wget|aria2|python|fetch", cmd):
            named.append(cmd)
    fallback = ""
    for cmd in holders + named:
        if not cmd:
            continue
        urls = [u.rstrip(" '\"),;\\") for u in _EXT_URL_RE.findall(cmd)]
        for u in urls:
            tail = urllib.parse.unquote(urllib.parse.urlparse(u).path.rsplit("/", 1)[-1])
            if tail and (tail == base or tail == fn):
                return u
        if urls and not fallback:
            fallback = urls[-1]
    return fallback


def _ext_probe_total(url):
    """Return remote size in bytes via HEAD, falling back to a Range GET. 0 if unknown."""
    hdrs = {"User-Agent": "NX-AI-router/1.0", "Accept-Encoding": "identity"}
    try:
        req = urllib.request.Request(url, method="HEAD", headers=hdrs)
        with urllib.request.urlopen(req, timeout=5) as resp:
            cl = resp.headers.get("Content-Length")
            enc = (resp.headers.get("Content-Encoding") or "").lower()
            if cl and str(cl).strip().isdigit() and int(cl) > 0 and enc in ("", "identity"):
                return int(cl)
    except Exception:
        pass
    try:
        h2 = dict(hdrs)
        h2["Range"] = "bytes=0-0"
        req = urllib.request.Request(url, headers=h2)
        resp = urllib.request.urlopen(req, timeout=5)
        try:
            cr = resp.headers.get("Content-Range") or ""
            m = re.search(r"/\s*(\d+)\s*$", cr)
            if m and int(m.group(1)) > 0:
                return int(m.group(1))
            if getattr(resp, "status", None) == 200:
                cl = resp.headers.get("Content-Length")
                if cl and str(cl).strip().isdigit() and int(cl) > 0:
                    return int(cl)
        finally:
            resp.close()
    except Exception:
        pass
    return 0


def _ext_total_worker(path, url):
    total = _ext_probe_total(url)
    with _EXT_LOCK:
        ent = _EXT_TOTAL.setdefault(path, {})
        ent["pending"] = False
        if total > 0:
            ent["total"] = total
            ent["fails"] = 0
        else:
            fails = int(ent.get("fails") or 0) + 1
            ent["fails"] = fails
            ent["next_try"] = time.monotonic() + min(600.0, 15.0 * (2 ** min(fails - 1, 6)))


def _ext_total(path):
    """Best-known total size for an external .part download (0 if unknown). Never blocks on network."""
    side = _ext_sidecar_total(path)
    if side > 0:
        return side, ""
    now = time.monotonic()
    with _EXT_LOCK:
        ent = _EXT_TOTAL.get(path)
        if ent and ent.get("total"):
            return int(ent["total"]), ent.get("url") or ""
        url = (ent or {}).get("url") or ""
        busy = bool(ent and ent.get("pending"))
        waiting = bool(ent and now < float(ent.get("next_try") or 0))
        discover_wait = bool(ent and now < float(ent.get("next_discover") or 0))
    if not url and not discover_wait:
        url = _ext_find_url(path)
        with _EXT_LOCK:
            ent = _EXT_TOTAL.setdefault(path, {})
            if url:
                ent["url"] = url
            else:
                ent["next_discover"] = now + 5.0
    if url and not busy and not waiting:
        with _EXT_LOCK:
            ent = _EXT_TOTAL.setdefault(path, {})
            if ent.get("pending") or ent.get("total"):
                return int(ent.get("total") or 0), url
            ent["pending"] = True
        threading.Thread(target=_ext_total_worker, args=(path, url), daemon=True).start()
    return 0, url


def _ext_prune(live_paths):
    for cache in (_EXT_SPEED, _EXT_TOTAL):
        with _EXT_LOCK:
            for p in list(cache):
                if p not in live_paths and not os.path.exists(p):
                    cache.pop(p, None)


def scan_external_part_downloads(existing=None):
    """Return download entries for active .part files in models/, models/mmproj/, image-models/, video-models/."""
    now = time.time()
    roots = []
    _vid_dir = _storage_paths_for(_STORAGE_CFG)["video_models_dir"]
    for _cat, _dirs in (("text", model_scan_dirs()),
                        ("mmproj", [d for d in mmproj_scan_dirs() if os.path.basename(d.rstrip("/")) == "mmproj"]),
                        ("image", image_model_dirs()),
                        ("video", [_vid_dir, DEFAULT_VIDEO_MODELS_DIR])):
        for _d in _dirs:
            if not any(c == _cat and _same_dir(_d, x) for c, x in roots):
                roots.append((_cat, _d))
    known = set()
    for j in existing or []:
        # Only skip .part files already tracked as an in-progress download (finished catalog
        # entries for the same name must not hide a new active .part).
        if str(j.get("status")) not in ("downloading", "queued"):
            continue
        for k in ("basename", "filename"):
            v = j.get(k)
            if v:
                known.add(os.path.basename(str(v)).lower())
        pth = j.get("path")
        if pth:
            known.add(os.path.basename(str(pth)).lower())
    opened = None
    curls = None
    items = []
    seen_paths = set()
    for category, root in roots:
        if not os.path.isdir(root):
            continue
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for fn in names:
            if not fn.endswith(".part"):
                continue
            path = os.path.join(root, fn)
            if not os.path.isfile(path):
                continue
            base = fn[:-5]
            if base.lower() in known or fn.lower() in known:
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            size = st.st_size
            prev = _PART_SEEN.get(path)
            if prev is None or prev[0] != size:
                _PART_SEEN[path] = (size, now if prev is not None else st.st_mtime)
            last_change = _PART_SEEN[path][1]
            active = (now - st.st_mtime) <= PART_ACTIVE_WINDOW_S or (now - last_change) <= PART_ACTIVE_WINDOW_S
            if not active:
                if opened is None:
                    opened = _open_part_paths()
                active = os.path.realpath(path) in opened
            if not active:
                if curls is None:
                    curls = _curl_cmdlines()
                active = any(fn in c for c in curls)
            if not active:
                continue
            seen_paths.add(path)
            final_exists = os.path.isfile(os.path.join(root, base))
            try:
                speed = _ext_speed(path, size, time.monotonic())
            except Exception:
                speed = 0
            try:
                total, src_url = _ext_total(path)
            except Exception:
                total, src_url = 0, ""
            if total > 0 and size > total:
                total = 0  # stale sidecar / wrong URL; don't report nonsense
            percent = round(min(100.0, size * 100.0 / total), 1) if total > 0 else 0
            eta = round((total - size) / speed, 1) if (total > size and speed > 0) else None
            items.append({
                "id": "part-" + category + "-" + fn,
                "repo_id": "",
                "filename": base,
                "basename": base,
                "url": src_url or "",
                "status": "downloading",
                "downloaded": int(size),
                "total": int(total),
                "percent": percent,
                "speed_bps": int(speed),
                "eta_s": eta,
                "error": None,
                "started_at": st.st_ctime if hasattr(st, "st_ctime") else st.st_mtime,
                "updated_at": st.st_mtime,
                "source": "external",
                "group": category,
                "category": category,
                "external": True,
                "cancelable": False,
                "path": path,
                "final_exists": final_exists,
            })
    for pth in list(_PART_SEEN):
        if pth not in seen_paths and not os.path.exists(pth):
            _PART_SEEN.pop(pth, None)
    _ext_prune(seen_paths)
    return items


def downloads_with_external_parts(payload):
    """Merge active external .part downloads into an /api/downloads payload (no duplicates)."""
    payload = _downloads_merge_external_parts(payload)
    if NX_DLC is not None:
        try:
            payload = NX_DLC.enrich(payload)
        except Exception as e:
            log(f"download controls enrich failed: {e}")
    return payload


def _downloads_merge_external_parts(payload):
    if not isinstance(payload, dict):
        payload = {"downloads": list(payload or [])}
    lst = list(payload.get("downloads") or [])
    extra = scan_external_part_downloads(lst)
    if extra:
        lst = extra + lst
        counts = {}
        for j in lst:
            counts[j.get("status")] = counts.get(j.get("status"), 0) + 1
        payload = dict(payload)
        payload["downloads"] = lst
        payload["counts"] = counts
    return payload


def active_downloads_count():
    cnt = 0
    try:
        for d in DOWNLOADS.list():
            if d.get("status") == "downloading":
                cnt += 1
    except Exception:
        pass
    try:
        for _imd in image_model_dirs():
            if os.path.isdir(_imd):
                for fn in os.listdir(_imd):
                    if fn.endswith(".part"):
                        cnt += 1
    except Exception:
        pass
    try:
        known = list(DOWNLOADS.list())
        if NX_DL is not None:
            try:
                known += list(NX_DL.all_downloads(DOWNLOADS.list()).get("downloads") or [])
            except Exception:
                pass
        ext = scan_external_part_downloads(known)
        # image .part files were already counted above; only add non-image external parts
        cnt += sum(1 for e in ext if e.get("category") != "image")
    except Exception:
        pass
    return cnt


def run_image_generation(req):
    model_id = req.get("model")
    prompt = (req.get("prompt") or "").strip()
    if not prompt:
        return 400, {"error": "Prompt is required"}
    if not os.path.isfile(SD_BIN):
        return 503, {"error": f"sd-cli binary not installed at {SD_BIN}"}

    manifest_models = scan_image_models()
    target = next((m for m in manifest_models if m["id"] == model_id), None)
    if not target:
        return 404, {"error": f"Unknown image model: {model_id}"}
    if not target.get("ready"):
        return 409, {"error": f"{target['name']} is still downloading ({len(target.get('missing_files') or [])} file(s) remaining)"}

    os.makedirs(GENERATED_DIR, exist_ok=True)
    defaults = target.get("defaults") or {}
    args_cfg = target.get("args") or {}
    # Saved Configure settings (media-settings.json) override manifest defaults; explicit request values win.
    saved = media_overrides(model_id)

    def _pick(key):
        if req.get(key) is not None and str(req.get(key)).strip() != "":
            return req.get(key)
        if saved.get(key) is not None:
            return saved.get(key)
        return defaults.get(key)

    width = int(_pick("width") or 512)
    height = int(_pick("height") or 512)
    width = max(256, min(1024, (width // 64) * 64))
    height = max(256, min(1024, (height // 64) * 64))
    steps = max(1, min(50, int(_pick("steps") or 8)))
    cfg_scale = float(_pick("cfg_scale") if _pick("cfg_scale") is not None else 1.0)
    strength = float(_pick("strength") if _pick("strength") is not None else 0.65)
    seed = int(req.get("seed")) if req.get("seed") is not None else _random.randint(1, 2147483647)
    neg_prompt = (req.get("negative_prompt") or "").strip()
    sampler = str(_pick("sampling_method") or "euler")
    guidance = _pick("guidance")
    try:
        threads = max(1, min(8, int(saved.get("threads") or 6)))
    except (TypeError, ValueError):
        threads = 6
    media_backend = str(req.get("backend") or saved.get("backend") or defaults.get("backend") or "auto").lower()

    img_b64 = req.get("image")
    if not img_b64 and isinstance(req.get("images"), list) and req["images"]:
        img_b64 = req["images"][0]
    tmp_in_path = None
    if img_b64 and isinstance(img_b64, str):
        raw_b64 = img_b64
        ext = "png"
        if "," in raw_b64 and raw_b64.startswith("data:"):
            hdr, raw_b64 = raw_b64.split(",", 1)
            if "jpeg" in hdr or "jpg" in hdr:
                ext = "jpg"
            elif "webp" in hdr:
                ext = "webp"
        try:
            img_bytes = _base64.b64decode(raw_b64)
            tmp_in_path = f"/data/local/tmp/sd/in_{int(time.time()*1000)}.{ext}"
            with open(tmp_in_path, "wb") as f:
                f.write(img_bytes)
        except Exception as e:
            return 400, {"error": f"Invalid input image data: {e}"}

    ts_ms = int(time.time() * 1000)
    out_name = f"gen_{ts_ms}_{seed}.png"
    out_path = os.path.join(GENERATED_DIR, out_name)

    cmd = [SD_BIN]
    if args_cfg.get("model"):
        cmd += ["-m", image_model_path(args_cfg["model"])]
    if args_cfg.get("diffusion_model"):
        cmd += ["--diffusion-model", image_model_path(args_cfg["diffusion_model"])]
    if args_cfg.get("vae"):
        cmd += ["--vae", image_model_path(args_cfg["vae"])]
    if args_cfg.get("clip_l"):
        cmd += ["--clip_l", image_model_path(args_cfg["clip_l"])]
    if args_cfg.get("t5xxl"):
        cmd += ["--t5xxl", image_model_path(args_cfg["t5xxl"])]
    if args_cfg.get("llm"):
        cmd += ["--llm", image_model_path(args_cfg["llm"])]

    cmd += [
        "-p", prompt,
        "-o", out_path,
        "-W", str(width),
        "-H", str(height),
        "--steps", str(steps),
        "--cfg-scale", str(cfg_scale),
        "--sampling-method", sampler,
        "-s", str(seed),
    ]
    if neg_prompt:
        cmd += ["-n", neg_prompt]
    if guidance is not None:
        cmd += ["--guidance", str(guidance)]
    if defaults.get("diffusion_fa"):
        cmd += ["--diffusion-fa"]
    if defaults.get("offload_to_cpu"):
        cmd += ["--offload-to-cpu", "--vae-tiling"]
    if tmp_in_path:
        if target.get("mode") == "kontext":
            cmd += ["-r", tmp_in_path]
        else:
            cmd += ["-i", tmp_in_path, "--strength", str(strength)]

    _crec = NX_CANCEL.current() if NX_CANCEL else None
    if _crec is not None:
        NX_CANCEL.set_state(_crec, "queued")
        NX_CANCEL.set_model(_crec, model_id)
    if _crec is not None and NX_CANCEL.is_cancelled(_crec):
        log(f"Image gen cancelled before start: {model_id}")
        return 499, {"error": "Image generation cancelled"}
    with IMAGE_GEN_LOCK:
        if _crec is not None and NX_CANCEL.is_cancelled(_crec):
            log(f"Image gen cancelled while queued: {model_id}")
            return 499, {"error": "Image generation cancelled"}
        t0 = time.monotonic()
        try:
            MANAGER.unload()
            IMAGE_GEN_ACTIVE["running"] = True
            IMAGE_GEN_ACTIVE["model"] = model_id
            IMAGE_GEN_ACTIVE["started_at"] = time.time()
            notify_events()

            # Known Adreno 830 Vulkan driver quirk: Q4_K mul_mat_vec compute pipeline fails with ErrorUnknown
            skip_vk = any("q4_k" in str(v).lower() for v in args_cfg.values())
            env_vk = dict(os.environ)
            env_cpu = dict(os.environ)
            env_cpu["GGML_VK_VISIBLE_DEVICES"] = "-1"
            cmd_cpu = list(cmd) + ["-t", str(threads)]
            if threads != 6:
                cmd = list(cmd) + ["-t", str(threads)]

            def _run_sd(c, e):
                global IMAGE_GEN_PROC
                p = subprocess.Popen(c, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e, start_new_session=True)
                with IMAGE_GEN_PROC_LOCK:
                    IMAGE_GEN_PROC = p
                if _crec is not None:
                    NX_CANCEL.bind_proc(_crec, p)
                    if NX_CANCEL.is_cancelled(_crec):
                        with IMAGE_GEN_PROC_LOCK:
                            IMAGE_GEN_CANCELED = True
                try:
                    if NX_JOBS:
                        NX_JOBS.reset_progress()
                    chunks = []
                    deadline = time.monotonic() + 1800
                    fd = p.stdout.fileno()
                    import select as _select
                    while True:
                        if time.monotonic() > deadline:
                            raise subprocess.TimeoutExpired(c, 1800)
                        rdy, _, _ = _select.select([fd], [], [], 1.0)
                        if not rdy:
                            if p.poll() is not None:
                                rest = p.stdout.read()
                                if rest:
                                    chunks.append(rest)
                                break
                            continue
                        data = os.read(fd, 4096)
                        if not data:
                            break
                        txt = data.decode("utf-8", "replace")
                        chunks.append(txt)
                        if NX_JOBS:
                            for part in re.split(r"[\r\n]", txt):
                                NX_JOBS.note_progress(part)
                    p.wait(timeout=30)
                    return p.returncode, "".join(chunks)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(p.pid), signal.SIGKILL)
                    except Exception:
                        p.kill()
                    p.communicate()
                    raise
                finally:
                    with IMAGE_GEN_PROC_LOCK:
                        if IMAGE_GEN_PROC is p:
                            IMAGE_GEN_PROC = None

            global IMAGE_GEN_CANCELED
            with IMAGE_GEN_PROC_LOCK:
                IMAGE_GEN_CANCELED = bool(_crec is not None and NX_CANCEL.is_cancelled(_crec))
            if _crec is not None:
                NX_CANCEL.set_state(_crec, "processing")
            log(f"Image gen start: model={model_id} {width}x{height} steps={steps} img={'yes' if tmp_in_path else 'no'} skip_vk={skip_vk}")
            if media_backend == "npu" and os.path.isfile(SD_NPU_BIN):
                cmd_npu = [SD_NPU_BIN] + cmd[1:]
                env_npu = dict(os.environ)
                env_npu["LD_LIBRARY_PATH"] = f"{SD_NPU_DIR}:{env_npu.get('LD_LIBRARY_PATH', '')}"
                env_npu["ADSP_LIBRARY_PATH"] = f"{SD_NPU_DIR};/vendor/lib/rfsa/adsp;/system/lib/rfsa/adsp;/dsp"
                rc, combined = _run_sd(cmd_npu, env_npu)
                backend = "Hexagon NPU (HTP v79)"
                if (rc != 0 or not os.path.isfile(out_path)) and not IMAGE_GEN_CANCELED \
                        and not (_crec is not None and NX_CANCEL.is_cancelled(_crec)):
                    log(f"Hexagon NPU failed (rc={rc}), falling back to Oryon CPU (-t {threads})")
                    rc, combined = _run_sd(cmd_cpu, env_cpu)
                    backend = f"Oryon CPU ({threads}t)"
            else:
                if media_backend == "cpu":
                    skip_vk = True
                elif media_backend == "vulkan":
                    skip_vk = False
                if not skip_vk:
                    rc, combined = _run_sd(cmd, env_vk)
                    backend = "Vulkan (Adreno 830)" if ("Vulkan" in combined or "Adreno" in combined) else "CPU"
                    if (rc != 0 or not os.path.isfile(out_path)) and not IMAGE_GEN_CANCELED \
                            and not (_crec is not None and NX_CANCEL.is_cancelled(_crec)):
                        log(f"Vulkan failed (rc={rc}), falling back to Oryon CPU (-t 6)")
                        rc, combined = _run_sd(cmd_cpu, env_cpu)
                        backend = f"Oryon CPU ({threads}t)"
                else:
                    rc, combined = _run_sd(cmd_cpu, env_cpu)
                    backend = f"Oryon CPU ({threads}t)"
            class _ProcRes:
                returncode = rc
            proc = _ProcRes()
            if IMAGE_GEN_CANCELED or (_crec is not None and NX_CANCEL.is_cancelled(_crec)):
                dur = round(time.monotonic() - t0, 2)
                log(f"Image gen canceled: {model_id} after {dur}s")
                record_request(model_id, dur, 499, {"mode": "image"})
                try:
                    if out_path and os.path.isfile(out_path):
                        os.remove(out_path)
                except Exception:
                    pass
                return 499, {"error": "Image generation cancelled"}

            dur = round(time.monotonic() - t0, 2)
            if proc.returncode != 0 or not os.path.isfile(out_path):
                err_tail = "\n".join(combined.strip().splitlines()[-12:])
                log(f"Image gen failed (rc={proc.returncode}): {err_tail}")
                record_request(model_id, dur, 500, {"mode": "image"})
                return 500, {"error": f"Image generation failed (exit {proc.returncode})", "detail": err_tail}

            log(f"Image gen done: {out_name} in {dur}s on {backend}")
            record_request(model_id, dur, 200, {"mode": "image"})
            return 200, {
                "ok": True,
                "image_url": f"/api/generated/{out_name}",
                "filename": out_name,
                "model": model_id,
                "model_name": target["name"],
                "width": width,
                "height": height,
                "steps": steps,
                "seed": seed,
                "generation_time_s": dur,
                "backend": backend,
            }
        except subprocess.TimeoutExpired:
            dur = round(time.monotonic() - t0, 2)
            record_request(model_id, dur, 504, {"mode": "image"})
            return 504, {"error": "Image generation timed out (1800s)"}
        except Exception as e:
            dur = round(time.monotonic() - t0, 2)
            record_request(model_id, dur, 500, {"mode": "image"})
            return 500, {"error": f"Image generation error: {e}"}
        finally:
            IMAGE_GEN_ACTIVE["running"] = False
            IMAGE_GEN_ACTIVE["model"] = None
            IMAGE_GEN_ACTIVE["started_at"] = None
            if tmp_in_path and os.path.exists(tmp_in_path):
                try:
                    os.remove(tmp_in_path)
                except Exception:
                    pass
            notify_events()


_lan_cache = {"at": 0.0, "ip": None}


def lan_ip():
    now = time.monotonic()
    if now - _lan_cache["at"] < 30 and _lan_cache["ip"]:
        return _lan_cache["ip"]
    ip = None
    try:
        out = subprocess.run(["ip", "-4", "addr", "show", "wlan0"], capture_output=True, text=True, timeout=2).stdout
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
        if m:
            ip = m.group(1)
    except Exception:
        pass
    if not ip:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
        except Exception:
            pass
    _lan_cache["at"] = now
    _lan_cache["ip"] = ip
    return ip


def proc_rss(pid):
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except Exception:
        pass
    return None


_cpu_prev = {"idle": None, "total": None, "last": None}
_cpu_lock = threading.Lock()


def cpu_percent():
    with _cpu_lock:
        try:
            with open("/proc/stat") as f:
                parts = [int(x) for x in f.readline().split()[1:]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            total = sum(parts)
            pi, pt = _cpu_prev["idle"], _cpu_prev["total"]
            _cpu_prev["idle"], _cpu_prev["total"] = idle, total
            if pi is None or total == pt:
                return _cpu_prev["last"]
            val = round(max(0.0, min(100.0, 100.0 * (1 - (idle - pi) / (total - pt)))), 1)
            _cpu_prev["last"] = val
            return val
        except Exception:
            return _cpu_prev["last"]


_thermal_zones = None


def read_soc_temp():
    global _thermal_zones
    if _thermal_zones is None:
        preferred = []
        fallback = []
        for z in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
            tpath = os.path.join(z, "temp")
            typepath = os.path.join(z, "type")
            if not os.path.isfile(tpath):
                continue
            ztype = ""
            try:
                with open(typepath, "r") as f:
                    ztype = f.read().strip().lower()
            except Exception:
                pass
            if re.search(r"cpu|soc|tsens|gpuss|nspss|aoss|cluster|big|prime", ztype):
                preferred.append((ztype, tpath))
            elif not re.search(r"battery|chg|usb|skin|wifi|modem", ztype):
                fallback.append((ztype, tpath))
        _thermal_zones = preferred[:12] if preferred else fallback[:8]

    temps = []
    for _, tpath in _thermal_zones:
        try:
            with open(tpath, "r") as f:
                raw = float(f.read().strip())
            c = raw / 1000.0 if raw > 200 else raw
            if 15.0 <= c <= 115.0:
                temps.append(c)
        except Exception:
            continue
    return round(max(temps), 1) if temps else None


def system_uptime():
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except Exception:
        return None


def tail_file(path, max_bytes=200_000, max_lines=600):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            data = f.read()
        text = data.decode("utf-8", errors="replace")
        lines = text.splitlines()
        return "\n".join(lines[-max_lines:]), size
    except FileNotFoundError:
        return "", 0


def last_timings():
    text, _ = tail_file(WORKER_LOG, 60_000, 400)
    res = {"prompt_tps": None, "gen_tps": None, "prompt_tokens": None, "gen_tokens": None}
    for line in text.splitlines():
        if "Starting " in line and line.startswith("==="):
            res = {"prompt_tps": None, "gen_tps": None, "prompt_tokens": None, "gen_tokens": None}
        m = re.search(r"prompt eval time =\s+[\d.]+ ms /\s+(\d+) tokens.*?([\d.]+) tokens per second", line)
        if m:
            res["prompt_tokens"] = int(m.group(1))
            res["prompt_tps"] = float(m.group(2))
        m = re.search(r"\|\s+eval time =\s+[\d.]+ ms /\s+(\d+) tokens.*?([\d.]+) tokens per second", line)
        if m and "prompt" not in line:
            res["gen_tokens"] = int(m.group(1))
            res["gen_tps"] = float(m.group(2))
    return res


TELEMETRY_LOCK = threading.Lock()
TELEMETRY_HISTORY = collections.deque(maxlen=60)
RECENT_REQUESTS = collections.deque(maxlen=40)
TOKS_SERIES = collections.deque(maxlen=30)
LAST_TIMINGS = {
    "prompt_tps": None,
    "gen_tps": None,
    "prompt_tokens": None,
    "gen_tokens": None,
    "ttft_ms": None,
}
SESSION_STATS = {
    "total_requests": 0,
    "total_prompt_tokens": 0,
    "total_gen_tokens": 0,
    "total_duration_s": 0.0,
    "avg_latency_s": None,
    "avg_gen_tps": None,
    "last_ttft_ms": None,
    "started_at": time.time(),
}
REQ_SEQ = 0


def record_request(model, duration_s, status_code, timings_override=None):
    global REQ_SEQ
    log_t = last_timings()
    t = dict(log_t)
    if timings_override:
        for k, v in timings_override.items():
            if v is not None:
                t[k] = v
    mode = t.get("mode") or ("image" if str(model).startswith("img:") else "text")
    with TELEMETRY_LOCK:
        REQ_SEQ += 1
        pt = int(t.get("prompt_tokens") or 0)
        gt = int(t.get("gen_tokens") or 0)
        SESSION_STATS["total_requests"] += 1
        SESSION_STATS["total_prompt_tokens"] += pt
        SESSION_STATS["total_gen_tokens"] += gt
        SESSION_STATS["total_duration_s"] = round(SESSION_STATS["total_duration_s"] + duration_s, 3)
        SESSION_STATS["avg_latency_s"] = round(SESSION_STATS["total_duration_s"] / max(1, SESSION_STATS["total_requests"]), 2)
        if t.get("ttft_ms") is not None:
            SESSION_STATS["last_ttft_ms"] = round(float(t["ttft_ms"]), 1)
            LAST_TIMINGS["ttft_ms"] = round(float(t["ttft_ms"]), 1)
        if t.get("gen_tps") is not None:
            gtps = round(float(t["gen_tps"]), 2)
            LAST_TIMINGS["gen_tps"] = gtps
            TOKS_SERIES.append({"ts": int(time.time() * 1000), "gen_tps": gtps, "prompt_tps": t.get("prompt_tps")})
        if t.get("prompt_tps") is not None:
            LAST_TIMINGS["prompt_tps"] = round(float(t["prompt_tps"]), 2)
        if t.get("prompt_tokens") is not None:
            LAST_TIMINGS["prompt_tokens"] = pt
        if t.get("gen_tokens") is not None:
            LAST_TIMINGS["gen_tokens"] = gt
        tps_vals = [x["gen_tps"] for x in TOKS_SERIES if x.get("gen_tps") is not None]
        SESSION_STATS["avg_gen_tps"] = round(sum(tps_vals) / len(tps_vals), 2) if tps_vals else None
        RECENT_REQUESTS.appendleft({
            "id": REQ_SEQ,
            "ts": int(time.time() * 1000),
            "model": model,
            "mode": mode,
            "duration_s": round(duration_s, 2),
            "ttft_ms": round(float(t["ttft_ms"]), 1) if t.get("ttft_ms") is not None else None,
            "prompt_tokens": t.get("prompt_tokens"),
            "gen_tokens": t.get("gen_tokens"),
            "prompt_tps": round(float(t["prompt_tps"]), 2) if t.get("prompt_tps") is not None else None,
            "gen_tps": round(float(t["gen_tps"]), 2) if t.get("gen_tps") is not None else None,
            "status": status_code,
            "state": ("canceled" if status_code == 499 else ("failed" if (status_code or 0) >= 400 else "completed")),
            "request_id": None,
        })
    notify_events()


def clear_session_stats():
    with TELEMETRY_LOCK:
        RECENT_REQUESTS.clear()
        TOKS_SERIES.clear()
        for k in LAST_TIMINGS:
            LAST_TIMINGS[k] = None
        SESSION_STATS["total_requests"] = 0
        SESSION_STATS["total_prompt_tokens"] = 0
        SESSION_STATS["total_gen_tokens"] = 0
        SESSION_STATS["total_duration_s"] = 0.0
        SESSION_STATS["avg_latency_s"] = None
        SESSION_STATS["avg_gen_tps"] = None
        SESSION_STATS["last_ttft_ms"] = None
        SESSION_STATS["started_at"] = time.time()
    notify_events()


# ---------------------------------------------------------------- manager
class ModelManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.cv = threading.Condition(self.lock)
        self.proc = None
        self.current_model = None
        self.loading_model = None
        self.active_model = None
        self.last_error = None
        self.last_error_model = None
        self.load_started = None
        self.loaded_at = None
        self.load_seconds = None
        self.last_activity = time.monotonic()
        self.active_requests = 0
        self.backend_log = None
        self.started_at = time.time()
        self.generation = 0
        self._cgroup_high_mib = None
        self._swap_plan = None

    def _is_alive(self):
        return self.proc is not None and self.proc.poll() is None

    def status_of(self, mid):
        with self.lock:
            if self.loading_model == mid:
                return "loading"
            if self.current_model == mid and self._is_alive():
                return "loaded"
            return "unloaded"

    def _stop_proc_locked(self):
        proc = self.proc
        prev = self.current_model
        self.proc = None
        self.current_model = None
        if proc is not None and proc.poll() is None:
            log(f"Unloading model: {prev}")
            try:
                proc.terminate()
                proc.wait(timeout=6)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
        _set_llm_cgroup_high(None)
        self._cgroup_high_mib = None
        try:
            restore_ufs_swap_priority()
            restore_swap_page_cluster()
        except Exception:
            pass
        if self.backend_log:
            try:
                self.backend_log.close()
            except Exception:
                pass
            self.backend_log = None

    def unload(self):
        with self.cv:
            self.generation += 1
            self._stop_proc_locked()
            self.loading_model = None
            self.cv.notify_all()
        notify_events()

    def _build_cmd(self, mid, info, cfg, swap_plan=None):
        device = str(cfg.get("device", "HTP0"))
        cmd = [
            LLAMA_SERVER, "-m", info["path"], "--alias", mid,
            "--host", BACKEND_HOST, "--port", str(BACKEND_PORT),
        ]
        cpu_only = device.upper() in ("CPU", "NONE")
        if device.upper() in ("OPENCL", "GPUOPENCL"):
            device = "GPUOpenCL"
        if not cpu_only:
            cmd += ["--device", device]
        flag_map = [
            ("n-gpu-layers", "-ngl"),
            ("flash-attn", "-fa"),
            ("ubatch-size", "-ub"),
            ("threads", "-t"),
            ("ctx-size", "-c"),
            ("cache-ram", "--cache-ram"),
            ("cache-disk", "--cache-disk"),
            ("cache-disk-max-size", "--cache-disk-max-size"),
            ("sleep-idle-seconds", "--sleep-idle-seconds"),
            ("reasoning", "--reasoning"),
            ("load-mode", "--load-mode"),
        ]
        for key, flag in flag_map:
            val = cfg.get(key)
            if key == "n-gpu-layers":
                if cpu_only:
                    val = "0"
                elif swap_plan and swap_plan.get("ngl") is not None:
                    val = str(swap_plan["ngl"])
            if val is not None and val != "":
                cmd += [flag, str(val)]
        if str(cfg.get("jinja", "true")).lower() in ("true", "1", "yes", "on"):
            cmd.append("--jinja")
        if str(cfg.get("cache-prompt", "true")).lower() in ("true", "1", "yes", "on"):
            cmd.append("--cache-prompt")
        mmproj_path = find_mmproj_for(mid, cfg)
        if mmproj_path:
            cmd += ["--mmproj", mmproj_path]
            if swap_plan and swap_plan.get("no_mmproj_offload"):
                cmd.append("--no-mmproj-offload")
        # Large context: keep ctx-size, but put the KV cache in swappable CPU RAM (RAM + UFS swap + zram)
        # instead of pinned HTP0 DMA memory.
        if swap_plan and swap_plan.get("no_kv_offload") and not cpu_only:
            cmd.append("--no-kv-offload")
        user_ctk = str(cfg.get("cache-type-k") or cfg.get("ctk") or "").strip()
        user_ctv = str(cfg.get("cache-type-v") or cfg.get("ctv") or "").strip()
        ctk = user_ctk or (swap_plan.get("cache_type_k") if swap_plan else None)
        if not ctk and device.upper() in ("HTP0", "HTP") and NPU_CACHE_TYPE_K != "f16":
            ctk = NPU_CACHE_TYPE_K
        ctv = user_ctv or (swap_plan.get("cache_type_v") if swap_plan else None)
        if swap_plan and swap_plan.get("force_f16_v"):
            ctv = user_ctv or None
        if ctk:
            cmd += ["-ctk", str(ctk)]
        if ctv:
            cmd += ["-ctv", str(ctv)]
        user_ot = str(cfg.get("override-tensor") or cfg.get("ot") or "").strip()
        ot_rules = []
        if user_ot:
            for part in re.split(r"[,\s]+", user_ot):
                part = part.strip()
                if part:
                    ot_rules.append(part)
        # Fused QKV models (e.g. spark2_5) corrupt KV values when attn_qkv.weight runs on HTP0
        # while the KV cache is in CPU RAM (--no-kv-offload). Keep attn_qkv.weight on CPU so
        # FFN/output/gate stay on HTP0 and output remains coherent at 200K+ context.
        if swap_plan and swap_plan.get("no_kv_offload") and device.upper() in ("HTP0", "HTP"):
            _meta = _gguf_attention_meta(info["path"])
            if _meta.get("has_fused_qkv") and not any("attn_qkv" in r or "attn" in r for r in ot_rules):
                ot_rules.append(r".*attn_qkv\.weight=CPU")
        for rule in ot_rules:
            cmd += ["-ot", rule]
        if swap_plan and swap_plan.get("no_kv_offload") and "--no-warmup" not in cmd:
            cmd.append("--no-warmup")
        return cmd

    def ensure_loaded(self, mid, timeout=900):
        models = scan_models()
        resolved = resolve_model(mid, models)
        if not resolved:
            raise FileNotFoundError(f"Model not found: {mid}")
        mid = resolved

        with self.cv:
            waited = 0.0
            while self.loading_model is not None and self.loading_model != mid:
                if waited > timeout:
                    raise TimeoutError(f"Timed out waiting for {self.loading_model} to finish loading")
                self.cv.wait(0.5)
                waited += 0.5
            if self.loading_model == mid:
                while self.loading_model == mid:
                    self.cv.wait(0.5)
                if self.current_model == mid and self._is_alive():
                    self.last_activity = time.monotonic()
                    return mid
                raise RuntimeError(self.last_error or f"Loading {mid} failed")
            if self.current_model == mid and self._is_alive():
                self.last_activity = time.monotonic()
                self.active_model = mid
                return mid

        # Not resident: wait for any running image/video generation (never stop it), free the
        # previous llama-server, then load.
        if not wait_for_active_media_generation("loading " + mid):
            raise RuntimeError("An image/video generation is still running; %s was not loaded so the generation is not stopped" % mid)
        free_memory_before_load("loading " + mid)
        # Swap-aware RAM guard: allow loading when main RAM + storage swap combined can hold
        # the model while keeping at least 1 GiB of main RAM free.
        _cfg_pre, _ = effective_config(mid)
        _needed = model_load_bytes(mid, models[mid], _cfg_pre)
        # Also count the KV cache at the saved ctx-size (f16 K = 2 bytes/elem unless models.ini
        # picks another cache type) so a long-context load is refused instead of thrashing swap.
        _kv_guard_mib = kv_guard_mib(mid, models[mid], _cfg_pre)
        _needed_weights = _needed
        _needed += int(_kv_guard_mib * 1024 * 1024)
        _avail = _mem_available_mb()
        _disk_swap_free = _storage_swap_free_mb()
        _refusal = ram_guard_precheck(mid, _needed, _avail, storage_swap_free_mib=_disk_swap_free)
        if _refusal:
            with self.cv:
                self.last_error = _refusal
                self.last_error_model = mid
            log("RAM guard: " + _refusal)
            notify_events()
            raise RuntimeError(_refusal)
        _needed_mib = _needed / (1024.0 * 1024.0)
        if _avail is not None and (_avail - _needed_mib < RAM_RESERVE_MIB + 1536) and (_disk_swap_free or 0) > 0:
            log("Swap-assisted load for %s: files need %s, MemAvailable=%s, storage swap free=%s; pre-reclaiming idle app pages to swap" % (
                mid, _fmt_gib(_needed_mib), _fmt_gib(_avail), _fmt_gib(_disk_swap_free)))
            _reclaim_to_swap(1536 * 1024 * 1024, include_apps=True, include_llm=False)
            _avail = _mem_available_mb() or _avail
            _disk_swap_free = _storage_swap_free_mb()
        if _avail is not None and _avail < RAM_RESERVE_MIB + 2048:
            _pre_before = _avail
            for _ in range(4):
                _reserve_reclaim(RAM_RESERVE_MIB + 2048 - _avail, include_llm=False, aggressive=True)
                _avail = _mem_available_mb() or _avail
                if _avail >= RAM_RESERVE_MIB + 2048:
                    break
            log("Reserve pre-reclaim before loading %s: MemAvailable %s MiB -> %s MiB (reserve %d MiB)" % (
                mid, _pre_before, _avail, RAM_RESERVE_MIB))
        _swap_plan = plan_swap_assisted_load(mid, models[mid], _cfg_pre, _avail, _disk_swap_free)
        if _swap_plan.get("no_kv_offload"):
            prefer_ufs_swap_for_load(mid)
        if _swap_plan.get("no_kv_offload"):
            log("KV cache plan for %s: ctx=%s kept, est KV=%s -> --no-kv-offload (KV in swappable CPU RAM: RAM + UFS swap + zram), cache types k=%s v=%s (MemAvailable=%s)" % (
                mid, _swap_plan.get("ctx_size"), _fmt_gib(_swap_plan.get("est_kv_mib")),
                _swap_plan.get("cache_type_k") or _cfg_pre.get("cache-type-k") or "default",
                _swap_plan.get("cache_type_v") or _cfg_pre.get("cache-type-v") or "default",
                _fmt_gib(_avail)))
        if _swap_plan.get("hybrid"):
            log("Hybrid NPU+CPU/swap plan for %s: ngl=%s/%s (est HTP0 %s), no_mmproj_offload=%s, cgroup memory.high=%s (MemAvailable=%s, UFS swap free=%s)" % (
                mid, _swap_plan["ngl"], _swap_plan["total_layers"], _fmt_gib(_swap_plan["est_htp_mib"]),
                _swap_plan["no_mmproj_offload"], _fmt_gib(_swap_plan["cgroup_high_mib"]),
                _fmt_gib(_avail), _fmt_gib(_disk_swap_free)))
        with self.cv:
            while self.loading_model is not None and self.loading_model != mid:
                self.cv.wait(0.5)
            if self.current_model == mid and self._is_alive():
                self.last_activity = time.monotonic()
                self.active_model = mid
                return mid
            self._stop_proc_locked()
            self.loading_model = mid
            self.active_model = mid
            self.last_error = None
            self.last_error_model = None
            self.load_started = time.time()
            gen = self.generation
            info = models[mid]
            cfg, _ = effective_config(mid)
            cmd = self._build_cmd(mid, info, cfg, swap_plan=_swap_plan)
            env = os.environ.copy()
            env["LD_LIBRARY_PATH"] = LLAMA_LIB
            env["TMPDIR"] = "/data/local/tmp/llama/tmp"
            if _swap_plan.get("no_kv_offload"):
                _fc_so = _ensure_fastclear_lib()
                if _fc_so:
                    prev_preload = env.get("LD_PRELOAD", "").strip()
                    env["LD_PRELOAD"] = f"{_fc_so}:{prev_preload}" if prev_preload else _fc_so
                    log("Lazy KV clear enabled (LD_PRELOAD=%s)" % _fc_so)
                set_swap_page_cluster_for_load(mid)
            self.backend_log = open(WORKER_LOG, "a", encoding="utf-8")
            self.backend_log.write(f"\n=== [{time.strftime('%Y-%m-%d %H:%M:%S')}] Starting {mid} ===\n")
            self.backend_log.write("CMD: " + " ".join(cmd) + "\n")
            self.backend_log.flush()
            log(f"Loading model: {mid} on {cfg.get('device', 'HTP0')}")
            _cg_high_mib = _swap_plan.get("cgroup_high_mib")
            # Long context with the KV cache in CPU RAM: cap the llama-server cgroup up front so the
            # kernel pushes its swappable pages to zram/UFS swap while the KV cache is allocated,
            # instead of letting MemAvailable crash before the reactive guard catches up.
            if _swap_plan.get("no_kv_offload") and _avail is not None:
                # Dynamically size the llama-server cgroup cap from MemAvailable minus unswappable
                # HTP0 DMA-buf weights/compute overhead minus the RAM reserve and a 512 MiB margin.
                _dev_u = str(cfg.get("device", "HTP0")).upper()
                _gguf_mib = int(info.get("size") or 0) / (1024.0 * 1024.0)
                if _dev_u in ("CPU", "NONE"):
                    _est_htp = 0.0
                elif _swap_plan.get("hybrid") and _swap_plan.get("est_htp_mib"):
                    _est_htp = float(_swap_plan["est_htp_mib"])
                else:
                    _est_htp = _gguf_mib * 1.12
                _dyn_cap = int(_avail - _est_htp - RAM_RESERVE_MIB - 512)
                _dyn_cap = max(RAM_CGROUP_MIN_HIGH_MIB * 4, min(int(_avail - RAM_RESERVE_MIB - 512), _dyn_cap))
                if RESERVE_LOAD_CAP_ENV_SET:
                    _dyn_cap = min(RESERVE_LOAD_CAP_MIB, _dyn_cap)
                if _cg_high_mib is None or _dyn_cap < _cg_high_mib:
                    _cg_high_mib = _dyn_cap
                    _swap_plan["cgroup_high_mib"] = _dyn_cap
                    log("Reserve cap for %s: llama cgroup memory.high=%d MiB (MemAvailable=%d MiB, est_htp=%d MiB, reserve=%d MiB)" % (
                        mid, _dyn_cap, _avail, int(_est_htp), RAM_RESERVE_MIB))
            _prepare_llm_cgroup(_cg_high_mib)
            self._cgroup_high_mib = _cg_high_mib
            self._swap_plan = _swap_plan
            try:
                proc = subprocess.Popen(
                    cmd, env=env, stdout=self.backend_log,
                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    preexec_fn=_attach_self_to_llm_cgroup,
                )
                _ensure_llm_cgroup(proc.pid, high_mib=_cg_high_mib)
            except Exception as e:
                self.loading_model = None
                self.last_error = f"Could not start llama-server: {e}"
                self.last_error_model = mid
                self.cv.notify_all()
                notify_events()
                raise
            self.proc = proc
        notify_events()

        err = None
        deadline = time.monotonic() + timeout
        ready = False
        ram_guard_hit = None
        guard_min_avail = None
        reserve_abort = {"reason": None, "min": None}
        sampler_stop = threading.Event()

        def _stop_proc_for_reserve(reason):
            log("RAM reserve: " + reason)
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass

        def _reserve_sampler():
            # Samples MemAvailable every 0.2 s while the model loads, independently of the health poll.
            # Mitigation order (never lowers ctx-size): reclaim app/system/llama memory to zram + UFS swap,
            # tighten the llama cgroup memory.high so its swappable CPU pages are pushed out, and keep the
            # KV cache in swappable CPU RAM (--no-kv-offload, chosen by the plan). Last resort: abort.
            cur_high = _swap_plan.get("cgroup_high_mib")
            low_since = None
            last_action = 0.0
            mn = None
            reclaim_busy = {"on": False}

            def _bg_reclaim(deficit, aggressive):
                try:
                    _reserve_reclaim(deficit, include_llm=True, aggressive=aggressive)
                finally:
                    reclaim_busy["on"] = False

            while not sampler_stop.is_set():
                av = _mem_available_mb()
                if av is not None:
                    mn = av if mn is None else min(mn, av)
                    reserve_abort["min"] = mn
                    now_m = time.monotonic()
                    if av < RAM_RECLAIM_TRIGGER_MIB and now_m - last_action >= 0.3 and not reclaim_busy["on"]:
                        last_action = now_m
                        deficit = RAM_RECLAIM_TARGET_MIB - av
                        # Reclaim synchronously blocks; run it in the background so sampling and the
                        # hard-floor abort keep working during a fast allocation spike.
                        reclaim_busy["on"] = True
                        threading.Thread(target=_bg_reclaim, args=(deficit, av < RAM_RESERVE_MIB + 256), daemon=True).start()
                        if av < RAM_RESERVE_MIB + 256:
                            cg_cur = _cgroup_current_mb()
                            if cg_cur is not None and cg_cur > RAM_CGROUP_MIN_HIGH_MIB:
                                proposed = max(RAM_CGROUP_MIN_HIGH_MIB, cg_cur - max(256, deficit))
                                if cur_high is None or proposed < cur_high:
                                    cur_high = proposed
                                    _set_llm_cgroup_high(cur_high)
                                    self._cgroup_high_mib = cur_high
                    if av < RAM_RESERVE_MIB:
                        if low_since is None:
                            low_since = now_m
                    else:
                        low_since = None
                    reason = None
                    if av < RAM_HARD_FLOOR_MIB:
                        reason = ("Loading stopped to keep at least %d MiB of RAM free: MemAvailable fell to %d MiB "
                                  "(hard floor %d MiB) while loading %s." % (RAM_RESERVE_MIB, av, RAM_HARD_FLOOR_MIB, mid))
                    elif low_since is not None and now_m - low_since >= RAM_RESERVE_GRACE_S:
                        reason = ("Loading stopped to keep at least %d MiB of RAM free: MemAvailable stayed below the "
                                  "reserve for %.1fs while loading %s (now %d MiB, lowest %s MiB) even after reclaiming "
                                  "memory to zram and UFS swap." % (RAM_RESERVE_MIB, now_m - low_since, mid, av, mn))
                    if reason is None and not _sdcard_alive() and av < RAM_RESERVE_MIB + 512:
                        reason = ("Loading stopped: shared storage (/sdcard) stopped responding while loading %s "
                                  "with MemAvailable %d MiB." % (mid, av))
                    if reason and proc.poll() is None:
                        reserve_abort["reason"] = reason
                        _stop_proc_for_reserve(reason)
                        return
                sampler_stop.wait(0.2)

        sampler = threading.Thread(target=_reserve_sampler, daemon=True)
        sampler.start()
        while time.monotonic() < deadline:
            if reserve_abort["reason"]:
                break
            with self.lock:
                cancelled = gen != self.generation
            if cancelled:
                err = f"Loading {mid} was cancelled"
                break
            if proc.poll() is not None:
                err = f"llama-server exited with code {proc.returncode} while loading {mid}. " + self._worker_error_tail()
                break
            try:
                conn = http.client.HTTPConnection(BACKEND_HOST, BACKEND_PORT, timeout=2)
                conn.request("GET", "/health")
                resp = conn.getresponse()
                resp.read()
                conn.close()
                if resp.status == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.2)
        sampler_stop.set()
        sampler.join(timeout=3)
        guard_min_avail = reserve_abort["min"]
        if reserve_abort["reason"]:
            ready = False
            ram_guard_hit = guard_min_avail
            err = reserve_abort["reason"] + " The NX-AI model process was stopped and its memory released."
        if not ready and err is None:
            err = f"Timed out after {timeout}s waiting for {mid} to load"

        with self.cv:
            if self.loading_model == mid:
                self.loading_model = None
            if ready and gen == self.generation and self.proc is proc:
                # After load (includes llama-server warmup allocations): restore the reserve or unload.
                _av = _mem_available_mb()
                _t_end = time.monotonic() + 6.0
                while _av is not None and _av < RAM_RESERVE_MIB and time.monotonic() < _t_end:
                    _reserve_reclaim(RAM_RECLAIM_TARGET_MIB - _av, include_llm=True, aggressive=True)
                    time.sleep(0.3)
                    _av = _mem_available_mb()
                if _av is not None:
                    guard_min_avail = _av if guard_min_avail is None else min(guard_min_avail, _av)
                if _av is not None and _av < RAM_RESERVE_MIB:
                    ready = False
                    ram_guard_hit = _av
                    err = ("Loading stopped to keep at least %d MiB of RAM free: MemAvailable was %d MiB right after "
                           "%s loaded and reclaiming memory to zram and UFS swap did not restore the reserve. "
                           "The model was unloaded and its memory released." % (RAM_RESERVE_MIB, _av, mid))
                    log("RAM reserve: " + err)
            if ready and gen == self.generation and self.proc is proc:
                self.current_model = mid
                self.loaded_at = time.time()
                self.load_seconds = round(time.time() - self.load_started, 1)
                self.last_activity = time.monotonic()
                self._reserve_low_since = None
                self.cv.notify_all()
                _av_now = _mem_available_mb()
                _dswap_used = _storage_swap_used_mb()
                log(f"Model ready: {mid} ({self.load_seconds}s); MemAvailable={_av_now} MiB (min while loading: {guard_min_avail} MiB); UFS swap used={_dswap_used} MiB; reserve={RAM_RESERVE_MIB} MiB")
                notify_events()
                return mid
            if self.proc is proc:
                self._stop_proc_locked()
            if err and "cancelled" not in err and ram_guard_hit is None and guard_min_avail is not None \
                    and guard_min_avail < RAM_RESERVE_MIB:
                err = ("Loading stopped to keep at least %d MiB of RAM free: %s Lowest available RAM while "
                       "loading was %d MiB." % (RAM_RESERVE_MIB, err, guard_min_avail))
            if err and "cancelled" not in err:
                self.last_error = err
                self.last_error_model = mid
                log(f"Load failed: {err}")
            self.cv.notify_all()
        notify_events()
        raise RuntimeError(err or f"Loading {mid} failed")

    def start_load_async(self, mid):
        models = scan_models()
        resolved = resolve_model(mid, models)
        if not resolved:
            raise FileNotFoundError(f"Model not found: {mid}")
        mid = resolved
        with self.lock:
            self.active_model = mid
            if self.current_model == mid and self._is_alive():
                return "loaded"
            if self.loading_model == mid:
                return "loading"

        def run():
            try:
                self.ensure_loaded(mid)
            except Exception as e:
                with self.lock:
                    if not self.last_error:
                        self.last_error = str(e)
                        self.last_error_model = mid
                notify_events()

        threading.Thread(target=run, daemon=True).start()
        return "loading"

    def _worker_error_tail(self):
        text, _ = tail_file(WORKER_LOG, 20_000, 40)
        bad = [l.strip() for l in text.splitlines() if re.search(r"error|failed|unknown|invalid|cannot|out of memory", l, re.I)]
        return ("Last worker messages: " + " | ".join(bad[-3:])) if bad else f"See {WORKER_LOG}"

    def reaper_loop(self):
        last_idle_check = 0.0
        while True:
            time.sleep(1.0)
            now_m = time.monotonic()
            if self.current_model and self._is_alive() and not self.loading_model:
                _av = _mem_available_mb()
                if _av is not None and _av < RAM_RECLAIM_TRIGGER_MIB:
                    self._cgroup_high_mib = _enforce_ram_reserve_step(_av, self._cgroup_high_mib)
                    _reserve_reclaim(RAM_RECLAIM_TARGET_MIB - _av, include_llm=True, aggressive=(_av < RAM_RESERVE_MIB))
                    _av = _mem_available_mb()
                # Keep the reserve after loading too. Only act while no request is running, so an
                # in-flight answer is never cut off; unload only if the reserve stays breached.
                if _av is not None and _av < RAM_RESERVE_MIB and self.active_requests == 0:
                    since = getattr(self, "_reserve_low_since", None)
                    if since is None:
                        self._reserve_low_since = now_m
                    elif now_m - since >= 10.0:
                        with self.lock:
                            victim = self.current_model
                        msg = ("Unloaded %s to keep at least %d MiB of RAM free: MemAvailable stayed at %d MiB "
                               "for %.0fs after reclaiming memory to zram and UFS swap." % (victim, RAM_RESERVE_MIB, _av, now_m - since))
                        log("RAM reserve: " + msg)
                        self.unload()
                        with self.lock:
                            self.last_error = msg
                            self.last_error_model = victim
                        self._reserve_low_since = None
                        notify_events()
                elif _av is not None and _av >= RAM_RESERVE_MIB:
                    self._reserve_low_since = None
            if now_m - last_idle_check < 10.0:
                continue
            last_idle_check = now_m
            idle_s = float(SETTINGS.get("idle_minutes", 15)) * 60
            if idle_s <= 0:
                continue
            with self.lock:
                if (self.current_model and self._is_alive() and self.active_requests == 0
                        and (time.monotonic() - self.last_activity) >= idle_s):
                    log(f"Idle timeout ({idle_s:.0f}s) reached; unloading {self.current_model}")
                    self.unload()

    def snapshot(self):
        with self.lock:
            alive = self._is_alive()
            cur = self.current_model if alive else None
            if self.current_model and not alive and not self.loading_model:
                self.current_model = None
            pid = self.proc.pid if alive else None
            return {
                "loaded_model": cur,
                "loading_model": self.loading_model,
                "active_model": self.active_model,
                "last_error": self.last_error,
                "last_error_model": self.last_error_model,
                "loading_elapsed": round(time.time() - self.load_started, 1) if self.loading_model and self.load_started else None,
                "loaded_at": self.loaded_at if cur else None,
                "load_seconds": self.load_seconds if cur else None,
                "worker_pid": pid,
                "worker_rss": proc_rss(pid) if pid else None,
                "active_requests": self.active_requests,
                "idle_seconds": round(time.monotonic() - self.last_activity, 1),
            }



# ---------------------------------------------------------------- Swap-assisted RAM guard
# Keep at least 1 GiB of main RAM (MemAvailable) free while allowing main RAM and
# storage swap (e.g. /data/local/swapfile) to work together to hold large models.
# Instead of refusing models larger than available main RAM, place llama-server in
# cgroup v2 (/sys/fs/cgroup/nx_llm) and proactively reclaim swappable pages into
# storage swap when MemAvailable drops below RAM_RECLAIM_TRIGGER_MIB.
def _nx_env_int(*names, default):
    for n in names:
        v = os.environ.get(n)
        if v is None or str(v).strip() == "":
            continue
        try:
            iv = int(str(v).strip())
            if iv >= 0:
                return iv
        except Exception:
            pass
    return default


# Reserve of MemAvailable (MiB) kept free during and after every model load.
# install.sh --min-free-mb / --ram-reserve-mb -> NX_MIN_FREE_MB / NX_RAM_RESERVE_MB (nx-ai.env).
RAM_RESERVE_MIB = max(256, _nx_env_int("NX_MIN_FREE_MB", "NX_RAM_RESERVE_MB", default=1024))
RAM_RECLAIM_TRIGGER_MIB = RAM_RESERVE_MIB + 512
RAM_RECLAIM_TARGET_MIB = RAM_RESERVE_MIB + 640
# Below this floor the load is aborted at once (protects /sdcard FUSE and Android from reclaim storms).
RAM_HARD_FLOOR_MIB = max(384, RAM_RESERVE_MIB // 2)
# How long MemAvailable may stay under the reserve after mitigation before a load is aborted.
RAM_RESERVE_GRACE_S = 3.0
# Extra MiB kept above the reserve when capping the llama cgroup before a long-context load
# (covers memory allocated outside the cgroup, e.g. HTP/dma-buf bookkeeping and page cache spikes).
RESERVE_LOAD_MARGIN_MIB = _nx_env_int("NX_RESERVE_LOAD_MARGIN_MB", default=1536)
RESERVE_LOAD_CAP_ENV_SET = bool(str(os.environ.get("NX_RESERVE_LOAD_CAP_MB", "")).strip())
RESERVE_LOAD_CAP_MIB = max(1024, _nx_env_int("NX_RESERVE_LOAD_CAP_MB", default=4096))
_PAGE_CLUSTER_STATE = {"changed": False, "orig": None}


def set_swap_page_cluster_for_load(mid, target=3):
    """Enable modest swap readahead (32 KiB) while a long-context --no-kv-offload model uses UFS swap."""
    if not PREFER_UFS_SWAP or _PAGE_CLUSTER_STATE["changed"]:
        return
    p = "/proc/sys/vm/page-cluster"
    try:
        orig = int(open(p).read().strip())
        if orig >= target:
            return
        with open(p, "w") as f:
            f.write(f"{int(target)}\n")
        _PAGE_CLUSTER_STATE.update({"changed": True, "orig": orig})
    except Exception:
        pass


def restore_swap_page_cluster():
    if not _PAGE_CLUSTER_STATE["changed"]:
        return
    orig = _PAGE_CLUSTER_STATE["orig"]
    try:
        if orig is not None:
            with open("/proc/sys/vm/page-cluster", "w") as f:
                f.write(f"{int(orig)}\n")
    except Exception:
        pass
    _PAGE_CLUSTER_STATE.update({"changed": False, "orig": None})


def _ensure_fastclear_lib():
    """Return path to libnx_fastclear.so, compiling it from nx_fastclear.c if needed."""
    try:
        so_ok = os.path.isfile(FASTCLEAR_SO) and os.path.getsize(FASTCLEAR_SO) > 0
        src_ok = os.path.isfile(FASTCLEAR_SRC)
        if so_ok and (not src_ok or os.path.getmtime(FASTCLEAR_SO) >= os.path.getmtime(FASTCLEAR_SRC)):
            return FASTCLEAR_SO
        if not src_ok:
            return FASTCLEAR_SO if so_ok else None
        cc = None
        for cand in ("/data/data/com.termux/files/usr/bin/clang", "/data/data/com.termux/files/usr/bin/gcc", "clang", "gcc"):
            if os.path.isfile(cand) or shutil.which(cand):
                cc = cand
                break
        if not cc:
            return FASTCLEAR_SO if so_ok else None
        os.makedirs(os.path.dirname(FASTCLEAR_SO), exist_ok=True)
        tmp_so = FASTCLEAR_SO + ".tmp"
        c_env = os.environ.copy()
        c_env["PATH"] = "/data/data/com.termux/files/usr/bin:" + c_env.get("PATH", "")
        c_env["LD_LIBRARY_PATH"] = "/data/data/com.termux/files/usr/lib:" + c_env.get("LD_LIBRARY_PATH", "")
        r = subprocess.run([cc, "-shared", "-fPIC", "-O2", "-o", tmp_so, FASTCLEAR_SRC, "-ldl"],
                           env=c_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        if r.returncode == 0 and os.path.isfile(tmp_so):
            os.replace(tmp_so, FASTCLEAR_SO)
            return FASTCLEAR_SO
    except Exception as e:
        log("nx_fastclear build skipped: %s" % e)
    return FASTCLEAR_SO if os.path.isfile(FASTCLEAR_SO) else None
# Swap policy: by default the UFS swapfile uses the same priority as zram, so the kernel
# spreads newly swapped pages across both. install.sh --ufs-swap-priority -> NX_UFS_SWAP_PRIORITY.
PREFER_UFS_SWAP = str(os.environ.get("NX_PREFER_UFS_SWAP", "1")).strip().lower() not in ("0", "false", "no", "off")
_UFS_PRIO_STATE = {"changed": False, "orig": None}
_UFS_SWAP_LOCK = threading.RLock()


def _swap_priorities():
    out = {}
    try:
        with open("/proc/swaps") as f:
            for line in f.read().splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 5:
                    out[parts[0]] = (int(parts[3]) // 1024, int(parts[4]))
    except Exception:
        pass
    return out


def _ufs_swap_setting():
    v = str(os.environ.get("NX_UFS_SWAP_PRIORITY", "match-zram") or "match-zram").strip().lower()
    if v in ("match-zram", "balanced"):
        return "match-zram"
    if v in ("ufs-first", "zram-first"):
        return v
    try:
        n = int(v)
        if -32768 <= n <= 32767:
            return str(n)
    except Exception:
        pass
    return "match-zram"


def _ufs_swap_target(prios):
    zram = [p for k, (_, p) in prios.items() if "zram" in k]
    zp = max(zram) if zram else 32758
    setting = _ufs_swap_setting()
    if setting == "match-zram":
        return zp
    if setting == "ufs-first":
        return min(32767, zp + 2)
    if setting == "zram-first":
        return zp - 1
    return int(setting)


def _ufs_swap_change_safe(path):
    """Changing priority needs swapoff. Allow it only with < 512 MiB in the swapfile and enough
    free RAM to move all of that data back while staying above the RAM reserve."""
    try:
        used_kb = None
        with open("/proc/swaps") as f:
            for line in f.read().splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 5 and parts[0] == path:
                    used_kb = int(parts[3])
        avail_kb = None
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    avail_kb = int(line.split()[1])
                    break
        if used_kb is None or avail_kb is None or used_kb >= 512 * 1024:
            return False
        reserve_kb = max(1024, RAM_RESERVE_MIB) * 1024
        return avail_kb - used_kb >= reserve_kb + 256 * 1024
    except Exception:
        return False


def prefer_ufs_swap_for_load(mid):
    """Apply the same configured swap policy before loading; never temporarily override it."""
    if PREFER_UFS_SWAP:
        _ensure_ufs_swap_active()


def restore_ufs_swap_priority():
    """After unloading, apply a pending priority change if it is now safe."""
    if PREFER_UFS_SWAP:
        _ensure_ufs_swap_active()


_NPU_K_CHOICES = ("f32", "f16", "bf16", "q8_0", "q4_0", "q4_1", "iq4_nl", "q5_0", "q5_1")


def _nx_npu_cache_type_k():
    v = str(os.environ.get("NX_NPU_CACHE_TYPE_K", "f16") or "f16").strip().lower()
    return v if v in _NPU_K_CHOICES else "f16"


# Default K cache type for HTP0 (Hexagon NPU) models. f16 because a q8_0 K cache kept in CPU RAM
# (--no-kv-offload) garbles NPU output at long context. install.sh --npu-cache-type-k -> NX_NPU_CACHE_TYPE_K.
NPU_CACHE_TYPE_K = _nx_npu_cache_type_k()
RAM_RECLAIM_CHUNK_BYTES = 256 * 1024 * 1024
RAM_RECLAIM_COOLDOWN_S = 0.5
RAM_CGROUP_MIN_HIGH_MIB = 512
NPU_HEADROOM_MIB = 3072
RAM_EMERGENCY_MIN_MIB = 512
RAM_GUARD_INTERVAL_S = 0.1
LLM_CGROUP_DIR = "/sys/fs/cgroup/nx_llm"
_GGUF_LAYERS_CACHE = {}


def _fmt_gib(mib):
    return "%.2f GiB" % (mib / 1024.0) if mib is not None else "unknown"


def _gguf_block_count(path):
    """Read *.block_count from a GGUF v2/v3 file header (<1 ms, cached)."""
    try:
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime_ns)
        if key in _GGUF_LAYERS_CACHE:
            return _GGUF_LAYERS_CACHE[key]
        import struct
        type_sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return None
            _ver, _n_tensors, n_kv = struct.unpack("<IQQ", f.read(20))
            def read_str():
                n = struct.unpack("<Q", f.read(8))[0]
                return f.read(n).decode("utf-8", "replace")
            def skip_val(t):
                if t == 8:
                    n = struct.unpack("<Q", f.read(8))[0]
                    f.seek(n, 1)
                elif t == 9:
                    et, cnt = struct.unpack("<IQ", f.read(12))
                    if et in type_sizes:
                        f.seek(type_sizes[et] * cnt, 1)
                    else:
                        for _ in range(cnt):
                            skip_val(et)
                else:
                    f.seek(type_sizes[t], 1)
            for _ in range(n_kv):
                k = read_str()
                t = struct.unpack("<I", f.read(4))[0]
                if k.endswith(".block_count"):
                    if t == 4:
                        val = struct.unpack("<I", f.read(4))[0]
                    elif t == 5:
                        val = struct.unpack("<i", f.read(4))[0]
                    elif t == 10:
                        val = struct.unpack("<Q", f.read(8))[0]
                    elif t == 11:
                        val = struct.unpack("<q", f.read(8))[0]
                    else:
                        skip_val(t)
                        continue
                    _GGUF_LAYERS_CACHE[key] = int(val)
                    return int(val)
                skip_val(t)
    except Exception:
        pass
    return None


_GGUF_ATTN_CACHE = {}
_KV_TYPE_BYTES = {
    "f32": 4.0, "f16": 2.0, "bf16": 2.0, "f8_e4m3": 1.0,
    "q8_0": 34.0 / 32.0, "q5_0": 22.0 / 32.0, "q5_1": 24.0 / 32.0,
    "q4_0": 18.0 / 32.0, "q4_1": 20.0 / 32.0, "iq4_nl": 18.0 / 32.0,
}
KV_OFFLOAD_HEADROOM_MIB = 512
LARGE_CTX_THRESHOLD = 65536


def _gguf_attention_meta(path):
    """Read attention/KV-relevant GGUF header fields (cached). Returns dict (possibly empty)."""
    try:
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime_ns)
        if key in _GGUF_ATTN_CACHE:
            return _GGUF_ATTN_CACHE[key]
        import struct
        fmt = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
        tsz = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
        wanted_suffix = (
            ".block_count", ".embedding_length", ".attention.head_count", ".attention.head_count_kv",
            ".attention.key_length", ".attention.value_length", ".attention.sliding_window",
            ".attention.sliding_window_pattern", ".attention.key_length_swa", ".attention.value_length_swa",
            ".attention.shared_kv_layers",
        )
        out = {}
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return {}
            _ver, _n_tensors, n_kv = struct.unpack("<IQQ", f.read(20))

            def read_str():
                n = struct.unpack("<Q", f.read(8))[0]
                return f.read(n).decode("utf-8", "replace")

            def read_val(t, keep_array=False):
                if t in fmt:
                    return struct.unpack(fmt[t], f.read(tsz[t]))[0]
                if t == 8:
                    return read_str()
                if t == 9:
                    et, cnt = struct.unpack("<IQ", f.read(12))
                    if keep_array and cnt <= 4096:
                        return [read_val(et) for _ in range(cnt)]
                    if et in tsz:
                        f.seek(tsz[et] * cnt, 1)
                    else:
                        for _ in range(cnt):
                            read_val(et)
                    return None
                raise ValueError("bad gguf type %d" % t)

            for _ in range(n_kv):
                k = read_str()
                t = struct.unpack("<I", f.read(4))[0]
                if k == "general.architecture" or k.endswith(wanted_suffix):
                    v = read_val(t, keep_array=k.endswith(".sliding_window_pattern"))
                    out[k.split(".", 1)[1] if "." in k and k != "general.architecture" else k] = v
                else:
                    read_val(t)
            # spark2_5 uses fused attn_qkv.weight which corrupts KV when on HTP0 with --no-kv-offload
            out["has_fused_qkv"] = (out.get("general.architecture") == "spark2_5")
        _GGUF_ATTN_CACHE[key] = out
        return out
    except Exception:
        return {}


def _cfg_int(cfg, key, default):
    try:
        v = cfg.get(key)
        if v is None or v == "":
            return default
        return int(v)
    except Exception:
        return default


def estimate_kv_cache_mib(info, cfg, type_k="f16", type_v="f16"):
    """Estimate llama-server KV cache size (MiB) for cfg ctx-size from GGUF attention metadata.

    Handles GQA (head_count_kv), per-head key/value lengths, and sliding-window attention
    (SWA layers only keep sliding_window + ubatch cells unless --swa-full).
    Falls back to a conservative per-layer estimate when metadata is missing.
    """
    ctx = max(0, _cfg_int(cfg, "ctx-size", 32768))
    ub = max(1, _cfg_int(cfg, "ubatch-size", 512))
    meta = _gguf_attention_meta(info.get("path", "")) if info else {}
    n_layers = int(meta.get("block_count") or _gguf_block_count(info.get("path", "")) or 32)
    n_head = meta.get("attention.head_count")
    if isinstance(n_head, list):
        n_head = max(n_head) if n_head else None
    n_head_kv = meta.get("attention.head_count_kv")
    embd = meta.get("embedding_length")
    k_len = meta.get("attention.key_length")
    v_len = meta.get("attention.value_length")
    bpk = _KV_TYPE_BYTES.get(str(type_k).lower(), 2.0)
    bpv = _KV_TYPE_BYTES.get(str(type_v).lower(), 2.0)

    def heads_kv(i):
        v = n_head_kv[i] if isinstance(n_head_kv, list) and i < len(n_head_kv) else n_head_kv
        if not v:
            v = n_head if not isinstance(n_head, list) else (n_head[i] if i < len(n_head) else None)
        return int(v) if v else 8

    def head_dim(i):
        if embd and n_head:
            h = n_head[i] if isinstance(n_head, list) and i < len(n_head) else (n_head if not isinstance(n_head, list) else None)
            if h:
                return float(embd) / float(h)
        return 128.0

    swa = meta.get("attention.sliding_window")
    pattern = meta.get("attention.sliding_window_pattern")
    swa_full = str(cfg.get("swa-full", "false")).lower() in ("true", "1", "yes", "on")
    total = 0.0
    for i in range(n_layers):
        is_swa = False
        if swa and not swa_full:
            if isinstance(pattern, list) and i < len(pattern):
                is_swa = bool(pattern[i])
            elif isinstance(pattern, int) and pattern > 0:
                # period N: every Nth layer is full attention (llama.cpp convention)
                is_swa = ((i + 1) % pattern) != 0
        cells = ctx
        if is_swa:
            cells = min(ctx, int(swa) + ub + 256)
        hk = heads_kv(i)
        kl = float(k_len) if k_len else head_dim(i)
        vl = float(v_len) if v_len else head_dim(i)
        total += cells * hk * (kl * bpk + vl * bpv)
    # compute/graph overhead that scales with context is not included; add small fixed margin
    return total / (1024.0 * 1024.0) + 64.0


def _ensure_ufs_swap_active():
    """Auto-activate the UFS swapfile and keep its priority consistent with the configured policy.

    Default (match-zram / balanced): read zram's current priority from /proc/swaps and use the same
    priority, falling back to 32758 if zram is not active. Changing an active swapfile's priority
    requires swapoff, so it is done only when safe; otherwise the swapfile is left untouched.
    """
    path = os.environ.get("NX_UFS_SWAP_PATH", "/data/local/swapfile") or "/data/local/swapfile"
    with _UFS_SWAP_LOCK:
        try:
            if not os.path.isfile(path):
                return
            prios = _swap_priorities()
            target = _ufs_swap_target(prios)
            if path not in prios:
                subprocess.run(["swapon", "-p", str(target), path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                return
            if not PREFER_UFS_SWAP:
                return
            setting = _ufs_swap_setting()
            relative = setting in ("match-zram", "ufs-first", "zram-first")
            if not relative and int(setting) <= 0:
                return  # legacy non-positive numeric priority: only used when first activating
            if relative and not any("zram" in k for k in prios):
                return  # wait for zram rather than cycling an active swapfile
            _, cur = prios[path]
            if cur == target or not _ufs_swap_change_safe(path):
                return
            off = subprocess.run(["swapoff", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
            if off.returncode != 0:
                log("Could not turn off UFS swap to change its priority")
                return
            result = subprocess.run(["swapon", "-p", str(target), path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            if result.returncode != 0:
                subprocess.run(["swapon", "-p", str(cur), path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
                log("Could not change UFS swap priority; restored priority %d" % cur)
                return
            zram = [p for k, (_, p) in prios.items() if "zram" in k]
            log("UFS swap priority %d -> %d (policy %s, zram %s)" % (cur, target, setting, max(zram) if zram else "inactive"))
        except Exception:
            pass


def _zram_swap_free_mb():
    """Return free MiB on zram/zswap devices."""
    total_kb = 0
    used_kb = 0
    try:
        with open("/proc/swaps", "r") as f:
            for line in f.read().splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 4 and "zram" in parts[0]:
                    total_kb += int(parts[2])
                    used_kb += int(parts[3])
    except Exception:
        pass
    return max(0, total_kb - used_kb) // 1024


def _storage_swap_stats_mb():
    """Return (total_mib, used_mib, free_mib) across non-zram (storage) swap devices."""
    _ensure_ufs_swap_active()
    total_kb = 0
    used_kb = 0
    try:
        with open("/proc/swaps", "r") as f:
            for line in f.read().splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 4 and "zram" not in parts[0]:
                    total_kb += int(parts[2])
                    used_kb += int(parts[3])
    except Exception:
        pass
    free_kb = max(0, total_kb - used_kb)
    return total_kb // 1024, used_kb // 1024, free_kb // 1024


def _storage_swap_free_mb():
    return _storage_swap_stats_mb()[2]


def _storage_swap_used_mb():
    return _storage_swap_stats_mb()[1]


def _swap_breakdown_fields():
    """Structured UFS (storage) swap + zram stats for the dashboard, read-only (no swapon side effects)."""
    ufs_total_kb = ufs_used_kb = 0
    zram_total_kb = zram_used_kb = 0
    ufs_active = False
    try:
        with open("/proc/swaps", "r") as f:
            for line in f.read().splitlines()[1:]:
                parts = line.split()
                if len(parts) < 4:
                    continue
                try:
                    t_kb = int(parts[2])
                    u_kb = int(parts[3])
                except ValueError:
                    continue
                if "zram" in parts[0]:
                    zram_total_kb += t_kb
                    zram_used_kb += u_kb
                else:
                    ufs_total_kb += t_kb
                    ufs_used_kb += u_kb
                    ufs_active = True
    except Exception:
        pass
    mb = 1024
    return {
        "ufs_swap_total_mb": ufs_total_kb // mb,
        "ufs_swap_used_mb": ufs_used_kb // mb,
        "ufs_swap_free_mb": max(0, ufs_total_kb - ufs_used_kb) // mb,
        "ufs_swap_active": bool(ufs_active),
        "zram_total_mb": zram_total_kb // mb,
        "zram_used_mb": zram_used_kb // mb,
        "zram_free_mb": max(0, zram_total_kb - zram_used_kb) // mb,
    }


def _cgroup_current_mb():
    try:
        with open(os.path.join(LLM_CGROUP_DIR, "memory.current"), "r") as f:
            return int(f.read().strip()) // (1024 * 1024)
    except Exception:
        return None


def _set_llm_cgroup_high(high_mib):
    try:
        p = os.path.join(LLM_CGROUP_DIR, "memory.high")
        if os.path.exists(p):
            val = "max\n" if high_mib is None else f"{int(high_mib) * 1024 * 1024}\n"
            with open(p, "w") as f:
                f.write(val)
    except Exception:
        pass


def _prepare_llm_cgroup(high_mib=None):
    try:
        os.makedirs(LLM_CGROUP_DIR, exist_ok=True)
        for fn in ("memory.max", "memory.swap.max"):
            p = os.path.join(LLM_CGROUP_DIR, fn)
            if os.path.exists(p):
                try:
                    with open(p, "w") as f:
                        f.write("max\n")
                except Exception:
                    pass
        _set_llm_cgroup_high(high_mib)
    except Exception:
        pass


def _attach_self_to_llm_cgroup():
    """preexec_fn: place llama-server inside /sys/fs/cgroup/nx_llm before exec."""
    try:
        with open(os.path.join(LLM_CGROUP_DIR, "cgroup.procs"), "w") as f:
            f.write(f"{os.getpid()}\n")
    except Exception:
        pass


def _ensure_llm_cgroup(pid, high_mib=None):
    """Ensure llama-server is in /sys/fs/cgroup/nx_llm with memory.high applied."""
    try:
        _prepare_llm_cgroup(high_mib)
        with open(os.path.join(LLM_CGROUP_DIR, "cgroup.procs"), "w") as f:
            f.write(f"{int(pid)}\n")
    except Exception:
        pass


def _reclaim_to_swap(target_bytes=RAM_RECLAIM_CHUNK_BYTES, include_apps=False, include_llm=True):
    """Proactively push idle/swappable pages to storage swap via cgroup v2 memory.reclaim."""
    targets = []
    if include_apps:
        targets.append("/sys/fs/cgroup/apps/memory.reclaim")
    if include_llm:
        targets.append(os.path.join(LLM_CGROUP_DIR, "memory.reclaim"))
    for p in targets:
        if os.path.exists(p):
            try:
                with open(p, "w") as f:
                    f.write(f"{int(target_bytes)}\n")
            except Exception:
                pass


def _reclaim_write(path, text):
    try:
        fd = os.open(path, os.O_WRONLY)
        try:
            os.write(fd, text.encode())
        finally:
            os.close(fd)
        return True
    except Exception:
        return False


def _reserve_reclaim(deficit_mib, include_llm=True, aggressive=False):
    """Push reclaimable memory out of RAM: app cgroup (anon -> zram/UFS swap, file cache),
    root/system cgroups, and the llama-server cgroup. Returns nothing; caller re-reads MemAvailable."""
    amount = int(max(256, deficit_mib)) * 1024 * 1024
    # swappiness=200 lets the kernel swap anon pages rather than only dropping file cache.
    _reclaim_write("/sys/fs/cgroup/apps/memory.reclaim", "%d swappiness=200" % amount) or \
        _reclaim_write("/sys/fs/cgroup/apps/memory.reclaim", str(amount))
    if aggressive:
        _reclaim_write("/sys/fs/cgroup/memory.reclaim", str(amount))
        _reclaim_write("/sys/fs/cgroup/system/memory.reclaim", str(amount // 2))
    if include_llm:
        _reclaim_write(os.path.join(LLM_CGROUP_DIR, "memory.reclaim"), "%d swappiness=200" % amount) or \
            _reclaim_write(os.path.join(LLM_CGROUP_DIR, "memory.reclaim"), str(amount))


def _sdcard_alive():
    try:
        os.stat(AI_DIR)
        os.listdir(MODELS_DIR)
        return True
    except Exception:
        return False


def _enforce_ram_reserve_step(avail_mib, cur_high_mib):
    """Closed-loop controller: tighten cgroup memory.high and reclaim when MemAvailable < 1536 MiB."""
    deficit_mib = max(256, RAM_RECLAIM_TARGET_MIB - int(avail_mib))
    cg_cur = _cgroup_current_mb()
    new_high = cur_high_mib
    if cg_cur is not None and cg_cur > RAM_CGROUP_MIN_HIGH_MIB:
        proposed = max(RAM_CGROUP_MIN_HIGH_MIB, cg_cur - deficit_mib)
        if new_high is None or proposed < new_high:
            new_high = proposed
            _set_llm_cgroup_high(new_high)
    _reclaim_to_swap(deficit_mib * 1024 * 1024, include_apps=True, include_llm=(avail_mib < RAM_RESERVE_MIB + 256))
    return new_high


def plan_swap_assisted_load(mid, info, cfg, avail_mib, swap_free_mib):
    """Plan hybrid NPU + CPU/swap placement so unswappable HTP0 DMA-buf never breaches the 1 GiB RAM reserve."""
    plan = {
        "hybrid": False,
        "ngl": None,
        "total_layers": None,
        "est_htp_mib": 0.0,
        "no_mmproj_offload": False,
        "cgroup_high_mib": None,
    }
    if avail_mib is None:
        return plan
    device = str(cfg.get("device", "HTP0")).upper()
    cpu_only = device in ("CPU", "NONE")
    gguf_mib = int(info.get("size") or 0) / (1024.0 * 1024.0)
    mmproj_mib = 0.0
    mp = find_mmproj_for(mid, cfg)
    if mp and os.path.isfile(mp):
        try:
            mmproj_mib = os.path.getsize(mp) / (1024.0 * 1024.0)
        except Exception:
            pass
    total_mib = gguf_mib + mmproj_mib
    runtime_overhead_mib = 1536.0

    # KV cache estimate. By default the KV cache lives on the offload device (HTP0 = pinned,
    # unswappable DMA/FastRPC memory). If weights + KV cannot fit in safe physical RAM, keep the
    # user's ctx-size but move the KV cache to swappable CPU RAM with --no-kv-offload.
    ctx_size = _cfg_int(cfg, "ctx-size", 32768)
    user_ctk = str(cfg.get("cache-type-k") or cfg.get("ctk") or "").strip()
    user_ctv = str(cfg.get("cache-type-v") or cfg.get("ctv") or "").strip()
    kv_f16_mib = estimate_kv_cache_mib(info, cfg, user_ctk or "f16", user_ctv or "f16")
    safe_ram_mib = float(avail_mib) - RAM_RESERVE_MIB - KV_OFFLOAD_HEADROOM_MIB
    plan.update({
        "ctx_size": ctx_size,
        "est_kv_mib": kv_f16_mib,
        "no_kv_offload": False,
        "cache_type_k": None,
        "cache_type_v": None,
    })
    kv_needs_cpu = (not cpu_only) and (total_mib + kv_f16_mib + 512.0 > safe_ram_mib)
    if kv_needs_cpu:
        plan["no_kv_offload"] = True
        if device in ("HTP0", "HTP") and not user_ctk and NPU_CACHE_TYPE_K != "f16":
            plan["cache_type_k"] = NPU_CACHE_TYPE_K
        if ctx_size >= LARGE_CTX_THRESHOLD:
            # Quantize KV to q8_0 (~half of f16) unless the user picked a cache type.
            # HTP0 (Hexagon NPU) is excluded: a q8_0 K cache kept in CPU RAM (--no-kv-offload)
            # garbles NPU output at long context, so NPU models keep the f16 K cache by default.
            # An explicit cache-type-k in models.ini still wins (see _build_cmd).
            if not user_ctk and device not in ("HTP0", "HTP"):
                plan["cache_type_k"] = "q8_0"
            # Quantized V cache requires Flash Attention, and HTP0 disables Flash Attention
            # ("Flash Attention over K/V rows not supported"), so keep V at f16 on HTP0 and only
            # quantize K. Other devices get q8_0 for V too.
            if not user_ctv and device not in ("HTP0", "HTP"):
                plan["cache_type_v"] = "q8_0"
        plan["est_kv_mib"] = estimate_kv_cache_mib(
            info, cfg, plan["cache_type_k"] or user_ctk or "f16", plan["cache_type_v"] or user_ctv or "f16")

    # Fast path: model + mmproj + runtime fits comfortably in main RAM while keeping >= 1 GiB free.
    # With the KV cache kept on HTP0 this also requires weights + KV to fit in safe physical RAM;
    # when the KV cache is moved to CPU RAM it is swappable, so only the (pinned) weights must fit.
    weights_fit = (avail_mib - total_mib - runtime_overhead_mib) >= RAM_RESERVE_MIB
    if weights_fit and (plan["no_kv_offload"] or (avail_mib - total_mib - kv_f16_mib) >= RAM_RESERVE_MIB + KV_OFFLOAD_HEADROOM_MIB):
        plan["cgroup_high_mib"] = max(2048, int(avail_mib - RAM_RESERVE_MIB - 512))
        return plan

    # Swap-assisted path: cap unswappable NPU DMA-buf and bound cgroup RAM so UFS swap holds overflow weights
    if cpu_only:
        plan["hybrid"] = True
        plan["cgroup_high_mib"] = max(1024, int(avail_mib - RAM_RESERVE_MIB - 1024))
        return plan

    n_layers = _gguf_block_count(info["path"]) or 32
    try:
        req_ngl = int(cfg.get("n-gpu-layers", 99))
    except Exception:
        req_ngl = 99
    # 1.15x accounts for HTP0 KV cache + scratch/alignment overhead per offloaded layer
    per_layer_mib = max(1.0, (gguf_mib * 1.15) / max(1, n_layers))
    htp_budget_mib = max(0.0, float(avail_mib) - RAM_RESERVE_MIB - NPU_HEADROOM_MIB)
    safe_ngl = min(req_ngl, max(0, int(htp_budget_mib / per_layer_mib)))
    # Keep output.weight swappable on CPU when model requires swap assistance
    if safe_ngl >= n_layers:
        safe_ngl = max(0, n_layers - 1)
    est_htp_mib = safe_ngl * per_layer_mib
    # Bound cgroup RAM so HTP0 DMA-buf + cgroup RAM always leaves >= 1 GiB MemAvailable (+ headroom)
    cg_high_mib = int(max(1024, min(2048, float(avail_mib) - est_htp_mib - RAM_RESERVE_MIB - 1024)))
    plan.update({
        "hybrid": True,
        "ngl": safe_ngl,
        "total_layers": n_layers,
        "est_htp_mib": est_htp_mib,
        "no_mmproj_offload": True,
        "cgroup_high_mib": cg_high_mib,
    })
    return plan


def model_load_bytes(mid, info, cfg):
    """Lower bound of memory a text model needs: its GGUF file plus the vision projector it loads."""
    total = int(info.get("size") or 0)
    try:
        mp = find_mmproj_for(mid, cfg)
        if mp and os.path.isfile(mp):
            total += os.path.getsize(mp)
    except Exception:
        pass
    return total


def kv_guard_mib(mid, info, cfg):
    # KV cache MiB the model will allocate at its saved ctx-size, using the cache types the router will launch with.
    try:
        device = str(cfg.get("device", "HTP0")).upper()
        ctx_size = _cfg_int(cfg, "ctx-size", 32768)
        user_ctk = str(cfg.get("cache-type-k") or cfg.get("ctk") or "").strip()
        user_ctv = str(cfg.get("cache-type-v") or cfg.get("ctv") or "").strip()
        ctk = user_ctk or (NPU_CACHE_TYPE_K if device in ("HTP0", "HTP") else "f16")
        ctv = user_ctv or "f16"
        # Non-NPU devices still get the q8_0 default for large ctx with KV in CPU RAM.
        if ctx_size >= LARGE_CTX_THRESHOLD and device not in ("HTP0", "HTP", "CPU", "NONE"):
            ctk = user_ctk or "q8_0"
            ctv = user_ctv or "q8_0"
        return max(0.0, estimate_kv_cache_mib(info, cfg, ctk, ctv))
    except Exception:
        return 0.0


def ram_guard_precheck(mid, needed_bytes, available_mib, reserve_mib=None, storage_swap_free_mib=None):
    """Refuse before start only if main RAM + UFS swap + usable zram combined cannot hold the model with the reserve."""
    reserve = RAM_RESERVE_MIB if reserve_mib is None else reserve_mib
    if available_mib is None:
        return None
    swap_free = _storage_swap_free_mb() if storage_swap_free_mib is None else (storage_swap_free_mib or 0)
    zram_free = _zram_swap_free_mb()
    # Count 100% of UFS disk swap + 50% of free zram as effective compressed headroom
    effective_zram = int(zram_free * 0.5)
    needed_mib = needed_bytes / (1024.0 * 1024.0)
    combined_mib = available_mib + swap_free + effective_zram
    if combined_mib < reserve:
        return ("Loading stopped to keep at least 1 GB of RAM free: %s was not started because only %s of "
                "RAM, %s of UFS swap, and %s of zram are free." % (mid, _fmt_gib(available_mib), _fmt_gib(swap_free), _fmt_gib(zram_free)))
    if combined_mib - needed_mib < reserve:
        return ("Loading stopped to keep at least 1 GB of RAM free: %s was not started because its files need "
                "at least %s and combined available RAM (%s) + UFS swap (%s) + usable zram (%s) would leave less than 1 GB free."
                % (mid, _fmt_gib(needed_mib), _fmt_gib(available_mib), _fmt_gib(swap_free), _fmt_gib(effective_zram)))
    return None


def ram_guard_runtime_check(available_mib, reserve_mib=None, storage_swap_free_mib=None, low_duration_s=0.0):
    """Emergency OOM safeguard: only stop a load when RAM is critically low AND storage swap is exhausted."""
    reserve = RAM_RESERVE_MIB if reserve_mib is None else reserve_mib
    if available_mib is None:
        return False
    swap_free = _storage_swap_free_mb() if storage_swap_free_mib is None else (storage_swap_free_mib or 0)
    if swap_free <= 0:
        # No storage swap active: fall back to strict 1 GiB main RAM reserve.
        return available_mib < reserve
    if available_mib < RAM_EMERGENCY_MIN_MIB and swap_free < 512:
        return True
    if available_mib < reserve and swap_free < 256 and low_duration_s >= 20.0:
        return True
    return False


LOAD_PREP_LOCK = threading.Lock()


def _mem_available_mb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except Exception:
        pass
    return None


def _kill_owned_leftovers(exclude_pids):
    """Stop llama-server / sd-cli processes that belong to NX-AI but are no longer tracked
    (e.g. left over from an earlier router process). Only binaries under LLAMA_HOME or
    processes using files under AI_DIR are touched; other Android apps are never touched."""
    killed = []
    try:
        pids = [d for d in os.listdir("/proc") if d.isdigit()]
    except Exception:
        return killed
    me = os.getpid()
    for d in pids:
        pid = int(d)
        if pid == me or pid in exclude_pids:
            continue
        try:
            with open("/proc/" + d + "/cmdline", "rb") as f:
                args = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        except Exception:
            continue
        if not args:
            continue
        exe = os.path.basename(args[0])
        if exe not in ("llama-server", "sd-cli", "sd"):
            continue
        if exe in ("sd-cli", "sd") and (IMAGE_GEN_ACTIVE.get("running") or _video_jobs_pending()):
            continue
        owned = args[0].startswith(LLAMA_HOME) or any(a.startswith(AI_DIR) for a in args[1:])
        if not owned:
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            killed.append(pid)
        except Exception:
            pass
    if killed:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and any(os.path.exists("/proc/%d" % k) for k in killed):
            time.sleep(0.2)
        for k in killed:
            if os.path.exists("/proc/%d" % k):
                try:
                    os.kill(k, signal.SIGKILL)
                except Exception:
                    pass
        log("Stopped leftover NX-AI processes before load: %s" % killed)
    return killed


def _stop_video_jobs_and_wait(timeout=15):
    if not NX_VIDEO:
        return 0
    try:
        with NX_VIDEO._LOCK:
            jids = [j["id"] for j in NX_VIDEO._JOBS.values() if j.get("status") in ("queued", "running", "converting")]
        for jid in jids:
            NX_VIDEO.cancel_job(jid)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with NX_VIDEO._LOCK:
                procs = list(NX_VIDEO._PROCS.values())
                active = [j for j in NX_VIDEO._JOBS.values() if j.get("status") in ("running", "converting")]
            if all(p.poll() is not None for p in procs) and not active:
                break
            time.sleep(0.2)
        if jids:
            log("Stopped %d video job(s) before load" % len(jids))
        return len(jids)
    except Exception as e:
        log("Could not stop video jobs before load: %s" % e)
        return 0


def _video_jobs_pending():
    if not NX_VIDEO:
        return False
    try:
        with NX_VIDEO._LOCK:
            return any(j.get("status") in ("queued", "running", "converting") for j in NX_VIDEO._JOBS.values())
    except Exception:
        return False


def wait_for_active_media_generation(reason, timeout=1800):
    """Loading or selecting a model must not stop an image/video generation that is still
    running. Wait until it finishes (image and video share IMAGE_GEN_LOCK). Returns True
    when no media generation is active."""
    start = time.monotonic()
    logged = False
    while True:
        if not IMAGE_GEN_ACTIVE.get("running") and not _video_jobs_pending():
            if IMAGE_GEN_LOCK.acquire(timeout=0.5):
                try:
                    if not IMAGE_GEN_ACTIVE.get("running") and not _video_jobs_pending():
                        return True
                finally:
                    IMAGE_GEN_LOCK.release()
        if not logged:
            log("Active image/video generation is running; waiting for it to finish before %s (not stopping it)" % reason)
            logged = True
        if time.monotonic() - start > timeout:
            log("Timed out waiting for active media generation before %s; leaving it running" % reason)
            return False
        time.sleep(0.5)


def free_memory_before_load(reason, keep_llm=None):
    """Free memory used by NX-AI before a model is loaded or selected:
    stop running image/video generation (sd-cli) and wait for it to exit, stop the
    resident llama-server (unless it is keep_llm) and wait for it to exit, and clean up
    untracked NX-AI llama-server/sd-cli leftovers. Never touches other Android apps."""
    with LOAD_PREP_LOCK:
        before = _mem_available_mb()
        # Never stop an active image/video generation to free memory for a load/selection.
        wait_for_active_media_generation(reason)
        stopped_img = False
        stopped_vid = 0
        with MANAGER.lock:
            llm_kept = bool(keep_llm and MANAGER.current_model == keep_llm and MANAGER._is_alive())
            tracked = MANAGER.proc.pid if MANAGER.proc is not None else None
        if not llm_kept:
            MANAGER.unload()  # SIGTERM, waits for exit, SIGKILL fallback
        with MANAGER.lock:
            tracked2 = MANAGER.proc.pid if MANAGER.proc is not None and MANAGER._is_alive() else None
        _kill_owned_leftovers({p for p in (tracked, tracked2) if p})
        after = _mem_available_mb()
        msg = "Memory cleared before %s: MemAvailable %s MiB -> %s MiB" % (reason, before, after)
        if llm_kept:
            msg += " (kept loaded %s)" % keep_llm
        if stopped_img:
            msg += ", image generation stopped"
        if stopped_vid:
            msg += ", video jobs stopped: %d" % stopped_vid
        log(msg)
        return {"mem_available_before_mb": before, "mem_available_after_mb": after}



MANAGER = ModelManager()

if NX_VIDEO:
    NX_VIDEO.SHARED_LOCK = IMAGE_GEN_LOCK
    NX_VIDEO.BEFORE_RUN = lambda: MANAGER.unload()
    NX_VIDEO.LOG_FN = log


# ---------------------------------------------------------------- HTTP API helpers
DEVICES_CACHE = {"at": 0, "list": []}


def list_devices():
    if time.time() - DEVICES_CACHE["at"] < 600 and DEVICES_CACHE["list"]:
        return DEVICES_CACHE["list"]
    devs = []
    try:
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = LLAMA_LIB
        out = subprocess.run([LLAMA_SERVER, "--list-devices"], capture_output=True, text=True, env=env, timeout=15)
        for line in (out.stdout + out.stderr).splitlines():
            m = re.match(r"\s+(\S+):\s+(.*)$", line)
            if m:
                devs.append({"name": m.group(1), "desc": m.group(2).strip()})
    except Exception:
        pass
    if devs:
        DEVICES_CACHE.update(at=time.time(), list=devs)
    return devs


KNOWN_MODELS = set(scan_models().keys())
KNOWN_LOCK = threading.Lock()


def kv_estimate(cfg, info=None):
    if info is not None:
        try:
            return int(kv_guard_mib(None, info, cfg) * 1024 * 1024)
        except Exception:
            pass
    try:
        ctx = int(cfg.get("ctx-size", 32768))
    except Exception:
        ctx = 32768
    return int(ctx * 65536)


def models_detail():
    models = scan_models()
    out = []
    for mid, info in models.items():
        cfg, _ = effective_config(mid)
        out.append({
            "id": mid,
            "filename": info["filename"],
            "size": info["size"],
            "quant": quant_of(mid),
            "configured": info["configured"],
            "device": cfg.get("device", "HTP0"),
            "ctx_size": cfg.get("ctx-size"),
            "n_gpu_layers": cfg.get("n-gpu-layers"),
            "ubatch_size": cfg.get("ubatch-size"),
            "cache_ram": cfg.get("cache-ram"),
            "threads": cfg.get("threads"),
            "type": "llm",
            "ready": True,
            "downloading": False,
            "vision": bool(find_mmproj_for(mid, cfg)),
            "mmproj": os.path.basename(find_mmproj_for(mid, cfg)) if find_mmproj_for(mid, cfg) else None,
            "ram_estimate": info["size"] + kv_estimate(cfg, info),
            "status": MANAGER.status_of(mid),
        })
    out.extend(scan_image_models())
    if NX_VIDEO:
        out.extend(NX_VIDEO.scan_video_models(selected_id=get_selected_media_model()))
    return out


def status_payload():
    snap = MANAGER.snapshot()
    mem = read_meminfo()
    total = mem.get("MemTotal") or 0
    avail = mem.get("MemAvailable") or mem.get("MemFree") or 0
    used = max(0, total - avail)
    zram_total = mem.get("SwapTotal") or 0
    zram_free = mem.get("SwapFree") or 0
    zram_used = max(0, zram_total - zram_free)
    log_timings = last_timings()
    with TELEMETRY_LOCK:
        timings = {
            "prompt_tps": LAST_TIMINGS["prompt_tps"] if LAST_TIMINGS["prompt_tps"] is not None else log_timings.get("prompt_tps"),
            "gen_tps": LAST_TIMINGS["gen_tps"] if LAST_TIMINGS["gen_tps"] is not None else log_timings.get("gen_tps"),
            "prompt_tokens": LAST_TIMINGS["prompt_tokens"] if LAST_TIMINGS["prompt_tokens"] is not None else log_timings.get("prompt_tokens"),
            "gen_tokens": LAST_TIMINGS["gen_tokens"] if LAST_TIMINGS["gen_tokens"] is not None else log_timings.get("gen_tokens"),
            "ttft_ms": LAST_TIMINGS["ttft_ms"],
        }
        toks_series = list(TOKS_SERIES)
    gpu_info = read_gpu_info()
    batt_info = read_battery_info()
    storage_info = read_storage_info()
    swaps = read_swaps()
    snap.update({
        "version": VERSION,
        "port": LISTEN_PORT,
        "lan_ip": lan_ip(),
        "memory": {
            "total": total,
            "available": avail,
            "free": mem.get("MemFree") or 0,
            "used": used,
            "used_percent": round((used / total) * 100.0, 1) if total else 0.0,
            "zram_total": zram_total,
            "zram_used": zram_used,
            "swap_devices": swaps,
            **_swap_breakdown_fields(),
        },
        "cpu_percent": cpu_percent(),
        "cpu_cores": os.cpu_count(),
        "soc_temp_c": read_soc_temp(),
        "battery_temp_c": batt_info["temp_c"],
        "battery_percent": batt_info["percent"],
        "gpu_busy_pct": gpu_info["busy_pct"],
        "gpu_freq_mhz": gpu_info["freq_mhz"],
        "storage": storage_info,
        "active_downloads": active_downloads_count(),
        "image_gen_active": dict(IMAGE_GEN_ACTIVE),
        "toks_series": toks_series,
        "system_uptime": system_uptime(),
        "router_uptime": round(time.time() - MANAGER.started_at, 1),
        "idle_minutes": SETTINGS.get("idle_minutes", 15),
        "last_timings": timings,
        "devices": list_devices(),
        "soc": "Snapdragon 8 Elite (SM8750) · Hexagon NPU + Adreno 830",
        "models_count": len(scan_models()) + len(scan_image_models()),
    })
    try:
        snap["loadavg"] = round(os.getloadavg()[0], 2)
    except Exception:
        snap["loadavg"] = None
    try:
        with TELEMETRY_LOCK:
            _rq = list(RECENT_REQUESTS)
        snap["recent_requests"] = _live_request_rows() + _rq
    except Exception:
        pass
    return snap


def _live_request_rows():
    """Active / queued generation requests, shown at the top of Recent Requests."""
    rows = []
    if NX_CANCEL is None:
        return rows
    now = time.time()
    video_jobs = {}
    if NX_VIDEO is not None:
        try:
            with NX_VIDEO._LOCK:
                video_jobs = {jid: dict(j) for jid, j in NX_VIDEO._JOBS.items()}
        except Exception:
            video_jobs = {}
    seen_video = set()
    try:
        snap = MANAGER.snapshot()
    except Exception:
        snap = {}
    for r in NX_CANCEL.snapshot():
        if r.get("cancelled"):
            continue
        kind = r.get("kind")
        mode = {"text": "text", "image": "image", "video": "video", "agent": "text"}.get(kind, "text")
        state = r.get("state") or "processing"
        model = r.get("model")
        if kind == "text" and snap.get("loading_model") and not snap.get("loaded_model"):
            state = "queued"
        if kind == "video" and r.get("job_id"):
            vj = video_jobs.get(r.get("job_id"))
            seen_video.add(r.get("job_id"))
            if vj:
                model = model or vj.get("model")
                if vj.get("status") == "queued":
                    state = "queued"
                elif vj.get("status") in ("done", "failed", "cancelled", "canceled"):
                    continue
        if kind == "image" and r.get("job_id") and NX_JOBS is not None:
            ij = NX_JOBS.get(r.get("job_id"))
            if ij and ij.get("status") == "queued":
                state = "queued"
            model = model or (ij.get("model") if ij else None)
        started = r.get("created") or now
        rows.append({
            "id": "live-" + r["rid"],
            "request_id": r["rid"],
            "ts": int(started * 1000),
            "model": model or "",
            "mode": mode,
            "duration_s": round(max(0.0, now - started), 1),
            "ttft_ms": None,
            "prompt_tokens": None,
            "gen_tokens": None,
            "prompt_tps": None,
            "gen_tps": None,
            "status": None,
            "state": state,
            "live": True,
            "source": "ui" if r.get("ui") else "openai",
        })
    # video jobs that are active but have no registry record (e.g. started before this feature)
    for jid, vj in video_jobs.items():
        if jid in seen_video or vj.get("status") not in ("queued", "running", "converting"):
            continue
        started = vj.get("started_at") or vj.get("created_at") or now
        rows.append({
            "id": "live-" + jid, "request_id": jid, "ts": int(started * 1000), "model": vj.get("model") or "",
            "mode": "video", "duration_s": round(max(0.0, now - started), 1), "ttft_ms": None,
            "prompt_tokens": None, "gen_tokens": None, "prompt_tps": None, "gen_tps": None,
            "status": None, "state": "queued" if vj.get("status") == "queued" else "processing",
            "live": True, "source": "ui",
        })
    rows.sort(key=lambda x: x["ts"], reverse=True)
    return rows


def telemetry_bundle():
    st = status_payload()
    with TELEMETRY_LOCK:
        hist = list(TELEMETRY_HISTORY)
        reqs = list(RECENT_REQUESTS)
        stats = dict(SESSION_STATS)
    live = _live_request_rows()
    return {
        "status": st,
        "models": models_detail(),
        "history": hist,
        "recent_requests": live + reqs,
        "session_stats": stats,
        "downloads": DOWNLOADS.list(),
    }


def telemetry_loop():
    last_models_sig = models_dir_signature()
    while True:
        try:
            mem = read_meminfo()
            total = mem.get("MemTotal") or 0
            avail = mem.get("MemAvailable") or mem.get("MemFree") or 0
            used = max(0, total - avail)
            zram_total = mem.get("SwapTotal") or 0
            zram_used = max(0, zram_total - (mem.get("SwapFree") or 0))
            cpu = cpu_percent()
            temp = read_soc_temp()
            snap = MANAGER.snapshot()
            timings = last_timings()
            point = {
                "ts": int(time.time() * 1000),
                "ram_pct": round((used / total) * 100.0, 1) if total else 0.0,
                "ram_used": used,
                "ram_total": total,
                "zram_used": zram_used,
                "zram_total": zram_total,
                "cpu_pct": cpu if cpu is not None else 0.0,
                "soc_temp_c": temp,
                "gen_tps": timings.get("gen_tps"),
                "active_requests": snap["active_requests"],
            }
            with TELEMETRY_LOCK:
                TELEMETRY_HISTORY.append(point)
            cur_sig = models_dir_signature()
            if cur_sig != last_models_sig:
                last_models_sig = cur_sig
                _, added, removed = refresh_known_models()
                if added or removed:
                    log(f"Auto-detected models change: +{added} -{removed}")
            notify_events()
        except Exception:
            pass
        time.sleep(1.0)


def log_path_for(name):
    return {"router": ROUTER_LOG, "worker": WORKER_LOG}.get(name or "router")


ROUTE_HTML_MAP = {
    "/": "index.html",
    "/index.html": "index.html",
    "/admin": "admin/index.html",
    "/admin/": "admin/index.html",
    "/admin/models": "admin/models/index.html",
    "/admin/models/": "admin/models/index.html",
    "/admin/chat": "admin/chat/index.html",
    "/admin/chat/": "admin/chat/index.html",
    "/chat": "admin/chat/index.html",
    "/chat/": "admin/chat/index.html",
    "/admin/logs": "admin/logs/index.html",
    "/admin/logs/": "admin/logs/index.html",
    "/admin/settings": "admin/settings/index.html",
    "/admin/settings/": "admin/settings/index.html",
    "/admin/api": "admin/settings/index.html",
    "/admin/api/": "admin/settings/index.html",
}


class RouterHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "NXAIRouter/" + VERSION

    def log_message(self, fmt, *args):
        # keep SSE polling noise minimal
        msg = fmt % args
        if "/api/events" in msg or "/api/logs/stream" in msg:
            return
        print(f"[http] {self.address_string()} - {msg}", flush=True)

    def _send(self, code, body, ctype, cache_control="no-cache"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", cache_control)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json; charset=utf-8")

    def _serve_static(self, rel_path, immutable=False):
        base = os.path.realpath(UI_DIR)
        full = os.path.realpath(os.path.join(base, rel_path.lstrip("/")))
        if not (full == base or full.startswith(base + os.sep)):
            return self._send_json(403, {"error": "Forbidden"})
        if os.path.isdir(full):
            full = os.path.join(full, "index.html")
        if not os.path.isfile(full):
            return None
        ctype, _ = mimetypes.guess_type(full)
        if not ctype:
            ctype = "application/octet-stream"
        elif ctype.startswith("text/") and "charset=" not in ctype:
            ctype += "; charset=utf-8"
        if immutable:
            cache = "public, max-age=31536000, immutable"
        elif full.endswith(".html"):
            cache = "no-cache, no-store, must-revalidate"
        else:
            cache = "no-cache"
        with open(full, "rb") as f:
            data = f.read()
        self._send(200, data, ctype, cache_control=cache)
        return True

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b""
        self._raw_body = raw
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _models_payload(self):
        models = scan_models()
        data = []
        for mid, info in models.items():
            data.append({
                "id": mid,
                "object": "model",
                "owned_by": "llamacpp",
                "created": info["created"],
                "size": info["size"],
                "path": info["path"],
                "status": {"value": MANAGER.status_of(mid)},
            })
        return {"object": "list", "data": data}

    def _handle_sse_events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.close_connection = True

        last_seq = -1
        try:
            while True:
                payload = json.dumps(telemetry_bundle(), separators=(",", ":"))
                msg = f"event: telemetry\ndata: {payload}\n\n".encode("utf-8")
                self.wfile.write(msg)
                self.wfile.flush()
                with EVENT_COND:
                    last_seq = EVENT_SEQ
                    EVENT_COND.wait_for(lambda: EVENT_SEQ != last_seq, timeout=15.0)
                    if EVENT_SEQ == last_seq:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _handle_sse_logs(self, name):
        p = log_path_for(name)
        if not p:
            return self._send_json(400, {"error": "file must be 'router' or 'worker'"})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.close_connection = True

        try:
            content, pos = tail_file(p)
            init_data = json.dumps({"file": name, "content": content, "size": pos}, separators=(",", ":"))
            self.wfile.write(f"event: init\ndata: {init_data}\n\n".encode("utf-8"))
            self.wfile.flush()
            last_keepalive = time.monotonic()
            while True:
                time.sleep(0.4)
                try:
                    size = os.path.getsize(p)
                except FileNotFoundError:
                    size = 0
                if size < pos:
                    # file was cleared/rotated
                    content, pos = tail_file(p)
                    init_data = json.dumps({"file": name, "content": content, "size": pos}, separators=(",", ":"))
                    self.wfile.write(f"event: init\ndata: {init_data}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    last_keepalive = time.monotonic()
                elif size > pos:
                    with open(p, "rb") as f:
                        f.seek(pos)
                        chunk = f.read(min(65536, size - pos))
                    pos += len(chunk)
                    text = chunk.decode("utf-8", errors="replace")
                    ev = json.dumps({"file": name, "chunk": text, "size": pos}, separators=(",", ":"))
                    self.wfile.write(f"event: append\ndata: {ev}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    last_keepalive = time.monotonic()
                elif time.monotonic() - last_keepalive >= 15.0:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    last_keepalive = time.monotonic()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_HEAD(self):
        self.do_GET()

    def _send_video_file(self, fpath, ctype):
        size = os.path.getsize(fpath)
        download = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("download") or [""])[0] in ("1", "true", "yes")
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes=") and not download:
            try:
                s, _, e = rng[6:].partition("-")
                if s:
                    start = int(s)
                    end = int(e) if e else size - 1
                else:
                    start = max(0, size - int(e))
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                status = 206
            except ValueError:
                start, end, status = 0, size - 1, 200
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(fpath)}"')
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        with open(fpath, "rb") as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = f.read(min(1024 * 256, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        # SSE endpoints
        if path == "/api/events":
            return self._handle_sse_events()

        if path == "/api/logs/stream":
            name = (qs.get("file") or ["router"])[0]
            return self._handle_sse_logs(name)

        # API endpoints
        if path in ("/v1/models", "/models"):
            return self._send_json(200, self._models_payload())

        if path == "/health":
            snap = MANAGER.snapshot()
            return self._send_json(200, {"status": "ok", "loaded_model": snap["loaded_model"], "loading_model": snap["loading_model"]})

        if path == "/props":
            return self._send_json(200, {"role": "router", "webui": True, "loaded_model": MANAGER.snapshot()["loaded_model"],
                                         "build_info": "b13574-npu-router", "version": VERSION})

        if path == "/api/status":
            return self._send_json(200, status_payload())

        if path == "/api/telemetry":
            return self._send_json(200, telemetry_bundle())

        if path == "/api/generated":
            items = []
            try:
                os.makedirs(GENERATED_DIR, exist_ok=True)
                for fn in os.listdir(GENERATED_DIR):
                    fp = os.path.join(GENERATED_DIR, fn)
                    if os.path.isfile(fp) and fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                        st = os.stat(fp)
                        items.append({
                            "filename": fn,
                            "url": f"/api/generated/{urllib.parse.quote(fn)}",
                            "download_url": f"/api/generated/{urllib.parse.quote(fn)}?download=1",
                            "size": st.st_size,
                            "created_at": int(st.st_mtime),
                        })
                items.sort(key=lambda x: x["created_at"], reverse=True)
            except Exception:
                pass
            return self._send_json(200, {"images": items})

        if path.startswith("/api/generated/"):
            fname = os.path.basename(urllib.parse.unquote(path[len("/api/generated/"):]))
            fpath = os.path.join(GENERATED_DIR, fname)
            if not fname or not os.path.isfile(fpath):
                return self._send_json(404, {"error": "Generated image not found"})
            try:
                with open(fpath, "rb") as f:
                    data = f.read()
                ctype = "image/png" if fname.lower().endswith(".png") else "image/jpeg"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                if (qs.get("download") or [""])[0] in ("1", "true", "yes"):
                    self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        if path == "/api/video/models":
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            return self._send_json(*NX_VIDEO.list_video_models(selected_id=get_selected_media_model()))

        if path == "/api/jobs" or path.startswith("/api/jobs/"):
            if not NX_JOBS:
                return self._send_json(503, {"error": "jobs unavailable"})
            if path == "/api/jobs":
                cid = (qs.get("chat_id") or [None])[0]
                jobs = [NX_JOBS.public(j, IMAGE_GEN_ACTIVE) for j in NX_JOBS.list_jobs(cid)]
                return self._send_json(200, {"jobs": jobs, "image_gen_active": IMAGE_GEN_ACTIVE})
            jid = path[len("/api/jobs/"):].strip("/")
            j = NX_JOBS.get(jid)
            if not j:
                return self._send_json(404, {"error": "Job not found"})
            return self._send_json(200, NX_JOBS.public(j, IMAGE_GEN_ACTIVE))

        if path == "/api/video/jobs":
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            return self._send_json(*NX_VIDEO.list_jobs())

        if path.startswith("/api/video/jobs/"):
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            jid = os.path.basename(path[len("/api/video/jobs/"):])
            return self._send_json(*NX_VIDEO.get_job(jid))

        if path == "/api/video/files":
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            return self._send_json(*NX_VIDEO.list_videos())

        if path.startswith("/api/video/files/"):
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            fpath, ctype = NX_VIDEO.get_video_path(path[len("/api/video/files/"):])
            if not fpath:
                return self._send_json(404, {"error": "Video not found"})
            return self._send_video_file(fpath, ctype)

        if path == "/api/files":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            sc, payload = NX_EXT.list_files()
            return self._send_json(sc, payload)

        if path.startswith("/api/files/"):
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            fname = path[len("/api/files/"):]
            fpath, safe_name, mime = NX_EXT.get_file_path(fname)
            if not fpath:
                return self._send_json(404, {"error": "File not found"})
            try:
                with open(fpath, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                disp = "attachment" if (qs.get("download") or [""])[0] in ("1", "true", "yes") else "inline"
                self.send_header("Content-Disposition", f'{disp}; filename="{safe_name}"')
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        if path == "/api/chats":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            sc, payload = NX_EXT.list_chats()
            return self._send_json(sc, payload)

        if path.startswith("/api/chats/"):
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            cid = path[len("/api/chats/"):].strip("/")
            sc, payload = NX_EXT.get_chat(cid)
            return self._send_json(sc, payload)

        if path == "/api/agent/status":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            sc, payload = NX_EXT.dsh_status()
            return self._send_json(sc, payload)

        if path == "/api/models":
            return self._send_json(200, {"models": models_detail(), "loaded_model": MANAGER.snapshot()["loaded_model"]})

        if path in ("/api/models/settings", "/api/models/config"):
            raw_mid = urllib.parse.unquote((qs.get("model") or [""])[0]).strip()
            mid = resolve_model(raw_mid) or resolve_model(raw_mid.replace(" ", "+"))
            if is_media_id(raw_mid):
                return self._send_json(*media_settings_response(raw_mid))
            if not mid:
                # Check if it is an image model or an unconfigured GGUF
                img_match = next((m for m in scan_image_models() if m["id"] == raw_mid), None)
                if img_match:
                    defaults, _ = parse_presets()
                    return self._send_json(200, {
                        "model": raw_mid,
                        "settings": {k: None for k in EDITABLE_KEYS},
                        "overrides": {},
                        "defaults": {k: defaults.get(k) for k in EDITABLE_KEYS},
                        "sources": {k: "builtin" for k in EDITABLE_KEYS},
                        "devices": DEVICE_CHOICES,
                    })
                if raw_mid:
                    mid = raw_mid
                else:
                    return self._send_json(404, {"error": "Model not found"})
            defaults, sections = parse_presets()
            own = sections.get(mid, {})
            cfg = dict(defaults)
            cfg.update(own)
            sources = {}
            for k in EDITABLE_KEYS:
                sources[k] = "model" if k in own else ("global" if k in defaults else "builtin")
            return self._send_json(200, {
                "model": mid,
                "settings": {k: cfg.get(k) for k in EDITABLE_KEYS},
                "overrides": own,
                "defaults": {k: defaults.get(k) for k in EDITABLE_KEYS},
                "sources": sources,
                "devices": DEVICE_CHOICES,
            })

        if path == "/api/logs":
            name = (qs.get("file") or ["router"])[0]
            p = log_path_for(name)
            if not p:
                return self._send_json(400, {"error": "file must be 'router' or 'worker'"})
            content, size = tail_file(p)
            return self._send_json(200, {"file": name, "path": p, "size": size, "content": content})

        if path == "/api/settings":
            return self._send_json(200, public_settings())

        if path in ("/api/storage", "/api/downloads/location"):
            return self._send_json(200, storage_info())

        if path == "/api/hf/search":
            q = (qs.get("q") or [""])[0]
            sort = (qs.get("sort") or ["downloads"])[0]
            limit = (qs.get("limit") or ["24"])[0]
            cursor = (qs.get("cursor") or [""])[0]
            try:
                return self._send_json(200, hf_search(q, sort=sort, limit=limit, cursor=cursor))
            except ValueError as e:
                return self._send_json(400, {"error": str(e)})
            except Exception as e:
                return self._send_json(502, {"error": f"Hugging Face search failed: {e}"})

        if path == "/api/hf/model":
            repo = (qs.get("repo") or [""])[0]
            try:
                return self._send_json(200, hf_model_detail(repo))
            except ValueError as e:
                return self._send_json(400, {"error": str(e)})
            except urllib.error.HTTPError as e:
                return self._send_json(e.code, {"error": f"Hugging Face returned HTTP {e.code}: {e.reason}"})
            except Exception as e:
                return self._send_json(502, {"error": f"Failed to load model details: {e}"})

        if path == "/api/hf/downloads":
            return self._send_json(200, downloads_with_external_parts({"downloads": DOWNLOADS.list()}))

        if path == "/api/downloads/config":
            if NX_DLC is None:
                return self._send_json(503, {"error": "download controls unavailable"})
            return self._send_json(200, NX_DLC.get_config())

        if path == "/api/downloads":
            if NX_DL is None:
                return self._send_json(200, downloads_with_external_parts({"downloads": DOWNLOADS.list(), "npu_downloader_running": None, "counts": {}}))
            try:
                return self._send_json(200, downloads_with_external_parts(NX_DL.all_downloads(DOWNLOADS.list())))
            except Exception as e:
                return self._send_json(500, downloads_with_external_parts({"error": str(e), "downloads": DOWNLOADS.list()}))

        if path in ("/metrics", "/slots"):
            return self._proxy_get(self.path)

        # Static Next.js UI routes & assets
        if path in ROUTE_HTML_MAP:
            served = self._serve_static(ROUTE_HTML_MAP[path], immutable=False)
            if served:
                return
            return self._send(503, "<h1>NX AI UI not installed in " + UI_DIR + "</h1>", "text/html; charset=utf-8")

        if path == "/favicon.ico":
            served = self._serve_static("favicon.ico", immutable=False)
            if served:
                return
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
                '<rect width="64" height="64" rx="16" fill="#0a0a0a"/>'
                '<path d="M18 44V20l14 16V20m4 24l10-24" stroke="#ffffff" stroke-width="4.5" '
                'stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>'
            )
            return self._send(200, svg, "image/svg+xml")

        # Serve Next.js static assets (_next/static/*, fonts, images, .txt RSC payloads, etc.)
        immutable = path.startswith("/_next/static/")
        if self._serve_static(path, immutable=immutable):
            return

        self._send_json(404, {"error": f"Not found: {path}"})

    def _proxy_get(self, path):
        if not MANAGER.snapshot()["loaded_model"]:
            return self._send_json(503, {"error": "No model loaded"})
        try:
            conn = http.client.HTTPConnection(BACKEND_HOST, BACKEND_PORT, timeout=10)
            conn.request("GET", path)
            resp = conn.getresponse()
            data = resp.read()
            conn.close()
            return self._send(resp.status, data, resp.getheader("Content-Type") or "application/json")
        except Exception as e:
            return self._send_json(502, {"error": str(e)})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        self._raw_body = b""
        try:
            req = self._read_json()
        except Exception:
            if path.startswith("/api/") or path.startswith("/models/"):
                return self._send_json(400, {"error": "Invalid JSON body"})
            req = {}
        raw_body = self._raw_body

        if path in ("/api/models/load", "/models/load"):
            mid = req.get("model")
            if not mid:
                return self._send_json(400, {"error": "Missing 'model'"})
            if isinstance(mid, str) and (mid.startswith("img:") or mid.startswith("vid:")):
                media_list = scan_image_models() if mid.startswith("img:") else (NX_VIDEO.scan_video_models(selected_id=get_selected_media_model()) if NX_VIDEO else [])
                target = next((m for m in media_list if m["id"] == mid), None)
                if not target:
                    return self._send_json(404, {"error": f"Unknown media model: {mid}"})
                if not target.get("ready"):
                    return self._send_json(409, {"error": f"{target['name']} is not fully downloaded"})
                # Free NX-AI RAM (resident LLM). A running image/video generation is waited for, never stopped.
                if not wait_for_active_media_generation("selecting " + mid):
                    return self._send_json(409, {"error": "An image/video generation is still running. Wait for it to finish before selecting another model."})
                mem = free_memory_before_load("selecting " + mid)
                set_selected_media_model(mid)
                with MANAGER.lock:
                    MANAGER.active_model = mid
                notify_events()
                return self._send_json(200, {
                    "success": True,
                    "model": mid,
                    "status": target.get("status", "unloaded"),
                    "selected": True,
                    "resident": False,
                    "memory": mem,
                    "message": f"Selected {target['name']} for next generation (sd-cli loads on demand and auto-unloads when done)",
                })
            try:
                set_selected_media_model(None)
                if req.get("wait"):
                    loaded = MANAGER.ensure_loaded(mid)
                    return self._send_json(200, {"success": True, "model": loaded, "status": "loaded"})
                st = MANAGER.start_load_async(mid)
                return self._send_json(200, {"success": True, "model": resolve_model(mid), "status": st})
            except FileNotFoundError as e:
                return self._send_json(404, {"error": str(e)})
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        if path in ("/api/unload", "/api/models/unload", "/models/unload"):
            mid = req.get("model") if isinstance(req, dict) else None
            if isinstance(mid, str) and mid.startswith("img:"):
                # Unloading must not stop an active generation; it finishes and frees RAM itself.
                stopped = False
                if get_selected_media_model() == mid:
                    set_selected_media_model(None)
                notify_events()
                return self._send_json(200, {
                    "success": True,
                    "model": mid,
                    "stopped": stopped,
                    "message": f"Stopped {mid} generation and freed RAM" if stopped else f"Cleared selection for {mid} (not running in RAM)",
                })
            if isinstance(mid, str) and mid.startswith("vid:"):
                # Unloading must not stop an active video generation.
                stopped_cnt = 0
                if get_selected_media_model() == mid:
                    set_selected_media_model(None)
                notify_events()
                return self._send_json(200, {
                    "success": True,
                    "model": mid,
                    "stopped": stopped_cnt > 0,
                    "message": f"Stopped {mid} generation and freed RAM" if stopped_cnt else f"Cleared selection for {mid} (not running in RAM)",
                })
            MANAGER.unload()
            if not mid:
                set_selected_media_model(None)
            notify_events()
            return self._send_json(200, {"success": True, "message": "Model unloaded — RAM freed"})

        if path == "/api/active":
            mid = resolve_model(req.get("model") or "")
            if not mid:
                return self._send_json(404, {"error": "Model not found"})
            with MANAGER.lock:
                MANAGER.active_model = mid
            notify_events()
            return self._send_json(200, {"success": True, "active_model": mid})

        if path == "/api/models/rescan":
            global KNOWN_MODELS
            models = scan_models()
            with KNOWN_LOCK:
                added = sorted(set(models) - KNOWN_MODELS)
                removed = sorted(KNOWN_MODELS - set(models))
                KNOWN_MODELS = set(models)
            notify_events()
            return self._send_json(200, {
                "success": True, "count": len(models), "added": added, "removed": removed,
                "models": sorted(models),
            })

        if path in ("/api/models/settings", "/api/models/config"):
            if is_media_id(str(req.get("model") or "").strip()):
                return self._send_json(*save_media_settings_request(req))
            mid = resolve_model(req.get("model") or "")
            if not mid:
                return self._send_json(404, {"error": "Model not found"})
            try:
                if req.get("reset"):
                    update_preset(mid, {}, deletes=EDITABLE_KEYS)
                else:
                    settings = req.get("settings") or {}
                    updates = {}
                    for k, v in settings.items():
                        if k not in EDITABLE_KEYS:
                            return self._send_json(400, {"error": f"Setting not editable: {k}"})
                        if v is None or str(v).strip() == "":
                            continue
                        updates[k] = validate_setting(k, v)
                    if not updates:
                        return self._send_json(400, {"error": "No settings to save"})
                    update_preset(mid, updates)
            except ValueError as e:
                return self._send_json(400, {"error": str(e)})
            except Exception as e:
                return self._send_json(500, {"error": f"Could not write models.ini: {e}"})
            cfg, own = effective_config(mid)
            log(f"Saved settings for {mid}: {own}")
            notify_events()
            return self._send_json(200, {
                "success": True, "model": mid,
                "settings": {k: cfg.get(k) for k in EDITABLE_KEYS},
                "overrides": own,
                "reload_required": MANAGER.snapshot()["loaded_model"] == mid,
            })

        if path == "/api/logs/clear":
            p = log_path_for(req.get("file", "router"))
            if not p:
                return self._send_json(400, {"error": "file must be 'router' or 'worker'"})
            try:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(f"=== log cleared {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
            except Exception as e:
                return self._send_json(500, {"error": str(e)})
            return self._send_json(200, {"success": True})

        if path == "/api/stats/clear":
            clear_session_stats()
            return self._send_json(200, {"success": True})

        if path == "/api/hf/download":
            try:
                if NX_DLC is not None:
                    job = DOWNLOADS.start(repo_id=req.get("repo_id"), filename=req.get("filename"), url=req.get("url"),
                                          speed_limit=req.get("speed_limit_bps", req.get("speed_limit")))
                else:
                    job = DOWNLOADS.start(repo_id=req.get("repo_id"), filename=req.get("filename"), url=req.get("url"))
                return self._send_json(200, {"success": True, "download": job})
            except ValueError as e:
                return self._send_json(400, {"error": str(e)})
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        if path in ("/api/downloads/config", "/api/downloads/pause", "/api/downloads/resume",
                    "/api/downloads/retry", "/api/downloads/limit"):
            if NX_DLC is None:
                return self._send_json(503, {"error": "download controls unavailable"})
            try:
                if path == "/api/downloads/config":
                    return self._send_json(200, NX_DLC.set_config(req))
                key = req.get("id") or req.get("download_id") or req.get("filename") or ""
                if not key:
                    return self._send_json(400, {"error": "Missing 'id'"})
                if path == "/api/downloads/pause":
                    job = NX_DLC.pause(key)
                elif path == "/api/downloads/resume":
                    job = NX_DLC.resume(key)
                elif path == "/api/downloads/retry":
                    job = NX_DLC.retry(key)
                else:
                    if "speed_limit_bps" in req:
                        val = req.get("speed_limit_bps")
                    elif "speed_limit" in req:
                        val = req.get("speed_limit")
                    else:
                        return self._send_json(400, {"error": "Missing 'speed_limit_bps'"})
                    job = NX_DLC.set_limit(key, val)
                notify_events()
                return self._send_json(200, {"success": True, "download": job})
            except NX_DLC.ControlError as e:
                return self._send_json(e.code, {"error": e.msg})
            except ValueError as e:
                return self._send_json(400, {"error": str(e)})
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        if path == "/api/hf/download/cancel":
            jid = req.get("id") or ""
            ok = DOWNLOADS.cancel(jid)
            return self._send_json(200 if ok else 404, {"success": ok})

        if path == "/api/models/delete":
            mid = resolve_model(req.get("model") or "")
            if not mid:
                return self._send_json(404, {"error": "Model not found"})
            models = scan_models()
            info = models.get(mid)
            if not info:
                return self._send_json(404, {"error": "Model not found"})
            target = os.path.realpath(info["path"])
            if not any(target.startswith(os.path.realpath(b) + os.sep) for b in model_scan_dirs()):
                return self._send_json(403, {"error": "Refusing to delete outside models directory"})
            snap = MANAGER.snapshot()
            if snap["loaded_model"] == mid or snap["loading_model"] == mid:
                MANAGER.unload()
            try:
                os.remove(target)
                log(f"Deleted model: {info['filename']}")
                refresh_known_models()
                notify_events()
                return self._send_json(200, {"success": True, "deleted": mid})
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        if path in ("/api/storage", "/api/downloads/location"):
            try:
                return self._send_json(200, dict(update_storage(req), success=True))
            except StorageConfigError as e:
                return self._send_json(400, {"error": str(e), "storage": storage_info()})
            except Exception as e:
                return self._send_json(500, {"error": f"Could not save download location: {e}"})

        if path == "/api/settings":
            if "models_dir" in req or "reset_models_dir" in req or "storage" in req:
                sreq = dict(req.get("storage") or {}) if isinstance(req.get("storage"), dict) else {}
                if "models_dir" in req:
                    sreq["models_dir"] = req.get("models_dir")
                if req.get("reset_models_dir") in (True, "true", 1):
                    sreq["reset"] = True
                try:
                    update_storage(sreq)
                except StorageConfigError as e:
                    return self._send_json(400, {"error": str(e), "storage": storage_info()})
                except Exception as e:
                    return self._send_json(500, {"error": f"Could not save download location: {e}"})
            changed = False
            if "idle_minutes" in req:
                try:
                    v = float(req["idle_minutes"])
                    if v < 0 or v > 10080:
                        raise ValueError
                except Exception:
                    return self._send_json(400, {"error": "idle_minutes must be a number between 0 and 10080"})
                SETTINGS["idle_minutes"] = int(v) if v == int(v) else v
                changed = True
            if "hf_token" in req:
                SETTINGS["hf_token"] = str(req["hf_token"] or "").strip()
                changed = True
            if changed:
                try:
                    save_settings(SETTINGS)
                except Exception as e:
                    return self._send_json(500, {"error": f"Could not save settings: {e}"})
                notify_events()
            return self._send_json(200, dict(public_settings(), success=True))

        if path == "/api/errors/clear":
            with MANAGER.lock:
                MANAGER.last_error = None
                MANAGER.last_error_model = None
            notify_events()
            return self._send_json(200, {"success": True})

        if path == "/api/video/generate":
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            _vreq_id = req.pop("nx_request_id", None) if isinstance(req, dict) else None
            _vrec = None
            if NX_CANCEL:
                _vrec = NX_CANCEL.register("video", request_id=_vreq_id, ui=True, model=req.get("model") if isinstance(req, dict) else None,
                                           chat_id=req.get("chat_id") if isinstance(req, dict) else None,
                                           assistant_id=req.get("assistant_id") if isinstance(req, dict) else None)
            try:
                _vsc, _vpayload = NX_VIDEO.start_video_generation(req)
                if _vrec is not None and isinstance(_vpayload, dict) and _vpayload.get("job_id"):
                    NX_VIDEO_REQ_JOBS[str(_vreq_id or "")] = _vpayload.get("job_id")
                    NX_CANCEL.bind_job(_vrec, _vpayload.get("job_id"))
                    NX_VIDEO_REC_JOBS[_vpayload.get("job_id")] = _vrec
                    if NX_CANCEL.is_cancelled(_vrec):
                        NX_VIDEO.cancel_job(_vpayload.get("job_id"))
                return self._send_json(_vsc, _vpayload)
            finally:
                if NX_CANCEL and not (_vrec is not None and _vrec.get("job_id")):
                    NX_CANCEL.unregister(_vrec)

        if path.startswith("/api/video/jobs/") and path.endswith("/cancel"):
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            jid = path[len("/api/video/jobs/"):-len("/cancel")].strip("/")
            return self._send_json(*NX_VIDEO.cancel_job(jid))

        if path == "/api/video/files/delete":
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            return self._send_json(*NX_VIDEO.delete_video(str(req.get("filename") or "")))

        if path == "/api/video/files/rename":
            if not NX_VIDEO:
                return self._send_json(503, {"error": "nx_video unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            return self._send_json(*NX_VIDEO.rename_video(str(req.get("filename") or ""), str(req.get("new_name") or "")))

        if path == "/api/images/generate":
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            _iui = (self.headers.get("X-NX-UI") or "").strip() == "1"
            _ireq_id = None
            if isinstance(req, dict):
                _ireq_id = req.pop("nx_request_id", None) or self.headers.get("X-NX-Request-Id")
                if _ireq_id or req.get("chat_id") or req.get("assistant_id"):
                    _iui = True
            if NX_JOBS and isinstance(req, dict) and req.get("async"):
                jid = NX_JOBS.create("image", req.get("chat_id"), req.get("assistant_id"), req.get("model"), req.get("prompt"))
                _irec = None
                if NX_CANCEL:
                    _irec = NX_CANCEL.register("image", request_id=_ireq_id, ui=True, chat_id=req.get("chat_id"),
                                               assistant_id=req.get("assistant_id"), job_id=jid, model=req.get("model"))
                    NX_CANCEL.set_state(_irec, "queued")
                    NX_CANCEL.bind_job(_irec, jid)
                if req.get("chat_id"):
                    NX_JOBS.update_chat_message(req.get("chat_id"), req.get("assistant_id"),
                                                {"imageJob": {"id": jid, "status": "queued"}}, prompt=req.get("prompt"))

                def _bg(jid=jid, req=req, _irec=_irec):
                    if NX_CANCEL:
                        NX_CANCEL.set_current(_irec)
                    try:
                        if _irec is not None and NX_CANCEL.is_cancelled(_irec):
                            sc, payload = 499, {"error": "Image generation cancelled"}
                        else:
                            NX_JOBS.update(jid, status="running", started_at=time.time())
                            try:
                                sc, payload = run_image_generation(req)
                            except Exception as e:
                                sc, payload = 500, {"error": f"Image generation error: {e}"}
                        if _irec is not None and NX_CANCEL.is_cancelled(_irec):
                            sc = 499
                            payload = {"error": "Image generation cancelled"}
                        job = NX_JOBS.get(jid)
                        if sc == 200 and payload.get("ok"):
                            NX_JOBS.update(jid, status="done", finished_at=time.time(), result=payload)
                            NX_JOBS.attach_image_result(job, payload)
                        else:
                            msg = payload.get("error") or f"Image generation failed ({sc})"
                            st = "cancelled" if sc == 499 else "failed"
                            NX_JOBS.update(jid, status=st, finished_at=time.time(), error=msg)
                            if st == "cancelled":
                                NX_JOBS.update_chat_message(job.get("chat_id") if job else None, job.get("assistant_id") if job else None,
                                                            {"imageJob": None}, prompt=job.get("prompt") if job else None)
                            else:
                                NX_JOBS.attach_image_error(job, msg)
                    finally:
                        if NX_CANCEL:
                            NX_CANCEL.unregister(_irec)
                            NX_CANCEL.set_current(None)
                threading.Thread(target=_bg, daemon=True).start()
                return self._send_json(202, {"ok": True, "job_id": jid, "status": "queued"})
            _srec = None
            if NX_CANCEL:
                _srec = NX_CANCEL.register("image", request_id=_ireq_id, ui=_iui, model=req.get("model") if isinstance(req, dict) else None,
                                           chat_id=req.get("chat_id") if isinstance(req, dict) else None,
                                           assistant_id=req.get("assistant_id") if isinstance(req, dict) else None,
                                           client_sock=self.connection, watch_disconnect=not _iui)
                NX_CANCEL.set_current(_srec)
            try:
                sc, payload = run_image_generation(req)
                if _srec is not None and NX_CANCEL.is_cancelled(_srec):
                    sc, payload = 499, {"error": "Image generation cancelled"}
                    self.close_connection = True
            finally:
                if NX_CANCEL:
                    NX_CANCEL.unregister(_srec)
                    NX_CANCEL.set_current(None)
            if NX_JOBS and isinstance(req, dict) and req.get("chat_id") and sc == 200 and isinstance(payload, dict) and payload.get("ok"):
                NX_JOBS.attach_image_result({"chat_id": req.get("chat_id"), "assistant_id": req.get("assistant_id"),
                                             "model": req.get("model"), "prompt": req.get("prompt")}, payload)
            return self._send_json(sc, payload)

        if path == "/api/generated/delete":
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            fn = os.path.basename(str(req.get("filename") or ""))
            fp = os.path.join(GENERATED_DIR, fn)
            if not fn or not os.path.isfile(fp):
                return self._send_json(404, {"error": "Image not found"})
            try:
                os.remove(fp)
                return self._send_json(200, {"ok": True, "filename": fn})
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        if path == "/api/files/generate":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            sc, payload = NX_EXT.generate_file(req)
            return self._send_json(sc, payload)

        if path == "/api/files/delete":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            sc, payload = NX_EXT.delete_file(str(req.get("filename") or ""))
            return self._send_json(sc, payload)

        if path == "/api/web/search":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            sc, payload = NX_EXT.web_search(req.get("query", ""), req.get("max_results", 6))
            return self._send_json(sc, payload)

        if path == "/api/web/fetch":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            sc, payload = NX_EXT.web_fetch(req.get("url", ""), req.get("max_chars", 12000))
            return self._send_json(sc, payload)

        if path == "/api/chats/delete":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            sc, payload = NX_EXT.delete_chat(str(req.get("id") or ""))
            return self._send_json(sc, payload)

        if path == "/api/chats" or path.startswith("/api/chats/"):
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            cid = path[len("/api/chats/"):].strip("/") if path.startswith("/api/chats/") else str(req.get("id") or "")
            sc, payload = NX_EXT.save_chat(cid, req)
            return self._send_json(sc, payload)

        if path == "/api/agent/run":
            if not NX_EXT:
                return self._send_json(503, {"error": "nx_extensions unavailable"})
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})
            task = str(req.get("task") or "").strip()
            model = req.get("model")
            session_id = req.get("session_id")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            def _write_sse(obj):
                try:
                    chunk = ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")
                    self.wfile.write(chunk)
                    self.wfile.flush()
                except Exception:
                    pass
            _arec = None
            if NX_CANCEL:
                _arec = NX_CANCEL.register("agent", request_id=(req.get("nx_request_id") if isinstance(req, dict) else None),
                                           ui=True, client_sock=self.connection)
            try:
                NX_EXT.run_dsh_stream(task, _write_sse, model=model, session_id=session_id,
                                      on_proc=(lambda p, r=_arec: NX_CANCEL.bind_proc(r, p)) if _arec is not None else None,
                                      cancel_check=(lambda r=_arec: NX_CANCEL.is_cancelled(r)) if _arec is not None else None)
            except TypeError:
                NX_EXT.run_dsh_stream(task, _write_sse, model=model, session_id=session_id)
            finally:
                if NX_CANCEL:
                    NX_CANCEL.unregister(_arec)
            return

        if path in ("/api/cancel", "/api/jobs/cancel") or (path.startswith("/api/jobs/") and path.endswith("/cancel")):
            req = req if isinstance(req, dict) else {}
            request_id = req.get("request_id") or req.get("nx_request_id")
            job_id = req.get("job_id")
            assistant_id = req.get("assistant_id") or req.get("nx_assistant_id")
            chat_id = req.get("chat_id") or req.get("nx_chat_id")
            if path.startswith("/api/jobs/") and path.endswith("/cancel"):
                job_id = path[len("/api/jobs/"):-len("/cancel")].strip("/") or job_id
            if not (request_id or job_id or assistant_id or chat_id):
                return self._send_json(400, {"error": "request_id, job_id or assistant_id required"})
            cancelled = []
            if NX_CANCEL:
                recs = NX_CANCEL.cancel(request_id=request_id, job_id=job_id, assistant_id=assistant_id, chat_id=chat_id)
                cancelled = [{"kind": r.get("kind"), "job_id": r.get("job_id"), "request_id": r.get("request_id")} for r in recs]
                for r in recs:
                    if r.get("kind") == "video" and r.get("job_id") and NX_VIDEO:
                        try:
                            NX_VIDEO.cancel_job(r.get("job_id"))
                        except Exception:
                            pass
                    if r.get("kind") == "image" and r.get("job_id") and NX_JOBS and not job_id:
                        ij = NX_JOBS.get(r.get("job_id"))
                        if ij and ij.get("status") in ("queued", "running"):
                            NX_JOBS.update(r.get("job_id"), status="cancelled", finished_at=time.time(), error="Image generation cancelled")
            if NX_VIDEO and request_id and str(request_id).startswith("vid_") and not job_id:
                job_id = str(request_id)
                # video started with this request id
                if request_id and str(request_id) in NX_VIDEO_REQ_JOBS and NX_VIDEO:
                    vjid = NX_VIDEO_REQ_JOBS.get(str(request_id))
                    if vjid and not job_id:
                        job_id = vjid
            # image job record
            if NX_JOBS and job_id:
                j = NX_JOBS.get(job_id)
                if j and j.get("kind") == "image" and j.get("status") in ("queued", "running"):
                    NX_JOBS.update(job_id, status="cancelled", finished_at=time.time(), error="Image generation cancelled")
            if NX_JOBS and assistant_id and not job_id:
                for j in NX_JOBS.list_jobs():
                    if j.get("assistant_id") == assistant_id and j.get("status") in ("queued", "running"):
                        if j.get("kind") == "image":
                            NX_JOBS.update(j["id"], status="cancelled", finished_at=time.time(), error="Image generation cancelled")
                        elif j.get("kind") == "text":
                            NX_JOBS.update(j["id"], status="cancelled", finished_at=time.time(), error="Cancelled by user")
            # video job
            if NX_VIDEO:
                vtargets = []
                if job_id and str(job_id).startswith("vid_"):
                    vtargets.append(job_id)
                elif assistant_id or chat_id:
                    try:
                        _vl = NX_VIDEO.list_jobs()
                        _vl = _vl[1] if isinstance(_vl, tuple) else _vl
                        for vj in (_vl.get("jobs", []) if isinstance(_vl, dict) else []):
                            if vj.get("status") in ("queued", "running", "converting") and \
                                    ((assistant_id and vj.get("assistant_id") == assistant_id) or (chat_id and not assistant_id and vj.get("chat_id") == chat_id)):
                                vtargets.append(vj.get("id"))
                    except Exception:
                        pass
                for vjid in vtargets:
                    try:
                        NX_VIDEO.cancel_job(vjid)
                    except Exception:
                        pass
            log("Cancel request: request_id=%s job_id=%s assistant_id=%s -> %d active request(s) aborted" % (request_id, job_id, assistant_id, len(cancelled)))
            notify_events()
            return self._send_json(200, {"ok": True, "cancelled": cancelled, "request_id": request_id, "job_id": job_id})

        if path == "/api/restart":
            def restart():
                time.sleep(0.5)
                log("Restart requested from UI")
                MANAGER.unload()
                os.execv(sys.executable, [sys.executable, "-u", os.path.abspath(__file__)] + sys.argv[1:])
            threading.Thread(target=restart, daemon=True).start()
            return self._send_json(200, {"success": True, "restarting": True})

        if path in ("/v1/chat/completions", "/v1/completions", "/completion", "/tokenize", "/detokenize",
                    "/v1/embeddings", "/embedding", "/apply-template"):
            try:
                req = json.loads(raw_body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json(400, {"error": "Invalid JSON body"})

            _creq_id = None
            _cui = (self.headers.get("X-NX-UI") or "").strip() == "1"
            if isinstance(req, dict):
                _creq_id = req.get("nx_request_id") or self.headers.get("X-NX-Request-Id")
                if req.get("nx_chat_id") or req.get("nx_assistant_id") or _creq_id:
                    _cui = True
            _crec = None
            if NX_CANCEL:
                _crec = NX_CANCEL.register(
                    "text", request_id=_creq_id, ui=_cui, model=(req.get("model") if isinstance(req, dict) else None),
                    chat_id=req.get("nx_chat_id") if isinstance(req, dict) else None,
                    assistant_id=req.get("nx_assistant_id") if isinstance(req, dict) else None,
                    client_sock=self.connection, watch_disconnect=not _cui)
                NX_CANCEL.set_current(_crec)
            try:
                return self._proxy_text(path, req, raw_body, _crec)
            finally:
                if _crec is not None:
                    NX_CANCEL.unregister(_crec)
                    NX_CANCEL.set_current(None)

        self._send_json(404, {"error": f"Not found: {path}"})

    def _proxy_text(self, path, req, raw_body, _crec):
            mid = req.get("model") if isinstance(req, dict) else None
            if not mid:
                models = scan_models()
                snap = MANAGER.snapshot()
                mid = snap["loaded_model"] or snap["active_model"] or (next(iter(models)) if models else None)
            if not mid:
                return self._send_json(400, {"error": "No models available in /sdcard/Download/ai/models"})

            try:
                mid = MANAGER.ensure_loaded(mid)
            except FileNotFoundError as e:
                return self._send_json(404, {"error": {"message": str(e), "type": "invalid_request_error"}})
            except Exception as e:
                return self._send_json(500, {"error": {"message": str(e), "type": "server_error"}})

            with MANAGER.lock:
                MANAGER.active_requests += 1
                MANAGER.last_activity = time.monotonic()
            notify_events()

            t0 = time.monotonic()
            resp_status = 502
            conn = None
            parsed_timings = {"mode": "text"}
            first_token_at = None
            stream_token_chunks = 0
            fwd_body = raw_body
            nx_chat_id = None
            nx_assistant_id = None
            if NX_CANCEL and _crec is not None and NX_CANCEL.is_cancelled(_crec):
                log("Text request cancelled before generation started (%s)" % (_crec.get("reason") or "cancelled"))
                with MANAGER.lock:
                    MANAGER.active_requests = max(0, MANAGER.active_requests - 1)
                notify_events()
                if not _crec.get("ui"):
                    self.close_connection = True
                    return
                return self._send_json(499, {"error": {"message": "Request cancelled", "type": "cancelled"}})

            if isinstance(req, dict) and ("nx_chat_id" in req or "nx_assistant_id" in req or "nx_request_id" in req):
                try:
                    req_copy = dict(req)
                    nx_chat_id = req_copy.pop("nx_chat_id", None)
                    nx_assistant_id = req_copy.pop("nx_assistant_id", None)
                    req_copy.pop("nx_request_id", None)
                    if req_copy.get("stream") and "stream_options" not in req_copy:
                        req_copy["stream_options"] = {"include_usage": True}
                    fwd_body = json.dumps(req_copy).encode("utf-8")
                except Exception:
                    fwd_body = raw_body
            elif isinstance(req, dict) and req.get("stream") and "stream_options" not in req:
                try:
                    req_copy = dict(req)
                    req_copy["stream_options"] = {"include_usage": True}
                    fwd_body = json.dumps(req_copy).encode("utf-8")
                except Exception:
                    fwd_body = raw_body
            nx_text_job = None
            nx_acc = {"content": "", "reasoning": "", "last_save": 0.0}
            if NX_JOBS and nx_chat_id and path in ("/v1/chat/completions", "/v1/completions"):
                nx_text_job = NX_JOBS.create("text", nx_chat_id, nx_assistant_id, mid, None)
                NX_JOBS.update(nx_text_job, status="running", started_at=time.time())
            try:
                _cf_modes = ["passthrough"]
                _cf_base = None
                if NX_CHATFIX is not None and NX_CHATFIX.applicable(path, req):
                    try:
                        _cf_base = json.loads(fwd_body.decode("utf-8") or "{}")
                        if not isinstance(_cf_base, dict):
                            _cf_base = None
                    except Exception:
                        _cf_base = None
                    if _cf_base is not None:
                        _cf_modes = NX_CHATFIX.plan(mid)
                _cf_vision = False
                if len(_cf_modes) > 1 or _cf_modes[0] != "passthrough":
                    try:
                        _cf_cfg, _ = effective_config(mid)
                        _cf_vision = bool(find_mmproj_for(mid, _cf_cfg))
                    except Exception:
                        _cf_vision = False
                prefetched_body = None
                _cf_attempt = 0
                while True:
                    prefetched_body = None
                    _cf_mode = _cf_modes[_cf_attempt]
                    _cf_stats = None
                    send_body = fwd_body
                    if _cf_mode != "passthrough" and _cf_base is not None:
                        try:
                            _cf_req, _cf_stats = NX_CHATFIX.normalize(_cf_base, _cf_mode, vision=_cf_vision)
                            send_body = json.dumps(_cf_req, ensure_ascii=False).encode("utf-8")
                        except Exception as _cf_err:
                            log("chatfix normalize failed (%s): %s" % (_cf_mode, _cf_err))
                            send_body = fwd_body
                    conn = http.client.HTTPConnection(BACKEND_HOST, BACKEND_PORT, timeout=900)
                    if _crec is not None and not NX_CANCEL.bind_conn(_crec, conn):
                        conn.close()
                        raise _NXCancelled()
                    fwd_headers = {
                        "Content-Type": self.headers.get("Content-Type", "application/json"),
                        "Content-Length": str(len(send_body)),
                    }
                    conn.request("POST", self.path, body=send_body, headers=fwd_headers)
                    if _crec is not None:
                        # socket exists now; if a cancel landed before connect, abort immediately
                        if not NX_CANCEL.bind_conn(_crec, conn):
                            NX_CANCEL.abort_conn(conn)
                            raise _NXCancelled()
                    resp = conn.getresponse()
                    if _crec is not None:
                        # make sure the live socket is the one a cancel will shut down
                        NX_CANCEL.bind_conn(_crec, conn)
                    resp_status = resp.status
                    if _cf_base is not None and resp_status == 400:
                        _cf_err_body = resp.read()
                        prefetched_body = _cf_err_body
                        if (_cf_attempt + 1 < len(_cf_modes)
                                and NX_CHATFIX.is_template_error(resp_status, _cf_err_body)
                                and not (_crec is not None and NX_CANCEL.is_cancelled(_crec))):
                            log("chatfix model=%s mode=%s rejected by chat template (HTTP 400); retrying with %s"
                                % (mid, _cf_mode, _cf_modes[_cf_attempt + 1]))
                            try:
                                conn.close()
                            except Exception:
                                pass
                            _cf_attempt += 1
                            continue
                    if _cf_base is not None:
                        if resp_status < 400:
                            NX_CHATFIX.set_mode(mid, _cf_mode)
                        if _cf_mode != "passthrough":
                            log(NX_CHATFIX.summary(mid, _cf_mode, _cf_stats, _cf_attempt + 1, resp_status))
                    break

                is_stream = "text/event-stream" in (resp.getheader("Content-Type") or "")
                client_gone = False
                try:
                    self.send_response(resp.status)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    client_gone = True
                # Drop hop-by-hop headers and anything this server sends itself, so clients never
                # see duplicate Server / Date / Access-Control-Allow-Origin headers (browsers
                # reject CORS responses that carry more than one ACAO value).
                for hk, hv in resp.getheaders():
                    lk = hk.lower()
                    if lk in ("transfer-encoding", "connection", "keep-alive", "content-length",
                              "server", "date", "proxy-connection", "upgrade", "te", "trailer"):
                        continue
                    if lk.startswith("access-control-"):
                        continue
                    self.send_header(hk, hv)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

                if is_stream:
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    if not client_gone:
                        try:
                            self.end_headers()
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            client_gone = True
                    sse_buf = ""
                    while True:
                        if _crec is not None and NX_CANCEL.is_cancelled(_crec):
                            break
                        try:
                            chunk = resp.read1(4096) if hasattr(resp, "read1") else resp.read(4096)
                        except Exception:
                            if _crec is not None and NX_CANCEL.is_cancelled(_crec):
                                break
                            raise
                        if not chunk:
                            break
                        if not client_gone:
                            try:
                                self.wfile.write(chunk)
                                self.wfile.flush()
                            except (BrokenPipeError, ConnectionResetError, OSError):
                                # Browser closed: keep reading the backend so generation finishes
                                # and the result is saved into the chat on the server.
                                client_gone = True
                        try:
                            sse_buf += chunk.decode("utf-8", errors="ignore")
                            while "\n" in sse_buf:
                                line, sse_buf = sse_buf.split("\n", 1)
                                line = line.strip()
                                if not line.startswith("data:"):
                                    continue
                                payload_s = line[5:].strip()
                                if not payload_s or payload_s == "[DONE]":
                                    continue
                                obj = json.loads(payload_s)
                                choices = obj.get("choices") or []
                                if choices:
                                    delta = choices[0].get("delta") or {}
                                    if nx_text_job:
                                        if delta.get("content"):
                                            nx_acc["content"] += delta.get("content") or ""
                                        if delta.get("reasoning_content"):
                                            nx_acc["reasoning"] += delta.get("reasoning_content") or ""
                                        msg_full = choices[0].get("message") or {}
                                        if msg_full.get("content") and not delta.get("content"):
                                            nx_acc["content"] = msg_full.get("content")
                                        now_m = time.monotonic()
                                        if now_m - nx_acc["last_save"] > 1.0:
                                            nx_acc["last_save"] = now_m
                                            NX_JOBS.update(nx_text_job, content=nx_acc["content"], reasoning=nx_acc["reasoning"])
                                            NX_JOBS.update_chat_message(nx_chat_id, nx_assistant_id, {
                                                "content": nx_acc["content"],
                                                "reasoning": nx_acc["reasoning"] or None,
                                                "textJob": {"id": nx_text_job, "status": "running"},
                                            })
                                    if delta.get("content") or delta.get("reasoning_content"):
                                        if first_token_at is None:
                                            first_token_at = time.monotonic()
                                        stream_token_chunks += 1
                                if isinstance(obj.get("timings"), dict):
                                    tm = obj["timings"]
                                    if tm.get("prompt_per_second") is not None:
                                        parsed_timings["prompt_tps"] = float(tm["prompt_per_second"])
                                    if tm.get("predicted_per_second") is not None:
                                        parsed_timings["gen_tps"] = float(tm["predicted_per_second"])
                                    if tm.get("prompt_n") is not None:
                                        parsed_timings["prompt_tokens"] = int(tm["prompt_n"])
                                    if tm.get("predicted_n") is not None:
                                        parsed_timings["gen_tokens"] = int(tm["predicted_n"])
                                if isinstance(obj.get("usage"), dict):
                                    us = obj["usage"]
                                    if us.get("prompt_tokens") is not None:
                                        parsed_timings["prompt_tokens"] = int(us["prompt_tokens"])
                                    if us.get("completion_tokens") is not None:
                                        parsed_timings["gen_tokens"] = int(us["completion_tokens"])
                        except Exception:
                            pass
                    self.close_connection = True
                else:
                    data = prefetched_body if prefetched_body is not None else resp.read()
                    if nx_text_job:
                        try:
                            obj_full = json.loads(data.decode("utf-8", errors="ignore"))
                            ch0 = (obj_full.get("choices") or [{}])[0]
                            msg0 = ch0.get("message") or {}
                            nx_acc["content"] = msg0.get("content") or ch0.get("text") or ""
                            nx_acc["reasoning"] = msg0.get("reasoning_content") or ""
                        except Exception:
                            pass
                    if not client_gone:
                        try:
                            self.send_header("Content-Length", str(len(data)))
                            self.end_headers()
                            self.wfile.write(data)
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            client_gone = True
                    try:
                        obj = json.loads(data.decode("utf-8", errors="ignore"))
                        if isinstance(obj.get("timings"), dict):
                            tm = obj["timings"]
                            if tm.get("prompt_per_second") is not None:
                                parsed_timings["prompt_tps"] = float(tm["prompt_per_second"])
                            if tm.get("predicted_per_second") is not None:
                                parsed_timings["gen_tps"] = float(tm["predicted_per_second"])
                            if tm.get("prompt_n") is not None:
                                parsed_timings["prompt_tokens"] = int(tm["prompt_n"])
                            if tm.get("predicted_n") is not None:
                                parsed_timings["gen_tokens"] = int(tm["predicted_n"])
                            if tm.get("prompt_ms") is not None:
                                parsed_timings["ttft_ms"] = float(tm["prompt_ms"])
                        if isinstance(obj.get("usage"), dict):
                            us = obj["usage"]
                            if us.get("prompt_tokens") is not None:
                                parsed_timings["prompt_tokens"] = int(us["prompt_tokens"])
                            if us.get("completion_tokens") is not None:
                                parsed_timings["gen_tokens"] = int(us["completion_tokens"])
                    except Exception:
                        pass
            except _NXCancelled:
                pass
            except (BrokenPipeError, ConnectionResetError, OSError, http.client.HTTPException) as e:
                if not (_crec is not None and NX_CANCEL.is_cancelled(_crec)):
                    if isinstance(e, (BrokenPipeError, ConnectionResetError)):
                        pass
                    else:
                        if nx_text_job:
                            NX_JOBS.update(nx_text_job, status="failed", error=str(e), finished_at=time.time())
                        try:
                            self._send_json(502, {"error": f"Backend error: {e}"})
                        except Exception:
                            pass
            except Exception as e:
                if _crec is not None and NX_CANCEL.is_cancelled(_crec):
                    pass
                elif nx_text_job:
                    NX_JOBS.update(nx_text_job, status="failed", error=str(e), finished_at=time.time())
                try:
                    self._send_json(502, {"error": f"Backend error: {e}"})
                except Exception:
                    pass
            finally:
                _was_cancelled = _crec is not None and NX_CANCEL.is_cancelled(_crec)
                if _was_cancelled:
                    resp_status = 499
                    self.close_connection = True
                    log("Text generation aborted (%s)" % (_crec.get("reason") or "cancelled"))
                if nx_text_job and _was_cancelled:
                    NX_JOBS.update(nx_text_job, status="cancelled", finished_at=time.time(),
                                   content=nx_acc["content"], reasoning=nx_acc["reasoning"], error="Cancelled by user")
                    NX_JOBS.update_chat_message(nx_chat_id, nx_assistant_id, {"textJob": None})
                elif nx_text_job:
                    jt = NX_JOBS.get(nx_text_job) or {}
                    if jt.get("status") != "failed":
                        NX_JOBS.update(nx_text_job, status="done", finished_at=time.time(),
                                       content=nx_acc["content"], reasoning=nx_acc["reasoning"])
                        if nx_acc["content"] or nx_acc["reasoning"]:
                            NX_JOBS.update_chat_message(nx_chat_id, nx_assistant_id, {
                                "content": nx_acc["content"],
                                "reasoning": nx_acc["reasoning"] or None,
                                "textJob": None,
                            })
                        else:
                            NX_JOBS.update_chat_message(nx_chat_id, nx_assistant_id, {"textJob": None})
                    else:
                        NX_JOBS.update_chat_message(nx_chat_id, nx_assistant_id, {"textJob": None})
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                dur_total = time.monotonic() - t0
                if first_token_at is not None:
                    parsed_timings["ttft_ms"] = round((first_token_at - t0) * 1000.0, 1)
                    if parsed_timings.get("gen_tps") is None and parsed_timings.get("gen_tokens"):
                        gen_dur = max(0.05, time.monotonic() - first_token_at)
                        parsed_timings["gen_tps"] = round(parsed_timings["gen_tokens"] / gen_dur, 2)
                    elif parsed_timings.get("gen_tps") is None and stream_token_chunks > 0:
                        gen_dur = max(0.05, time.monotonic() - first_token_at)
                        parsed_timings["gen_tokens"] = stream_token_chunks
                        parsed_timings["gen_tps"] = round(stream_token_chunks / gen_dur, 2)
                with MANAGER.lock:
                    MANAGER.active_requests = max(0, MANAGER.active_requests - 1)
                    MANAGER.last_activity = time.monotonic()
                if path in ("/v1/chat/completions", "/v1/completions", "/completion"):
                    record_request(mid, dur_total, resp_status, timings_override=parsed_timings)
                else:
                    notify_events()
            return



class _NXCancelled(Exception):
    pass


def handle_sig(signum, frame):
    log(f"Signal {signum} received, shutting down...")
    MANAGER.unload()
    os._exit(0)


class ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    signal.signal(signal.SIGTERM, handle_sig)
    signal.signal(signal.SIGINT, handle_sig)
    threading.Thread(target=MANAGER.reaper_loop, daemon=True).start()
    if NX_DLC is not None:
        try:
            NX_DLC.init(token_fn=lambda: (SETTINGS.get("hf_token") or "").strip() or None, log_fn=log)
        except Exception as e:
            log(f"download controls init failed: {e}")
    threading.Thread(target=telemetry_loop, daemon=True).start()
    srv = None
    for attempt in range(20):
        try:
            srv = ReusableServer((LISTEN_HOST, LISTEN_PORT), RouterHandler)
            break
        except OSError:
            if attempt == 19:
                raise
            time.sleep(0.5)
    log(f"Listening on http://{LISTEN_HOST}:{LISTEN_PORT} (models dir: {MODELS_DIR}, ui: {UI_DIR}) v{VERSION}")
    log(f"RAM reserve: keep MemAvailable >= {RAM_RESERVE_MIB} MiB (hard floor {RAM_HARD_FLOOR_MIB} MiB); NPU K cache type default: {NPU_CACHE_TYPE_K}")
    try:
        srv.serve_forever()
    finally:
        MANAGER.unload()


if __name__ == "__main__":
    main()
