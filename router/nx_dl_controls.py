# NX-AI download controls: Pause / Resume / Retry, per-download speed limits,
# and a max-concurrent-downloads setting for router-managed and external (curl) downloads.
#
# Router-managed downloads (POST /api/hf/download) are run here with
#   curl -L -C - [--limit-rate N] -o <file>.part <url>
# so they can be paused (curl stopped, .part kept), resumed (curl -C -) and throttled.
# External downloads (curl started outside NX-AI) are adopted on demand: their PID, URL,
# destination and --limit-rate are read from /proc and stored in the state file, so Pause can
# stop that PID and Resume can continue it with curl -C -.
#
# State survives router restarts: /sdcard/Download/ai/download-controls.json
import json
import os
import re
import signal
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import ssl

AI_DIR = "/sdcard/Download/ai"
MODELS_DIR = AI_DIR + "/models"
DEFAULT_MODELS_DIR = MODELS_DIR
MMPROJ_DIR = MODELS_DIR + "/mmproj"
IMAGE_MODELS_DIR = AI_DIR + "/image-models"
VIDEO_MODELS_DIR = AI_DIR + "/video-models"
DEFAULT_IMAGE_MODELS_DIR = IMAGE_MODELS_DIR
DEFAULT_VIDEO_MODELS_DIR = VIDEO_MODELS_DIR


def set_storage_paths(models_dir=None, mmproj_dir=None, image_models_dir=None, video_models_dir=None):
    """Called by ai-router when the global model download location changes (applied immediately)."""
    global MODELS_DIR, MMPROJ_DIR, IMAGE_MODELS_DIR, VIDEO_MODELS_DIR
    if models_dir:
        MODELS_DIR = models_dir
        MMPROJ_DIR = mmproj_dir or os.path.join(models_dir, "mmproj")
    elif mmproj_dir:
        MMPROJ_DIR = mmproj_dir
    if image_models_dir:
        IMAGE_MODELS_DIR = image_models_dir
    if video_models_dir:
        VIDEO_MODELS_DIR = video_models_dir


def _storage_roots():
    roots = []
    for d in (MODELS_DIR, MMPROJ_DIR, IMAGE_MODELS_DIR, VIDEO_MODELS_DIR,
              DEFAULT_MODELS_DIR, os.path.join(DEFAULT_MODELS_DIR, "mmproj"),
              DEFAULT_IMAGE_MODELS_DIR, DEFAULT_VIDEO_MODELS_DIR):
        if d and d not in roots:
            roots.append(d)
    return roots
STATE_FILE = AI_DIR + "/download-controls.json"
LOG_DIR = AI_DIR + "/logs"
TERMUX_CURL = "/data/data/com.termux/files/usr/bin/curl"
TERMUX_LIB = "/data/data/com.termux/files/usr/lib"
TERMUX_PY = "/data/data/com.termux/files/usr/bin/python3"
WORKER_SCRIPT = AI_DIR + "/nx_dl_worker.py"
WORKER_TAG = "nx_dl_worker.py"
DEFAULT_MAX_CONCURRENT = 2
TICK_S = 1.0

_LOCK = threading.RLock()
_STATE = {"max_concurrent": DEFAULT_MAX_CONCURRENT, "items": {}}
_PROCS = {}        # item id -> subprocess.Popen (workers started by this router)
_INTENT = {}       # item id -> "pause" | "cancel" | "restart" (why we are stopping its worker)
_ADOPTED = {}      # item id -> pid of an external curl adopted while it keeps running
_SPEED = {}        # item id -> {"samples": [(mono, size)], "last_change": mono}
_TOTALS = {}       # item id -> int
_SEQ = [0]
_STARTED = [False]
_TOKEN_FN = [None]
_LOG_FN = [None]


def _log(msg):
    fn = _LOG_FN[0]
    try:
        if fn:
            fn("[dl-controls] " + msg)
            return
    except Exception:
        pass
    print("[dl-controls] " + msg, flush=True)


# ------------------------------------------------------------------ helpers
def _now():
    return time.time()


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return None


def parse_rate(v):
    """Accepts 0/None/''/'unlimited' -> 0, int bytes/s, or curl-style '500K', '1M', '2MB/s', '750kbps'."""
    if v is None:
        return 0
    if isinstance(v, bool):
        raise ValueError("invalid speed limit")
    if isinstance(v, (int, float)):
        n = int(v)
        if n < 0:
            raise ValueError("speed limit must be >= 0")
        return n
    s = str(v).strip().lower().replace(" ", "")
    if s in ("", "0", "unlimited", "none", "null", "off"):
        return 0
    s = s.replace("/s", "").replace("ps", "").replace("b/s", "")
    m = re.match(r"^(\d+(?:\.\d+)?)([kmg]?)b?$", s)
    if not m:
        raise ValueError("invalid speed limit: %s" % v)
    num = float(m.group(1))
    mult = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2)]
    return int(num * mult)


