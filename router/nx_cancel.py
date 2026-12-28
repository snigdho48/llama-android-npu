"""NX-AI cancellation registry.

Tracks in-flight generation requests so that an explicit UI Stop (POST /api/cancel,
POST /api/jobs/<id>/cancel) or, for plain OpenAI-compatible clients, a TCP disconnect
immediately aborts the underlying work:
  * llama-server: the upstream http.client connection socket is shut down + closed,
    which makes llama-server drop the slot (also while it is still in prefill).
  * sd-cli / dsh: the subprocess process group gets SIGTERM, then SIGKILL.

UI requests (NX-AI chat sends nx_request_id / nx_chat_id or X-NX-UI) are NOT aborted
when the browser connection drops, so closing/refreshing the tab keeps the job running.
"""
import os
import select
import signal
import socket
import threading
import time

_LOCK = threading.RLock()
_ACTIVE = {}          # rid -> record
_PENDING = {}         # key -> expiry (cancel arrived before the request registered)
_PENDING_TTL = 180.0
_SEQ = [0]

_tls = threading.local()
LOG_FN = None


def _log(msg):
    try:
        if LOG_FN:
            LOG_FN(msg)
        else:
            print("[cancel] " + msg, flush=True)
    except Exception:
        pass


def set_current(rec):
    _tls.rec = rec


def current():
    return getattr(_tls, "rec", None)


def _new_rid():
    with _LOCK:
        _SEQ[0] += 1
        return "req_%d_%d" % (int(time.time() * 1000), _SEQ[0])


def _purge_pending_locked():
    now = time.time()
    for k in [k for k, exp in _PENDING.items() if exp < now]:
        _PENDING.pop(k, None)


def _keys(rec):
    ks = []
    if rec.get("request_id"):
        ks.append("rid:" + str(rec["request_id"]))
    if rec.get("job_id"):
        ks.append("job:" + str(rec["job_id"]))
    if rec.get("assistant_id"):
        ks.append("aid:" + str(rec["assistant_id"]))
    return ks


def register(kind, request_id=None, ui=False, chat_id=None, assistant_id=None, job_id=None,
             client_sock=None, watch_disconnect=False, model=None):
    rec = {
        "rid": _new_rid(),
        "kind": kind,
        "request_id": request_id or None,
        "ui": bool(ui),
        "chat_id": chat_id,
        "assistant_id": assistant_id,
        "job_id": job_id,
        "conn": None,
        "procs": [],
        "kill_hooks": [],
        "cancelled": threading.Event(),
        "done": False,
        "reason": None,
        "client_sock": client_sock,
        "watch_disconnect": bool(watch_disconnect) and not ui,
        "created": time.time(),
        "model": model,
        "state": "processing",
    }
    pending_hit = False
    with _LOCK:
        _purge_pending_locked()
        _ACTIVE[rec["rid"]] = rec
        for k in _keys(rec):
            if k in _PENDING:
                pending_hit = True
                _PENDING.pop(k, None)
    if pending_hit:
        cancel_record(rec, "explicit cancel (arrived early)")
    if rec["watch_disconnect"] and client_sock is not None:
        threading.Thread(target=_watch, args=(rec,), daemon=True).start()
    return rec


def set_state(rec, state):
    if rec is None:
        return
    with _LOCK:
        rec["state"] = state


def set_model(rec, model):
    if rec is None or not model:
        return
    with _LOCK:
        rec["model"] = model


def find_by_job(job_id):
    if not job_id:
        return []
    with _LOCK:
        return [r for r in _ACTIVE.values() if not r["done"] and str(r.get("job_id") or "") == str(job_id)]


def unregister_job(job_id):
    for r in find_by_job(job_id):
        unregister(r)


def bind_job(rec, job_id):
    if not rec or not job_id:
        return
    hit = False
    with _LOCK:
        rec["job_id"] = job_id
        _purge_pending_locked()
        if ("job:" + str(job_id)) in _PENDING:
            hit = True
            _PENDING.pop("job:" + str(job_id), None)
    if hit:
        cancel_record(rec, "explicit cancel (arrived early)")


def bind_conn(rec, conn):
    """Attach upstream connection. Returns False if already cancelled (caller should abort)."""
    if rec is None:
        return True
    with _LOCK:
        rec["conn"] = conn
        cancelled = rec["cancelled"].is_set()
    return not cancelled


