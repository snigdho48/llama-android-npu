# NX-AI background job registry: keeps image/text generation state on the server so a
# chat can be reopened later and still show live progress or the finished result.
import json
import os
import re
import threading
import time

AI_DIR = os.environ.get("NX_AI_DIR", "/sdcard/Download/ai")
CHATS_DIR = os.path.join(AI_DIR, "chats")
JOBS_FILE = os.path.join(AI_DIR, "generated", "nx-jobs.json")

_LOCK = threading.RLock()
_JOBS = {}
PROGRESS = {"step": None, "steps": None, "phase": None}
_PROGRESS_RE = re.compile(r"(\d+)\s*/\s*(\d+)\s*-\s*[\d.]+(?:s/it|it/s)")
_CHAT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def _load():
    try:
        with open(JOBS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, dict):
                    if v.get("status") in ("queued", "running"):
                        v["status"] = "interrupted"
                        v["error"] = "Router restarted while this job was running"
                    _JOBS[k] = v
    except Exception:
        pass


def _save():
    try:
        os.makedirs(os.path.dirname(JOBS_FILE), exist_ok=True)
        with _LOCK:
            items = sorted(_JOBS.values(), key=lambda j: j.get("created_at", 0))[-200:]
            data = {j["id"]: j for j in items}
        tmp = JOBS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, JOBS_FILE)
    except Exception:
        pass


_load()


def note_progress(text):
    m = _PROGRESS_RE.search(text or "")
    if m:
        PROGRESS["step"] = int(m.group(1))
        PROGRESS["steps"] = int(m.group(2))
        PROGRESS["phase"] = "sampling"


def reset_progress():
    PROGRESS["step"] = None
    PROGRESS["steps"] = None
    PROGRESS["phase"] = None


def create(kind, chat_id=None, assistant_id=None, model=None, prompt=None, extra=None):
    jid = "%s_%d_%d" % (kind, int(time.time() * 1000), threading.get_ident() % 10000)
    job = {
        "id": jid,
        "kind": kind,
        "status": "queued",
        "chat_id": chat_id if chat_id and _CHAT_ID_RE.match(str(chat_id)) else None,
        "assistant_id": assistant_id,
        "model": model,
        "prompt": (prompt or "")[:500],
        "created_at": time.time(),
        "started_at": None,
        "finished_at": None,
    }
    if extra:
        job.update(extra)
    with _LOCK:
        _JOBS[jid] = job
    _save()
    return jid


def update(jid, **fields):
    with _LOCK:
        j = _JOBS.get(jid)
        if not j:
            return
        j.update(fields)
    if fields.get("status") in ("done", "failed", "cancelled", "canceled"):
        _save()


def get(jid):
    with _LOCK:
        j = _JOBS.get(jid)
        return dict(j) if j else None


def list_jobs(chat_id=None):
    with _LOCK:
        jobs = [dict(j) for j in _JOBS.values()]
    if chat_id:
        jobs = [j for j in jobs if j.get("chat_id") == chat_id]
    jobs.sort(key=lambda j: j.get("created_at", 0), reverse=True)
    return jobs[:100]


def public(job, image_active=None):
    if not job:
        return None
    d = dict(job)
    if d.get("kind") == "image" and d.get("status") == "running":
        if PROGRESS.get("steps"):
            d["progress"] = {"step": PROGRESS["step"], "steps": PROGRESS["steps"]}
        if image_active and image_active.get("started_at"):
            d["started_at"] = d.get("started_at") or image_active.get("started_at")
    if d.get("started_at"):
        end = d.get("finished_at") or time.time()
        d["elapsed_s"] = round(max(0.0, end - d["started_at"]), 1)
    return d


# ---------------- chat persistence ----------------

def _chat_path(cid):
    if not cid or not _CHAT_ID_RE.match(str(cid)):
        return None
    return os.path.join(CHATS_DIR, "%s.json" % cid)