def rate_label(bps):
    bps = int(bps or 0)
    if bps <= 0:
        return "Unlimited"
    if bps % (1024 ** 2) == 0:
        return "%d MB/s" % (bps // 1024 ** 2)
    if bps >= 1024 ** 2:
        return "%.1f MB/s" % (bps / 1024 ** 2)
    if bps >= 1024:
        return "%d KB/s" % round(bps / 1024)
    return "%d B/s" % bps


def _curl_bin():
    if os.path.isfile(TERMUX_CURL) and os.access(TERMUX_CURL, os.X_OK):
        return TERMUX_CURL
    return "/system/bin/curl"


def _read_cmdline_args(pid):
    try:
        with open("/proc/%d/cmdline" % int(pid), "rb") as f:
            raw = f.read()
    except (OSError, ValueError):
        return []
    return [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]


def _pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 1:
        return False
    try:
        with open("/proc/%d/stat" % pid, "r") as f:
            st = f.read()
        state = st.rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except (OSError, IndexError):
        return False


def _is_worker_args(args):
    """True for our throttled python worker (nx_dl_worker.py <part> <url> <limit>)."""
    return bool(args) and any(os.path.basename(a) == WORKER_TAG for a in args[:3])


def _worker_part(args):
    for i, a in enumerate(args[:3]):
        if os.path.basename(a) == WORKER_TAG and i + 1 < len(args):
            return args[i + 1]
    return None


def _all_curl_procs():
    """[(pid, args, cwd)] for curl/wget/aria2 processes."""
    out = []
    try:
        pids = os.listdir("/proc")
    except OSError:
        return out
    for p in pids:
        if not p.isdigit():
            continue
        args = _read_cmdline_args(p)
        if not args:
            continue
        exe = os.path.basename(args[0])
        if exe not in ("curl", "wget", "aria2c") and not _is_worker_args(args):
            continue
        try:
            cwd = os.readlink("/proc/%s/cwd" % p)
        except OSError:
            cwd = ""
        out.append((int(p), args, cwd))
    return out


def _arg_output(args):
    if _is_worker_args(args):
        return _worker_part(args)
    for i, a in enumerate(args):
        if a in ("-o", "--output", "-O") and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--output="):
            return a.split("=", 1)[1]
        if a.startswith("-o") and len(a) > 2 and not a.startswith("--"):
            return a[2:]
    return None


def _arg_url(args):
    urls = [a for a in args[1:] if re.match(r"^https?://", a, re.I)]
    return urls[-1] if urls else ""


def _arg_limit(args):
    if _is_worker_args(args):
        for i, a in enumerate(args[:3]):
            if os.path.basename(a) == WORKER_TAG and i + 3 < len(args):
                try:
                    return max(0, int(float(args[i + 3])))
                except ValueError:
                    return 0
        return 0
    for i, a in enumerate(args):
        if a == "--limit-rate" and i + 1 < len(args):
            try:
                return parse_rate(args[i + 1])
            except ValueError:
                return 0
        if a.startswith("--limit-rate="):
            try:
                return parse_rate(a.split("=", 1)[1])
            except ValueError:
                return 0
    return 0


def _proc_for_part(part_path, procs=None):
    """Find a live curl writing this .part file. Returns (pid, args) or None."""
    base = os.path.basename(part_path)
    real_dir = os.path.realpath(os.path.dirname(part_path))
    for pid, args, cwd in (procs if procs is not None else _all_curl_procs()):
        out = _arg_output(args)
        if out:
            cand = out if os.path.isabs(out) else os.path.join(cwd or "", out)
            if os.path.basename(cand) == base and os.path.realpath(os.path.dirname(cand)) == real_dir:
                return pid, args
        elif base in " ".join(args) and any(a in ("-O", "--remote-name") for a in args)                 and not any("/api/" in a for a in args):
            # curl -O writes <basename>; never match API client calls whose body merely mentions the file
            return pid, args
    # fall back: whoever holds the file open
    try:
        for p in os.listdir("/proc"):
            if not p.isdigit():
                continue
            fdd = "/proc/%s/fd" % p
            try:
                fds = os.listdir(fdd)
            except OSError:
                continue
            for fd in fds:
                try:
                    tgt = os.readlink(os.path.join(fdd, fd))
                except OSError:
                    continue
                if tgt.endswith(".part") and os.path.realpath(tgt) == os.path.realpath(part_path):
                    args = _read_cmdline_args(p)
                    if args and (os.path.basename(args[0]) in ("curl", "wget", "aria2c") or _is_worker_args(args)):
                        return int(p), args
    except OSError:
        pass
    return None


def _stop_pid(pid, timeout=5.0):
    """SIGTERM, then SIGKILL if needed. Returns True when the pid is gone."""
    if not _pid_alive(pid):
        return True
    try:
        os.kill(int(pid), signal.SIGTERM)
    except OSError:
        return not _pid_alive(pid)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not _pid_alive(pid):
            return True
        time.sleep(0.1)
    try:
        os.kill(int(pid), signal.SIGKILL)
    except OSError:
        pass
    end = time.monotonic() + 2.0
    while time.monotonic() < end:
        if not _pid_alive(pid):
            return True
        time.sleep(0.1)
    return not _pid_alive(pid)


def _sidecar_total(part_path):
    for suffix in (".size",):
        p = part_path + suffix
        try:
            if os.path.isfile(p) and os.path.getsize(p) < 4096:
                raw = open(p).read().strip()
                if raw.isdigit():
                    return int(raw)
        except OSError:
            pass
    meta = part_path + ".meta"
    try:
        if os.path.isfile(meta) and os.path.getsize(meta) < 65536:
            obj = json.loads(open(meta).read())
            if isinstance(obj, dict):
                for k in ("total", "size", "total_bytes", "content_length", "expected"):
                    if obj.get(k):
                        return int(obj[k])
    except Exception:
        pass
    return 0


def _category_for(path):
    d = os.path.realpath(os.path.dirname(path))
    if d.endswith("/image-models"):
        return "image"
    if d.endswith("/video-models"):
        return "video"
    if d.endswith("/mmproj"):
        return "mmproj"
    return "text"


def external_id_for(part_path):
    return "part-" + _category_for(part_path) + "-" + os.path.basename(part_path)



# ------------------------------------------------------------------ remote total size
# Router-managed Hugging Face downloads never learned their total size: the job record had
# no "total" and no .part.size sidecar was written, so the UI showed "X / ?", 0.0% and no ETA.
# Resolve the size in the background (never blocking an API request) and remember it.
_TOTAL_PENDING = {}   # item id -> True while a probe thread runs
_TOTAL_RETRY = {}     # item id -> (mono time of next allowed probe, failures)
_SSL_CTX = ssl.create_default_context()


def _hf_repo_file(url, repo_id="", filename=""):
    repo = (repo_id or "").strip().strip("/")
    fn = (filename or "").strip().lstrip("/")
    try:
        u = urllib.parse.urlparse(url or "")
        if u.netloc.endswith("huggingface.co"):
            parts = [urllib.parse.unquote(x) for x in u.path.split("/") if x]
            if len(parts) >= 4 and parts[2] in ("resolve", "blob"):
                if not repo:
                    repo = parts[0] + "/" + parts[1]
                if not fn:
                    fn = "/".join(parts[4:])
    except Exception:
        pass
    return repo, fn


def _probe_headers(url):
    h = {"User-Agent": "NX-AI-router/1.0", "Accept-Encoding": "identity"}
    try:
        tok = _TOKEN_FN[0]() if _TOKEN_FN[0] else None
    except Exception:
        tok = None
    if tok and "huggingface.co" in (url or ""):
        h["Authorization"] = "Bearer " + tok
    return h


def _probe_total_hf_api(repo, fn):
    if not repo or not fn or "/" not in repo:
        return 0
    sub = fn.rsplit("/", 1)[0] if "/" in fn else ""
    api = "https://huggingface.co/api/models/%s/tree/main%s" % (
        urllib.parse.quote(repo, safe="/"), ("/" + urllib.parse.quote(sub, safe="/")) if sub else "")
    try:
        req = urllib.request.Request(api, headers=_probe_headers(api))
        with urllib.request.urlopen(req, timeout=10, context=_SSL_CTX) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return 0
    if not isinstance(data, list):
        return 0
    for e in data:
        if isinstance(e, dict) and e.get("path") == fn:
            lfs = e.get("lfs") if isinstance(e.get("lfs"), dict) else {}
            for v in (lfs.get("size"), e.get("size")):
                try:
                    if v and int(v) > 0:
                        return int(v)
                except (TypeError, ValueError):
                    pass
    return 0


def _probe_total_http(url):
    """HEAD (following redirects) then a 1-byte Range GET. Reads x-linked-size, Content-Range, Content-Length."""
    if not url or not re.match(r"^https?://", url, re.I):
        return 0
    hdrs = _probe_headers(url)
    try:
        req = urllib.request.Request(url, method="HEAD", headers=hdrs)
        with urllib.request.urlopen(req, timeout=10, context=_SSL_CTX) as resp:
            for k in ("X-Linked-Size", "Content-Length"):
                v = resp.headers.get(k)
                if k == "Content-Length" and (resp.headers.get("Content-Encoding") or "").lower() not in ("", "identity"):
                    continue
                if v and str(v).strip().isdigit() and int(v) > 0:
                    return int(v)
    except Exception:
        pass
    try:
        h2 = dict(hdrs)
        h2["Range"] = "bytes=0-0"
        req = urllib.request.Request(url, headers=h2)
        resp = urllib.request.urlopen(req, timeout=10, context=_SSL_CTX)
        try:
            xl = resp.headers.get("X-Linked-Size")
            if xl and str(xl).strip().isdigit() and int(xl) > 0:
                return int(xl)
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


def _total_probe_worker(iid, url, repo_id, filename, part_path):
    total = 0
    try:
        repo, fn = _hf_repo_file(url, repo_id, filename)
        total = _probe_total_hf_api(repo, fn)
        if total <= 0:
            total = _probe_total_http(url)
    except Exception:
        total = 0
    with _LOCK:
        _TOTAL_PENDING.pop(iid, None)
        if total > 0:
            _TOTALS[iid] = total
            it = _STATE["items"].get(iid)
            if it is not None:
                it["total"] = total
                _save_locked()
            _TOTAL_RETRY.pop(iid, None)
            try:
                # sidecar so external scanners / future restarts know the size too
                if part_path and os.path.isfile(part_path) and not os.path.isfile(part_path + ".size"):
                    with open(part_path + ".size", "w") as f:
                        f.write(str(total))
            except OSError:
                pass
            _log("total size for %s: %d bytes" % (os.path.basename(part_path or iid), total))
        else:
            fails = _TOTAL_RETRY.get(iid, (0, 0))[1] + 1
            _TOTAL_RETRY[iid] = (time.monotonic() + min(600.0, 20.0 * (2 ** min(fails - 1, 5))), fails)


def _ensure_total_locked(it):
    """Return known total or start a background probe (0 while unknown)."""
    t = _total_locked(it)
    if t:
        return t
    st = it.get("status")
    if st in ("done", "canceled"):
        return 0
    iid = it["id"]
    url = it.get("url") or ""
    if not url or _TOTAL_PENDING.get(iid):
        return 0
    nxt = _TOTAL_RETRY.get(iid)
    if nxt and time.monotonic() < nxt[0]:
        return 0
    _TOTAL_PENDING[iid] = True
    threading.Thread(target=_total_probe_worker,
                     args=(iid, url, it.get("repo_id") or "", it.get("filename") or it.get("basename") or "",
                           it.get("part_path") or ""),
                     daemon=True, name="nx-dl-total").start()
    return 0

# ------------------------------------------------------------------ persistence
def _save_locked():
    tmp = STATE_FILE + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(_STATE, f, indent=1, sort_keys=True)
        os.replace(tmp, STATE_FILE)
    except OSError as e:
        _log("state save failed: %s" % e)


def _load():
    try:
        with open(STATE_FILE) as f:
            data = json.load(f)
        if isinstance(data, dict):
            mc = data.get("max_concurrent", DEFAULT_MAX_CONCURRENT)
            _STATE["max_concurrent"] = _norm_max(mc)
            items = data.get("items") or {}
            if isinstance(items, dict):
                _STATE["items"] = {k: v for k, v in items.items() if isinstance(v, dict)}
    except FileNotFoundError:
        pass
    except Exception as e:
        _log("state load failed: %s" % e)


def _norm_max(v):
    if v is None:
        return 0
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("unlimited", "0", "", "none", "null"):
            return 0
        v = int(s)
    v = int(v)
    if v < 0:
        raise ValueError("max_concurrent must be >= 0")
    return v


# ------------------------------------------------------------------ item helpers
def _item_paths(it):
    return it.get("part_path") or ""


def _live_worker_locked(it):
    """Return pid of the live worker for this item (ours or adopted external), else None."""
    iid = it["id"]
    p = _PROCS.get(iid)
    if p is not None and p.poll() is None:
        return p.pid
    pid = _ADOPTED.get(iid)
    if pid and _pid_alive(pid):
        args = _read_cmdline_args(pid)
        if args and os.path.basename(it["part_path"]) in " ".join(args):
            return pid
    return None


def _find_item_locked(key):
    key = str(key or "")
    items = _STATE["items"]
    if key in items:
        return items[key]
    kl = key.lower()
    for it in items.values():
        if kl in (str(it.get("basename", "")).lower(), os.path.basename(it.get("part_path", "")).lower()):
            return it
    # external id form: part-<cat>-<file>.part
    m = re.match(r"^part-[a-z]+-(.+\.part)$", key)
    if m:
        base = m.group(1)[:-5].lower()
        for it in items.values():
            if str(it.get("basename", "")).lower() == base:
                return it
    if key.startswith("npu-"):
        base = key[4:].lower()
        for it in items.values():
            if str(it.get("basename", "")).lower() == base:
                return it
    return None


def _locate_part(key):
    """Resolve an id/basename to an existing .part path on disk (for external downloads)."""
    key = str(key or "")
    names = []
    m = re.match(r"^part-[a-z]+-(.+\.part)$", key)
    if m:
        names.append(m.group(1))
    elif key.startswith("npu-"):
        names.append(key[4:] + ".part")
    else:
        names.append(key if key.endswith(".part") else key + ".part")
        names.append(os.path.basename(key))
    roots = _storage_roots()
    for root in roots:
        for n in names:
            n = os.path.basename(n)
            if not n or n in (".", ".."):
                continue
            p = os.path.join(root, n)
            if os.path.isfile(p):
                return p
    return None


def _new_item(iid, basename, url, part_path, source, status):
    return {
        "id": iid,
        "basename": basename,
        "filename": basename,
        "repo_id": "",
        "url": url or "",
        "part_path": part_path,
        "final_path": part_path[:-5] if part_path.endswith(".part") else part_path,
        "source": source,
        "status": status,
        "speed_limit_bps": 0,   # default is ALWAYS unlimited for a new download
        "error": None,
        "started_at": _now(),
        "updated_at": _now(),
        "queued_at": None,
        "managed": source != "external",
    }


def _adopt_external_locked(key, procs=None):
    """Ensure a state item exists for an external .part download. Returns item or None."""
    it = _find_item_locked(key)
    if it:
        return it
    part = _locate_part(key)
    if not part:
        return None
    base = os.path.basename(part)[:-5]
    iid = key if str(key).startswith(("part-", "npu-")) else external_id_for(part)
    it = _new_item(iid, base, "", part, "external", "downloading")
    found = _proc_for_part(part, procs)
    if found:
        pid, args = found
        it["url"] = _arg_url(args)
        it["speed_limit_bps"] = _arg_limit(args)
        it["limit_from_cmdline"] = True
        _ADOPTED[iid] = pid
    _STATE["items"][iid] = it
    return it


def _refresh_external_locked(it, procs):
    """Keep URL / limit / pid of a still-external running curl up to date."""
    if it.get("managed"):
        return
    if _PROCS.get(it["id"]) is not None:
        return
    found = _proc_for_part(it["part_path"], procs)
    if found:
        pid, args = found
        _ADOPTED[it["id"]] = pid
        u = _arg_url(args)
        if u:
            it["url"] = u
        if it.get("limit_from_cmdline", True) and not it.get("limit_user_set"):
            it["speed_limit_bps"] = _arg_limit(args)


def _is_external_item(it):
    return it.get("source") == "external" or bool(it.get("external"))


def _completed_on_disk(it):
    """True when the final file exists (non-empty) and the .part file is gone."""
    final = it.get("final_path") or ""
    part = it.get("part_path") or ""
    if not final:
        return False
    try:
        if not os.path.isfile(final) or os.path.getsize(final) <= 0:
            return False
    except OSError:
        return False
    if part and os.path.exists(part):
        return False
    return True


def _reconcile_completed_locked():
    """External downloads whose final file landed (and whose .part is gone) are 'done',
    even if the state file still holds an old error/paused/downloading entry."""
    changed = False
    for it in _STATE["items"].values():
        if not _is_external_item(it):
            continue
        if it.get("status") == "canceled":
            continue
        if not _completed_on_disk(it):
            continue
        if _PROCS.get(it["id"]) is not None and _PROCS[it["id"]].poll() is None:
            continue
        sz = _size(it["final_path"]) or 0
        if (it.get("status") != "done" or it.get("error") or int(it.get("final_size") or 0) != sz
                or int(it.get("total") or 0) != sz):
            if it.get("status") != "done":
                _log("completed on disk: %s (%d bytes), was %s" % (it["basename"], sz, it.get("status")))
            it["status"] = "done"
            it["error"] = None
            it["final_size"] = sz
            it["total"] = sz
            it["downloaded"] = sz
            it["percent"] = 100.0
            it["speed_bps"] = 0
            it["pid"] = None
            it["updated_at"] = _now()
            changed = True
        _ADOPTED.pop(it["id"], None)
    if changed:
        _save_locked()
    return changed


# ------------------------------------------------------------------ workers
def _spawn_locked(it):
    part = it["part_path"]
    url = it.get("url") or ""
    if not url:
        it["status"] = "error"
        it["error"] = "Source URL unknown; cannot resume this download"
        it["updated_at"] = _now()
        _save_locked()
        return False
    os.makedirs(os.path.dirname(part), exist_ok=True)
    lim = int(it.get("speed_limit_bps") or 0)
    tok = None
    try:
        tok = _TOKEN_FN[0]() if _TOKEN_FN[0] else None
    except Exception:
        tok = None
    env = dict(os.environ)
    if os.path.isfile(WORKER_SCRIPT) and os.path.isfile(TERMUX_PY):
        # Throttled worker: resumes from the .part size (Range) and hard-caps the rate.
        cmd = [TERMUX_PY, "-u", WORKER_SCRIPT, os.path.abspath(part), url, str(max(0, lim))]
        env["LD_LIBRARY_PATH"] = TERMUX_LIB + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        if tok:
            env["NX_HF_TOKEN"] = tok
    else:
        cmd = [_curl_bin(), "-L", "-C", "-", "--retry", "5", "--retry-delay", "3",
               "--connect-timeout", "30", "-sS"]
        if lim > 0:
            cmd += ["--limit-rate", str(max(1, int(lim * 0.9)))]
        if tok and "huggingface.co" in url:
            cmd += ["-H", "Authorization: Bearer " + tok]
        cmd += ["-o", os.path.basename(part), url]
        if cmd[0] == TERMUX_CURL:
            env["LD_LIBRARY_PATH"] = TERMUX_LIB + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        errf = open(os.path.join(LOG_DIR, "dl-controls.log"), "ab")
    except OSError:
        errf = subprocess.DEVNULL
    try:
        p = subprocess.Popen(cmd, cwd=os.path.dirname(part), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=errf, env=env, start_new_session=True)
    except Exception as e:
        it["status"] = "error"
        it["error"] = "Failed to start curl: %s" % e
        it["updated_at"] = _now()
        _save_locked()
        return False
    _PROCS[it["id"]] = p
    _ADOPTED.pop(it["id"], None)
    _SPEED.pop(it["id"], None)  # fresh speed window after a (re)start
    _INTENT.pop(it["id"], None)
    it["managed"] = True
    it["status"] = "downloading"
    it["error"] = None
    it["pid"] = p.pid
    it["updated_at"] = _now()
    it["worker_started_at"] = _now()
    _save_locked()
    _log("started %s (pid %d, limit %s)" % (it["basename"], p.pid, rate_label(lim)))
    return True


def _active_count_locked(procs=None):
    procs = procs if procs is not None else _all_curl_procs()
    n = 0
    counted_parts = set()
    for it in _STATE["items"].values():
        if it.get("status") == "downloading" and _live_worker_locked(it):
            n += 1
            counted_parts.add(os.path.realpath(it["part_path"]))
    # external curls not tracked as items
    for pid, args, cwd in procs:
        out = _arg_output(args)
        if not out:
            continue
        cand = out if os.path.isabs(out) else os.path.join(cwd or "", out)
        rp = os.path.realpath(cand)
        if rp in counted_parts:
            continue
        if any(os.path.basename(rp) == os.path.basename(c) for c in counted_parts):
            continue
        counted_parts.add(rp)
        n += 1
    return n


def _slots_free_locked(procs=None):
    mc = int(_STATE.get("max_concurrent") or 0)
    if mc <= 0:
        return True
    return _active_count_locked(procs) < mc


def _request_start_locked(it):
    """Start now if a slot is free, otherwise queue."""
    if _slots_free_locked():
        return _spawn_locked(it)
    it["status"] = "queued"
    it["queued_at"] = _now()
    it["updated_at"] = _now()
    it["error"] = None
    _save_locked()
    return True


def _stop_worker_locked(it, intent):
    """Stop the item's worker (ours or external). Returns True if stopped/none running."""
    iid = it["id"]
    pid = _live_worker_locked(it)
    if pid is None:
        found = _proc_for_part(it["part_path"])
        if found:
            pid = found[0]
            if not it.get("url"):
                it["url"] = _arg_url(found[1])
    if pid is None:
        return True
    _INTENT[iid] = intent
    # record external details before killing
    args = _read_cmdline_args(pid)
    if args:
        u = _arg_url(args)
        if u and not it.get("url"):
            it["url"] = u
    ok = _stop_pid(pid)
    p = _PROCS.get(iid)
    if p is not None:
        try:
            p.wait(timeout=2)
        except Exception:
            pass
        _PROCS.pop(iid, None)
    _ADOPTED.pop(iid, None)
    return ok


def _finish_locked(it):
    part = it["part_path"]
    final = it["final_path"]
    try:
        if os.path.isfile(part):
            os.replace(part, final)
    except OSError as e:
        it["status"] = "error"
        it["error"] = "Downloaded but could not rename: %s" % e
        return
    sz = _size(final) or 0
    it["status"] = "done"
    it["error"] = None
    it["final_size"] = sz
    it["speed_bps"] = 0
    it["updated_at"] = _now()
    _log("complete %s (%d bytes)" % (it["basename"], sz))


def _check_workers_locked(procs):
    for iid, it in list(_STATE["items"].items()):
        p = _PROCS.get(iid)
        if p is not None:
            rc = p.poll()
            if rc is None:
                continue
            _PROCS.pop(iid, None)
            intent = _INTENT.pop(iid, None)
            if intent in ("pause", "cancel", "restart"):
                continue
            if it.get("status") != "downloading":
                continue
            _handle_exit_locked(it, rc)
            continue
        pid = _ADOPTED.get(iid)
        if pid:
            if _pid_alive(pid) and os.path.basename(it["part_path"]) in " ".join(_read_cmdline_args(pid)):
                continue
            _ADOPTED.pop(iid, None)
            intent = _INTENT.pop(iid, None)
            if intent in ("pause", "cancel", "restart"):
                continue
            if it.get("status") == "downloading" and not it.get("managed"):
                # external curl ended on its own
                if os.path.isfile(it["final_path"]) and not os.path.isfile(it["part_path"]):
                    it["status"] = "done"
                    it["updated_at"] = _now()
                elif os.path.isfile(it["part_path"]):
                    total = _total_locked(it)
                    sz = _size(it["part_path"]) or 0
                    if total and sz >= total:
                        _finish_locked(it)
                    else:
                        it["status"] = "error"
                        it["error"] = "External download stopped at %d bytes" % sz
                        it["updated_at"] = _now()
                _save_locked()


def _handle_exit_locked(it, rc):
    part = it["part_path"]
    sz = _size(part)
    total = _total_locked(it)
    if rc == 0 and sz is not None and (not total or sz >= total):
        _finish_locked(it)
    elif rc == 0 and sz is None and os.path.isfile(it["final_path"]):
        it["status"] = "done"
    else:
        it["status"] = "error"
        it["error"] = "curl exited with code %s at %s bytes" % (rc, sz if sz is not None else 0)
        it["updated_at"] = _now()
        _log("failed %s: %s" % (it["basename"], it["error"]))
    it["speed_bps"] = 0
    _save_locked()


def _total_locked(it):
    iid = it["id"]
    t = _TOTALS.get(iid) or 0
    if not t:
        t = _sidecar_total(it["part_path"]) or int(it.get("total") or 0)
        if t:
            _TOTALS[iid] = t
    return t


def _speed_locked(it, size):
    mono = time.monotonic()
    ent = _SPEED.setdefault(it["id"], {"samples": [], "last_change": mono})
    s = ent["samples"]
    if not s:
        s.append((mono, size))
    elif size != s[-1][1]:
        if size < s[-1][1]:
            s.clear()
        s.append((mono, size))
        ent["last_change"] = mono
    elif mono - s[-1][0] >= 0.5:
        s.append((mono, size))
    while len(s) > 2 and mono - s[1][0] > 10:
        s.pop(0)
    if mono - ent["last_change"] > 10 or len(s) < 2:
        return 0
    # smooth: measure over at least ~4 s so one bursty sample cannot spike the readout
    first = 0
    for i in range(len(s) - 1):
        if s[-1][0] - s[i][0] >= 4.0:
            first = i
        else:
            break
    dt = s[-1][0] - s[first][0]
    db = s[-1][1] - s[first][1]
    if dt <= 0.2 or db <= 0:
        return 0
    spd = int(db / dt)
    lim = int(it.get("speed_limit_bps") or 0)
    if lim > 0 and spd > lim:
        spd = lim  # the worker hard-caps at lim; never display more than the selection
    return spd


def _schedule_locked(procs):
    queued = [it for it in _STATE["items"].values() if it.get("status") == "queued"]
    queued.sort(key=lambda x: x.get("queued_at") or x.get("started_at") or 0)
    for it in queued:
        if not _slots_free_locked(procs):
            break
        _spawn_locked(it)
        procs = _all_curl_procs()


def _migrate_curl_locked(procs):
    """Move running curl downloads that have a speed limit onto the throttled worker so the
    limit is a hard cap. Unlimited downloads keep curl (no cap needed). Continues the .part."""
    if not (os.path.isfile(WORKER_SCRIPT) and os.path.isfile(TERMUX_PY)):
        return
    changed = False
    for it in list(_STATE["items"].values()):
        if it.get("status") != "downloading":
            continue
        if int(it.get("speed_limit_bps") or 0) <= 0:
            continue
        if not os.path.isfile(it.get("part_path") or ""):
            continue
        found = _proc_for_part(it["part_path"], procs)
        if not found or _is_worker_args(found[1]):
            continue
        if not it.get("url"):
            u = _arg_url(found[1])
            if u:
                it["url"] = u
        if not it.get("url"):
            continue
        if not _stop_worker_locked(it, "restart"):
            continue
        _INTENT.pop(it["id"], None)
        it["status"] = "downloading"
        _spawn_locked(it)
        _log("moved %s to throttled worker (hard cap %s)" % (it["basename"], rate_label(it.get("speed_limit_bps"))))
        changed = True
    # external curls with --limit-rate that are not tracked yet
    tracked = set(os.path.realpath(it.get("part_path") or "") for it in _STATE["items"].values())
    for pid, args, cwd in procs:
        if _is_worker_args(args):
            continue
        out = _arg_output(args)
        if not out or not out.endswith(".part"):
            continue
        cand = out if os.path.isabs(out) else os.path.join(cwd or "", out)
        if os.path.realpath(cand) in tracked or not os.path.isfile(cand):
            continue
        if _arg_limit(args) <= 0:
            continue
        it = _adopt_external_locked(external_id_for(cand), procs)
        if it is None or it.get("status") != "downloading":
            continue
        if not it.get("url"):
            continue
        found = _proc_for_part(it["part_path"])
        if found and not _is_worker_args(found[1]):
            if not _stop_worker_locked(it, "restart"):
                continue
            _INTENT.pop(it["id"], None)
            _spawn_locked(it)
            _log("moved external %s to throttled worker (hard cap %s)" % (it["basename"], rate_label(it.get("speed_limit_bps"))))
            changed = True
    if changed:
        _save_locked()


def _tick():
    with _LOCK:
        procs = _all_curl_procs()
        _check_workers_locked(procs)
        _reconcile_completed_locked()
        procs = _all_curl_procs()
        _migrate_curl_locked(procs)
        procs = _all_curl_procs()
        _schedule_locked(procs)


def _loop():
    while True:
        try:
            _tick()
        except Exception as e:
            _log("tick error: %s" % e)
        time.sleep(TICK_S)


def init(token_fn=None, log_fn=None):
    if _STARTED[0]:
        return
    _STARTED[0] = True
    _TOKEN_FN[0] = token_fn
    _LOG_FN[0] = log_fn
    with _LOCK:
        _load()
        procs = _all_curl_procs()
        for it in _STATE["items"].values():
            found = _proc_for_part(it["part_path"], procs)
            st = it.get("status")
            if st == "downloading":
                if found:
                    # worker survived the router restart; keep tracking it
                    if it.get("managed") and found[0]:
                        _ADOPTED[it["id"]] = found[0]
                    else:
                        _ADOPTED[it["id"]] = found[0]
                else:
                    # worker died with the router: continue from the .part file
                    if os.path.isfile(it["final_path"]) and not os.path.isfile(it["part_path"]):
                        it["status"] = "done"
                    else:
                        it["status"] = "queued"
                        it["queued_at"] = _now()
            elif st in ("paused", "queued"):
                if found and st == "paused":
                    # someone restarted it externally; reflect reality
                    it["status"] = "downloading"
                    _ADOPTED[it["id"]] = found[0]
        _reconcile_completed_locked()
        _save_locked()
    threading.Thread(target=_loop, daemon=True, name="nx-dl-controls").start()
    _log("initialized (max_concurrent=%s, items=%d)" % (_STATE.get("max_concurrent"), len(_STATE["items"])))


# ------------------------------------------------------------------ public API used by router
def start_managed(repo_id=None, filename=None, url=None, speed_limit=None):
    if repo_id and filename:
        repo_id = repo_id.strip().strip("/")
        if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo_id):
            raise ValueError("Invalid repo_id")
        clean_rel = filename.strip().lstrip("/")
        bname = os.path.basename(clean_rel)
        if not bname.lower().endswith(".gguf"):
            raise ValueError("Filename must end with .gguf")
        dl_url = "https://huggingface.co/%s/resolve/main/%s" % (
            urllib.parse.quote(repo_id, safe="/"), urllib.parse.quote(clean_rel, safe="/"))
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
    if not bname or "/" in bname or "\\" in bname or ".." in bname:
        raise ValueError("Invalid target filename")
    limit = parse_rate(speed_limit) if speed_limit is not None else 0  # new downloads default to Unlimited
    with _LOCK:
        for it in _STATE["items"].values():
            if it.get("basename", "").lower() == bname.lower() and it.get("status") in ("downloading", "queued"):
                return public_job(it)
        _SEQ[0] += 1
        iid = "dl-%d-%d" % (_SEQ[0], int(_now()))
        it = _new_item(iid, bname, dl_url, os.path.join(MODELS_DIR, bname + ".part"), "huggingface", "queued")
        it["repo_id"] = repo_id or ""
        it["filename"] = filename or bname
        it["speed_limit_bps"] = limit
        it["queued_at"] = _now()
        _STATE["items"][iid] = it
        _request_start_locked(it)
        return public_job(it)