def bind_proc(rec, proc):
    """Attach subprocess. Kills it right away if the request was already cancelled."""
    if rec is None or proc is None:
        return
    with _LOCK:
        rec["procs"].append(proc)
        cancelled = rec["cancelled"].is_set()
    if cancelled:
        kill_proc(proc)


def add_kill_hook(rec, fn):
    if rec is None:
        return
    with _LOCK:
        rec["kill_hooks"].append(fn)
        cancelled = rec["cancelled"].is_set()
    if cancelled:
        try:
            fn()
        except Exception:
            pass


def is_cancelled(rec):
    return bool(rec is not None and rec["cancelled"].is_set())


def unregister(rec):
    if rec is None:
        return
    with _LOCK:
        rec["done"] = True
        rec["conn"] = None
        rec["procs"] = []
        _ACTIVE.pop(rec["rid"], None)


def abort_conn(conn):
    if conn is None:
        return
    sock = getattr(conn, "sock", None)
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass
    try:
        conn.close()
    except Exception:
        pass


def kill_proc(proc, grace=2.0):
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        pass
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        try:
            if proc.poll() is not None:
                return
        except Exception:
            return
        time.sleep(0.05)
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def cancel_record(rec, reason="cancelled"):
    if rec is None:
        return False
    with _LOCK:
        if rec["done"]:
            return False
        already = rec["cancelled"].is_set()
        rec["cancelled"].set()
        if not already:
            rec["reason"] = reason
        conn = rec["conn"]
        procs = list(rec["procs"])
        hooks = list(rec["kill_hooks"])
    if already:
        return True
    _log("Cancelling %s request %s (job=%s): %s" % (rec["kind"], rec.get("request_id") or rec["rid"], rec.get("job_id"), reason))
    if conn is not None:
        abort_conn(conn)
    for p in procs:
        # kill in background so the HTTP cancel response is not delayed by the grace period
        threading.Thread(target=kill_proc, args=(p,), daemon=True).start()
    for fn in hooks:
        try:
            fn()
        except Exception:
            pass
    return True


def _client_disconnected(sock):
    try:
        r, _, x = select.select([sock], [], [sock], 0)
    except (OSError, ValueError):
        return True
    if x:
        return True
    if not r:
        return False
    try:
        data = sock.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
    except (BlockingIOError, InterruptedError):
        return False
    except OSError:
        return True
    if data == b"":
        return True
    # Unexpected extra bytes (pipelined request). Not a disconnect.
    return False


def _watch(rec):
    sock = rec["client_sock"]
    while True:
        with _LOCK:
            if rec["done"] or rec["cancelled"].is_set():
                return
        if _client_disconnected(sock):
            with _LOCK:
                if rec["done"]:
                    return
            cancel_record(rec, "client disconnected")
            return
        time.sleep(0.15)


def find(request_id=None, job_id=None, assistant_id=None, chat_id=None):
    out = []
    with _LOCK:
        for rec in _ACTIVE.values():
            if rec["done"]:
                continue
            if request_id and ((rec.get("request_id") and str(rec["request_id"]) == str(request_id))
                               or rec["rid"] == str(request_id)):
                out.append(rec)
            elif job_id and rec.get("job_id") and str(rec["job_id"]) == str(job_id):
                out.append(rec)
            elif assistant_id and rec.get("assistant_id") and str(rec["assistant_id"]) == str(assistant_id):
                out.append(rec)
    return out


def add_pending(*keys):
    with _LOCK:
        _purge_pending_locked()
        for k in keys:
            if k:
                _PENDING[k] = time.time() + _PENDING_TTL


def cancel(request_id=None, job_id=None, assistant_id=None, chat_id=None, reason="explicit cancel"):
    """Cancel matching active requests. Returns list of cancelled records.
    If nothing matches yet, remember the ids so a request that registers shortly after is cancelled."""
    recs = find(request_id=request_id, job_id=job_id, assistant_id=assistant_id)
    for rec in recs:
        cancel_record(rec, reason)
    if not recs:
        keys = []
        if request_id:
            keys.append("rid:" + str(request_id))
        if job_id:
            keys.append("job:" + str(job_id))
        if assistant_id:
            keys.append("aid:" + str(assistant_id))
        add_pending(*keys)
    return recs


def snapshot():
    with _LOCK:
        return [{k: r.get(k) for k in ("rid", "kind", "request_id", "job_id", "assistant_id", "ui", "model", "state", "created")}
                | {"cancelled": r["cancelled"].is_set()} for r in _ACTIVE.values() if not r["done"]]
