#!/usr/bin/env python3
# NX-AI throttled download worker.
#
# Usage: python3 nx_dl_worker.py <part_path> <url> <limit_bps>
#
# Continues <part_path> from its current size (HTTP Range), like curl -C -, and appends to it.
# When <limit_bps> > 0 the transfer is HARD capped: the bytes written in ANY one-second window
# never exceed limit_bps (small reads + a sliding one-second budget). limit_bps 0 = unlimited.
# The optional Hugging Face token is read from the NX_HF_TOKEN environment variable so it never
# appears in the process command line.
#
# Exit codes: 0 = finished, 2 = HTTP/network error, 3 = bad arguments.
import os
import sys
import time
import ssl
import urllib.request
import urllib.error
from collections import deque

WINDOW = 1.0
MAX_READ = 64 * 1024


def log(msg):
    try:
        sys.stderr.write("[nx_dl_worker %s] %s\n" % (time.strftime("%H:%M:%S"), msg))
        sys.stderr.flush()
    except Exception:
        pass


class WindowLimiter:
    """Sliding-window limiter: sum of bytes recorded in any WINDOW seconds <= limit."""

    def __init__(self, limit):
        self.limit = int(limit)
        self.hist = deque()  # (monotonic time, bytes)
        self.used = 0
        # small reads keep the pacing smooth; never larger than 1/8 of the per-second budget
        self.read_size = MAX_READ if self.limit <= 0 else max(4096, min(MAX_READ, self.limit // 8))

    def _expire(self, now):
        h = self.hist
        while h and now - h[0][0] >= WINDOW:
            self.used -= h.popleft()[1]

    def wait_for_budget(self):
        if self.limit <= 0:
            return self.read_size
        while True:
            now = time.monotonic()
            self._expire(now)
            avail = self.limit - self.used
            if avail >= min(self.read_size, self.limit):
                return min(self.read_size, avail)
            if avail > 0 and avail >= 4096:
                return avail
            # sleep until the oldest record leaves the window
            if self.hist:
                delay = WINDOW - (now - self.hist[0][0]) + 0.002
            else:
                delay = 0.01
            time.sleep(max(0.002, delay))

    def record(self, n):
        if self.limit <= 0 or n <= 0:
            return
        self.hist.append((time.monotonic(), n))
        self.used += n


def current_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def download_once(part, url, limiter, token):
    start = current_size(part)
    headers = {"User-Agent": "NX-AI-router/1.0", "Accept": "*/*", "Accept-Encoding": "identity"}
    if token and "huggingface.co" in url:
        headers["Authorization"] = "Bearer " + token
    if start > 0:
        headers["Range"] = "bytes=%d-" % start
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    try:
        resp = urllib.request.urlopen(req, timeout=30, context=ctx)
    except urllib.error.HTTPError as e:
        if e.code == 416 and start > 0:
            # Range not satisfiable: the file is already complete
            return True
        raise
    with resp:
        status = getattr(resp, "status", 200)
        if start > 0 and status != 206:
            # server ignored Range: restart the file from zero
            log("server ignored Range (HTTP %s); restarting from 0" % status)
            mode = "wb"
            done = 0
        else:
            mode = "ab" if start > 0 else "wb"
            done = start
        expected = None
        cr = resp.headers.get("Content-Range") or ""
        if "/" in cr and cr.rsplit("/", 1)[1].strip().isdigit():
            expected = int(cr.rsplit("/", 1)[1].strip())
        elif status == 200:
            cl = resp.headers.get("Content-Length")
            if cl and cl.strip().isdigit():
                expected = int(cl.strip())
        read = resp.read1 if hasattr(resp, "read1") else resp.read
        with open(part, mode) as f:
            while True:
                want = limiter.wait_for_budget()
                chunk = read(want)
                if not chunk:
                    break
                f.write(chunk)
                limiter.record(len(chunk))
                done += len(chunk)
            f.flush()
    if expected is not None and done < expected:
        raise IOError("connection closed at %d of %d bytes" % (done, expected))
    return True


def main():
    if len(sys.argv) < 3:
        log("usage: nx_dl_worker.py <part_path> <url> [limit_bps]")
        return 3
    part = sys.argv[1]
    url = sys.argv[2]
    try:
        limit = int(float(sys.argv[3])) if len(sys.argv) > 3 else 0
    except ValueError:
        limit = 0
    token = os.environ.get("NX_HF_TOKEN") or ""
    limiter = WindowLimiter(max(0, limit))
    attempts = 0
    while True:
        try:
            download_once(part, url, limiter, token)
            return 0
        except urllib.error.HTTPError as e:
            log("HTTP %s %s" % (e.code, e.reason))
            if 400 <= e.code < 500 and e.code not in (408, 429):
                return 2
            err = e
        except Exception as e:  # network hiccup: retry and resume from the .part size
            err = e
        attempts += 1
        if attempts > 8:
            log("giving up after %d attempts: %s" % (attempts, err))
            return 2
        log("retry %d after error: %s" % (attempts, err))
        time.sleep(min(10, 2 * attempts))


if __name__ == "__main__":
    sys.exit(main())