def cancel_managed(jid):
    with _LOCK:
        it = _STATE["items"].get(str(jid))
        if not it:
            return False
        if it.get("status") in ("downloading", "queued", "paused"):
            _stop_worker_locked(it, "cancel")
            try:
                if os.path.isfile(it["part_path"]):
                    os.remove(it["part_path"])
            except OSError:
                pass
            it["status"] = "canceled"
            it["updated_at"] = _now()
            _save_locked()
        return True


def list_managed():
    with _LOCK:
        items = [public_job(it) for it in _STATE["items"].values() if it.get("source") != "external" or it.get("managed")]
    items.sort(key=lambda x: x["started_at"], reverse=True)
    return items[:20]


def public_job(it):
    part = it["part_path"]
    st = it.get("status")
    if st == "done":
        size = int(it.get("final_size") or _size(it["final_path"]) or 0)
    else:
        size = _size(part)
        if size is None:
            size = int(it.get("final_size") or _size(it["final_path"]) or 0)
    total = _ensure_total_locked(it)
    speed = 0
    if st == "downloading":
        speed = _speed_locked(it, int(size))
        if not speed:
            speed = int(it.get("speed_bps") or 0)
    return {
        "id": it["id"],
        "repo_id": it.get("repo_id") or "",
        "filename": it.get("filename") or it["basename"],
        "basename": it["basename"],
        "url": it.get("url") or "",
        "status": st,
        "downloaded": int(size),
        "total": int(total),
        "speed_bps": speed,
        "eta_s": round((total - size) / speed, 1) if (speed > 0 and total > size) else None,
        "error": it.get("error"),
        "speed_limit_bps": int(it.get("speed_limit_bps") or 0),
        "speed_limit_label": rate_label(it.get("speed_limit_bps") or 0),
        "started_at": it.get("started_at") or _now(),
        "updated_at": it.get("updated_at") or _now(),
        "elapsed_s": _elapsed(it, st),
    }