def update_chat_message(chat_id, assistant_id, fields, prompt=None):
    """Merge fields into the assistant message of a saved chat. Never deletes anything."""
    fp = _chat_path(chat_id)
    if not fp or not os.path.isfile(fp):
        return False
    with _LOCK:
        try:
            with open(fp, "r", encoding="utf-8") as f:
                chat = json.load(f)
        except Exception:
            return False
        msgs = chat.get("messages") or []
        target = None
        if assistant_id:
            for m in msgs:
                if m.get("id") == assistant_id:
                    target = m
                    break
        if target is None and prompt is not None:
            # fall back: assistant right after the last user message with this prompt
            for i in range(len(msgs) - 1, 0, -1):
                if msgs[i].get("role") == "assistant" and msgs[i - 1].get("role") == "user" \
                        and (msgs[i - 1].get("content") or "").strip() == (prompt or "").strip():
                    target = msgs[i]
                    break
        if target is None:
            return False
        for k, v in fields.items():
            if v is None:
                target.pop(k, None)
            else:
                target[k] = v
        chat["updatedAt"] = int(time.time() * 1000)
        try:
            tmp = fp + ".job.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(chat, f, ensure_ascii=False)
            os.replace(tmp, fp)
            return True
        except Exception:
            return False


def attach_image_result(job, payload):
    if not job or not job.get("chat_id"):
        return
    gi = {
        "url": payload.get("image_url"),
        "filename": payload.get("filename"),
        "width": payload.get("width"),
        "height": payload.get("height"),
        "steps": payload.get("steps"),
        "seed": payload.get("seed"),
        "generationTimeS": payload.get("generation_time_s"),
        "backend": payload.get("backend"),
        "modelName": payload.get("model_name"),
    }
    content = "Generated with **%s** in %ss on %s." % (
        payload.get("model_name") or job.get("model"), payload.get("generation_time_s"), payload.get("backend"))
    update_chat_message(job["chat_id"], job.get("assistant_id"), {
        "content": content,
        "generatedImage": gi,
        "imageJob": None,
        "metrics": {"durationS": payload.get("generation_time_s")},
    }, prompt=job.get("prompt"))


def attach_image_error(job, msg):
    if not job or not job.get("chat_id"):
        return
    update_chat_message(job["chat_id"], job.get("assistant_id"), {
        "content": "**Error:** %s" % msg,
        "imageJob": None,
    }, prompt=job.get("prompt"))


def attach_video_job(job):
    """Called when a video job finishes; writes the result into the chat."""
    if not job or not job.get("chat_id"):
        return
    aid = job.get("assistant_id")
    status = job.get("status")
    if status == "done":
        gv = {
            "url": job.get("video_url") or job.get("avi_url") or "",
            "downloadUrl": job.get("mp4_download_url") or job.get("download_url") or "",
            "aviDownloadUrl": job.get("download_url"),
            "poster": job.get("poster_url"),
            "filename": job.get("mp4_filename") or job.get("filename") or "video.mp4",
            "width": job.get("width"),
            "height": job.get("height"),
            "frames": job.get("frames"),
            "fps": job.get("fps") or 16,
            "steps": job.get("steps"),
            "seed": job.get("seed") or 0,
            "generationTimeS": job.get("generation_time_s") or 0,
            "backend": job.get("backend") or "",
            "modelName": job.get("model_name") or job.get("model"),
        }
        update_chat_message(job["chat_id"], aid, {
            "content": "Generated video with **%s** in %ss on %s." % (gv["modelName"], gv["generationTimeS"], gv["backend"]),
            "generatedVideo": gv,
            "videoJob": None,
            "metrics": {"durationS": gv["generationTimeS"]},
        }, prompt=job.get("prompt"))
    elif status in ("failed", "cancelled", "canceled"):
        update_chat_message(job["chat_id"], aid, {
            "content": "**Error:** %s" % (job.get("error") or ("Video generation %s" % status)),
            "videoJob": None,
        }, prompt=job.get("prompt"))