def _elapsed(it, st):
    try:
        start = float(it.get("started_at") or 0)
    except (TypeError, ValueError):
        return None
    if not start:
        return None
    if st in ("downloading", "queued"):
        end = _now()
    else:
        try:
            end = float(it.get("paused_at") or it.get("updated_at") or _now())
        except (TypeError, ValueError):
            end = _now()
    return round(max(0.0, end - start), 1)


# ------------------------------------------------------------------ controls
class ControlError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code
        self.msg = msg


def _resolve_locked(key, procs):
    it = _find_item_locked(key)
    if it is None:
        it = _adopt_external_locked(key, procs)
    if it is None:
        raise ControlError(404, "Download not found: %s" % key)
    _refresh_external_locked(it, procs)
    return it


def pause(key):
    with _LOCK:
        procs = _all_curl_procs()
        it = _resolve_locked(key, procs)
        st = it.get("status")
        live = _live_worker_locked(it) or (_proc_for_part(it["part_path"], procs) or [None])[0]
        if st == "paused":
            return public_job(it)
        if st == "queued" and not live:
            it["status"] = "paused"
            it["updated_at"] = _now()
            _save_locked()
            return public_job(it)
        if st != "downloading" and not live:
            raise ControlError(409, "Download is %s; only active or queued downloads can be paused" % st)
        if not it.get("url"):
            found = _proc_for_part(it["part_path"], procs)
            if found:
                it["url"] = _arg_url(found[1])
        if not _stop_worker_locked(it, "pause"):
            raise ControlError(500, "Could not stop download worker")
        _INTENT.pop(it["id"], None)
        it["status"] = "paused"
        it["speed_bps"] = 0
        it["pid"] = None
        it["updated_at"] = _now()
        it["paused_at"] = _now()
        _save_locked()
        _log("paused %s at %s bytes" % (it["basename"], _size(it["part_path"])))
        return public_job(it)


def resume(key):
    with _LOCK:
        procs = _all_curl_procs()
        it = _resolve_locked(key, procs)
        st = it.get("status")
        if st == "downloading" and (_live_worker_locked(it) or _proc_for_part(it["part_path"], procs)):
            return public_job(it)
        if st == "queued":
            return public_job(it)
        if st not in ("paused", "downloading"):
            raise ControlError(409, "Download is %s; use Retry for failed downloads" % st)
        if not it.get("url"):
            raise ControlError(409, "Source URL unknown; cannot resume")
        if os.path.isfile(it["final_path"]) and not os.path.isfile(it["part_path"]):
            raise ControlError(409, "Already downloaded")
        _request_start_locked(it)
        _log("resume %s -> %s" % (it["basename"], it["status"]))
        return public_job(it)


def retry(key):
    with _LOCK:
        procs = _all_curl_procs()
        it = _resolve_locked(key, procs)
        st = it.get("status")
        if st in ("downloading", "queued") and (_live_worker_locked(it) or st == "queued"):
            return public_job(it)
        if _completed_on_disk(it):
            it["status"] = "done"
            it["error"] = None
            _reconcile_completed_locked()
            _save_locked()
            raise ControlError(409, "Download already completed")
        if st == "done":
            raise ControlError(409, "Download already completed")
        if not it.get("url"):
            found = _proc_for_part(it["part_path"], procs)
            if found:
                it["url"] = _arg_url(found[1])
        if not it.get("url"):
            raise ControlError(409, "Source URL unknown; cannot retry")
        it["error"] = None
        _request_start_locked(it)
        _log("retry %s -> %s" % (it["basename"], it["status"]))
        return public_job(it)


def set_limit(key, value):
    lim = parse_rate(value)
    with _LOCK:
        procs = _all_curl_procs()
        it = _resolve_locked(key, procs)
        prev = int(it.get("speed_limit_bps") or 0)
        it["speed_limit_bps"] = lim
        it["limit_user_set"] = True
        it["updated_at"] = _now()
        restarted = False
        live = _live_worker_locked(it)
        if not live:
            found = _proc_for_part(it["part_path"], procs)
            live = found[0] if found else None
        # A live curl means the transfer is running, whatever stale status the state file holds.
        if live and it.get("status") in ("error", "failed"):
            it["status"] = "downloading"
            it["error"] = None
        if live and it.get("status") == "downloading":
            # compare against the limit the running curl was actually started with
            current = _arg_limit(_read_cmdline_args(live))
            if current != lim:
                if not it.get("url"):
                    it["url"] = _arg_url(_read_cmdline_args(live))
                if not _stop_worker_locked(it, "restart"):
                    raise ControlError(500, "Could not stop download worker to change limit")
                _INTENT.pop(it["id"], None)
                if not it.get("url"):
                    it["status"] = "error"
                    it["error"] = "Source URL unknown; cannot restart with new limit"
                else:
                    _spawn_locked(it)  # curl -C - continues from the .part file
                    restarted = True
        _save_locked()
        _log("limit %s: %s -> %s%s" % (it["basename"], rate_label(prev), rate_label(lim), " (restarted)" if restarted else ""))
        out = public_job(it)
        out["restarted"] = restarted
        return out


def get_config():
    with _LOCK:
        mc = int(_STATE.get("max_concurrent") or 0)
        return {
            "max_concurrent": mc,
            "max_concurrent_label": "Unlimited" if mc <= 0 else str(mc),
            "default_speed_limit_bps": 0,
            "default_speed_limit_label": "Unlimited",
            "active": _active_count_locked(),
            "queued": sum(1 for it in _STATE["items"].values() if it.get("status") == "queued"),
        }


def set_config(req):
    if "max_concurrent" not in req:
        raise ControlError(400, "Missing max_concurrent")
    try:
        mc = _norm_max(req.get("max_concurrent"))
    except (TypeError, ValueError):
        raise ControlError(400, "Invalid max_concurrent")
    with _LOCK:
        _STATE["max_concurrent"] = mc
        _save_locked()
        _schedule_locked(_all_curl_procs())
    _log("max_concurrent set to %s" % (mc or "unlimited"))
    return get_config()


def enrich(payload):
    """Annotate /api/downloads entries with control info and add paused/queued/failed tracked items."""
    if not isinstance(payload, dict):
        return payload
    with _LOCK:
        _reconcile_completed_locked()
        procs = _all_curl_procs()
        # observe external downloads so their URL / limit are remembered before anyone pauses them
        changed = False
        lst = list(payload.get("downloads") or [])
        for j in lst:
            if j.get("source") == "external" and str(j.get("id", "")).startswith("part-") and j.get("status") == "downloading":
                before = len(_STATE["items"])
                it = _find_item_locked(j["id"]) or _adopt_external_locked(j["id"], procs)
                if it is not None:
                    _refresh_external_locked(it, procs)
                    if len(_STATE["items"]) != before:
                        changed = True
        if changed:
            _save_locked()

        by_base = {}
        for it in _STATE["items"].values():
            by_base[it["basename"].lower()] = it
        out = []
        seen = set()
        # drop filesystem-derived duplicates of a tracked item (e.g. a paused managed .part
        # that the external scanner still reports because it changed recently)
        deduped = []
        tracked_bases = set(by_base)
        present_bases = set()
        for j in lst:
            base = os.path.basename(str(j.get("basename") or j.get("filename") or "")).lower()
            if str(j.get("id", "")).startswith("part-") and base in tracked_bases:
                it0 = by_base[base]
                if any(os.path.basename(str(o.get("basename") or "")).lower() == base and not str(o.get("id", "")).startswith("part-") for o in lst):
                    continue
            if base in present_bases and str(j.get("id", "")).startswith("part-"):
                continue
            present_bases.add(base)
            deduped.append(j)
        lst = deduped
        for j in lst:
            j = dict(j)
            base = os.path.basename(str(j.get("basename") or j.get("filename") or "")).lower()
            it = _STATE["items"].get(str(j.get("id"))) or by_base.get(base)
            if it is not None and it.get("status") in ("paused", "queued") and j.get("status") != "done":
                # tracked paused/queued state wins over filesystem-derived status
                if not _proc_for_part(it["part_path"], procs):
                    j["status"] = it["status"]
                    j["speed_bps"] = 0
                    j["eta_s"] = None
            if it is not None and it.get("status") == "done" and _completed_on_disk(it):
                sz = int(it.get("final_size") or _size(it["final_path"]) or 0)
                j["status"] = "done"
                j["error"] = None
                j["downloaded"] = sz
                j["total"] = sz
                j["percent"] = 100.0
                j["speed_bps"] = 0
                j["eta_s"] = None
            elif (it is not None and j.get("status") in ("error", "failed")
                  and _proc_for_part(it["part_path"], procs)):
                # stale error entry but the transfer is actually running: show it as downloading
                j["status"] = "downloading"
                j["error"] = None
            _fill_progress(j, it)
            _annotate(j, it, procs)
            if it is not None:
                seen.add(it["id"])
            seen.add(base)
            out.append(j)
        # add tracked items that the normal listing does not show (paused external, queued, failed managed)
        for it in _STATE["items"].values():
            if it["id"] in seen or it["basename"].lower() in seen:
                continue
            st = it.get("status")
            if st == "canceled":
                continue
            if st == "done" and not it.get("managed") and it.get("source") != "external":
                continue
            j = public_job(it)
            j["source"] = "huggingface" if it.get("source") != "external" else "external"
            j["group"] = _category_for(it["part_path"])
            j["external"] = it.get("source") == "external"
            j["path"] = it["part_path"]
            t = j.get("total") or 0
            j["percent"] = round(min(100.0, j["downloaded"] * 100.0 / t), 1) if t else (100.0 if st == "done" else 0)
            _fill_progress(j, it)
            _annotate(j, it, procs)
            out.append(j)
        counts = {}
        for j in out:
            counts[j.get("status")] = counts.get(j.get("status"), 0) + 1
        payload = dict(payload)
        payload["downloads"] = out
        payload["counts"] = counts
        mc = int(_STATE.get("max_concurrent") or 0)
        payload["max_concurrent"] = mc
        payload["default_speed_limit_bps"] = 0
    return payload



def _fill_progress(j, it):
    """Make sure every entry has total, percent, live speed, ETA and elapsed where knowable."""
    st = j.get("status")
    size = int(j.get("downloaded") or 0)
    total = int(j.get("total") or 0)
    if it is not None:
        if not total and st != "done":
            total = _ensure_total_locked(it)
        if not total and st == "done":
            total = size
        if st == "downloading":
            sp = _speed_locked(it, size)
            if sp > 0 or not j.get("speed_bps"):
                j["speed_bps"] = int(sp)
        if j.get("elapsed_s") is None:
            j["elapsed_s"] = _elapsed(it, st)
    if total and int(j.get("total") or 0) != total:
        j["total"] = total
    if total > 0:
        j["percent"] = 100.0 if st == "done" else round(min(100.0, size * 100.0 / total), 1)
    elif st == "done":
        j["percent"] = 100.0
    speed = int(j.get("speed_bps") or 0)
    if st == "downloading" and speed > 0 and total > size:
        j["eta_s"] = round((total - size) / speed, 1)
    elif st != "downloading":
        j["eta_s"] = None
    # speed limit selector must always have a value (default Unlimited)
    if j.get("speed_limit_bps") is None:
        j["speed_limit_bps"] = 0
    if not j.get("speed_limit_label"):
        j["speed_limit_label"] = rate_label(j.get("speed_limit_bps") or 0)

def _annotate(j, it, procs):
    st = j.get("status")
    lim = None
    if it is not None:
        try:
            lim = int(float(it.get("speed_limit_bps") or 0))
        except (TypeError, ValueError):
            lim = 0
        if not it.get("managed") and st == "downloading" and not it.get("limit_user_set"):
            found = _proc_for_part(it["part_path"], procs)
            if found:
                lim = _arg_limit(found[1])
        if not j.get("url") and it.get("url"):
            j["url"] = it["url"]
    elif j.get("source") == "external" or j.get("external"):
        pth = j.get("path")
        if pth and str(pth).endswith(".part"):
            found = _proc_for_part(pth, procs)
            if found:
                lim = _arg_limit(found[1])
                if not j.get("url"):
                    j["url"] = _arg_url(found[1])
    if lim is None:
        lim = 0
    j["speed_limit_bps"] = lim
    j["speed_limit_label"] = rate_label(lim)
    controllable = st in ("downloading", "queued", "paused", "error", "failed")
    if j.get("source") == "npu" and it is None:
        controllable = False
    j["can_pause"] = controllable and st in ("downloading", "queued")
    j["can_resume"] = controllable and st == "paused"
    j["can_retry"] = controllable and st in ("error", "failed")
    j["cancelable"] = bool(j.get("cancelable")) and st in ("downloading", "queued")
    if st == "paused":
        j["speed_bps"] = 0
