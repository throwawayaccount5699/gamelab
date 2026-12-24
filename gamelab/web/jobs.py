"""Replay jobs for the stage browser: one queue, one worker thread, one child process at a time (WEB-1 step 8).

Why a child: see gamelab/web/replay_child.py. This module never imports lupa or the host.

States: queued, running, done, failed, timeout, cancelled. A job key is the sorted battle keys; the same team posted while
a job with that key is queued or running returns that job. A queue holds at most `limit` waiting jobs (`QueueFull`).
The child starts with `start_new_session=True`; on a timeout and on `stop()` its whole group is killed (`os.killpg` where
it exists, else `proc.kill`) and reaped (`wait` always). A child that exits non-zero, leaves no file or bad JSON gives
`failed` with the first 2,000 characters of its stderr. The rows of a pack that no pack folder matches are not played:
each is reported `other pack`.

`child_cmd(history_dir, out_path, keys)` and `pack_folder(pack_hash)` are injectable (tests use a fake child).
"""
import json
import logging
import os
import queue
import secrets
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

STATES = ("queued", "running", "done", "failed", "timeout", "cancelled")
ACTIVE = ("queued", "running")
KEEP_FINISHED = 50  # the last finished jobs kept for polling ...
MAX_AGE = 600  # ... and none finished more than this many seconds ago


class QueueFull(Exception):
    pass


def default_child_cmd(history_dir, out_path, keys):
    import sys
    return [sys.executable, "-m", "gamelab.web.replay_child", "--history", str(history_dir), "--out", str(out_path), *keys]


def default_pack_folder(work):
    """A function pack_hash -> folder of the pack in `work` (the main work folder) that is available and has that
    manifest hash, or None."""
    from gamelab import packs

    def find(pack_hash):
        for n in packs.names():
            f = packs.folder(n, work)
            if pack_hash and packs.available(f) and packs.manifest_hash(f) == pack_hash:
                return f
        return None
    return find


class JobRunner:
    def __init__(self, history_dir, pack_folder, child_cmd=default_child_cmd, timeout=300, limit=20, on_done=None,
                 cwd=None, keep=KEEP_FINISHED, max_age=MAX_AGE, clock=time.monotonic):
        self.history_dir, self.pack_folder, self.child_cmd = Path(history_dir), pack_folder, child_cmd
        self.timeout, self.limit, self.on_done, self.cwd = timeout, limit, on_done, cwd
        self.keep, self.max_age, self.clock = keep, max_age, clock
        self._lock = threading.Lock()
        self._jobs = {}
        self._queue = queue.Queue()
        self._stopping = False
        self._proc = None
        self._thread = None

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="replay-jobs", daemon=True)
            self._thread.start()
        return self

    # ---- public
    def submit(self, rows, meta=None):
        """Queue the battles of `rows` (dicts with battle_key, seed, pack_hash); returns the job dict. The job already
        queued or running for the same keys is returned instead. QueueFull when `limit` jobs wait."""
        keys = tuple(sorted(r["battle_key"] for r in rows))
        with self._lock:
            for j in self._jobs.values():
                if j["keys"] == keys and j["state"] in ACTIVE:
                    return dict(j)
            if self._stopping:
                raise QueueFull("the server is stopping")
            if self._queue.qsize() >= self.limit:
                raise QueueFull(f"{self.limit} replay jobs are waiting")
            self._prune()
            job = {"id": secrets.token_hex(6), "keys": keys, "state": "queued", "meta": meta or {}, "rows": [dict(r) for r in rows],
                   "result": None, "error": None}
            self._jobs[job["id"]] = job
            self._queue.put(job["id"])
            return dict(job)

    def get(self, job_id):
        with self._lock:
            j = self._jobs.get(job_id)
            return None if j is None else dict(j)

    def stop(self):
        """Cancel the queue, kill and reap the running child, end the worker."""
        with self._lock:
            self._stopping = True
            for j in self._jobs.values():
                if j["state"] == "queued":
                    j["state"] = "cancelled"
            proc = self._proc
        self._queue.put(None)
        if proc is not None:
            self._kill(proc)
        if self._thread is not None:
            self._thread.join(timeout=30)

    # ---- worker
    def _set(self, job_id, **kw):
        if kw.get("error"):  # the full text (a child's stderr, paths) goes to the server's log only; the page gets a sentence
            logging.getLogger("gamelab.web.jobs").error("job %s %s: %s", job_id, kw.get("state", ""), kw["error"])
        with self._lock:
            self._jobs[job_id].update(kw)
            if kw.get("state") not in (None, "queued", "running"):
                self._jobs[job_id]["finished"] = self.clock()
                self._prune()

    def _prune(self):
        """Drop finished jobs older than `max_age` and all but the newest `keep` finished ones (call under the lock)."""
        now = self.clock()
        done = sorted((j["finished"], i) for i, j in self._jobs.items() if "finished" in j)
        for n, (t, i) in enumerate(done):
            if now - t > self.max_age or len(done) - n > self.keep:
                del self._jobs[i]

    def _loop(self):
        while True:
            job_id = self._queue.get()
            if job_id is None:
                return
            with self._lock:
                job = self._jobs[job_id]
                if job["state"] != "queued":
                    continue
                job["state"] = "running"
            try:
                self._run(job)
            except Exception as e:  # a bug here must not kill the worker
                self._set(job_id, state="failed", error=f"{type(e).__name__}: {e}"[:2000])
            finished = self.get(job_id)
            if self.on_done is not None and finished is not None and finished["state"] == "done":
                try:
                    self.on_done(finished)
                except Exception as e:
                    self._set(job_id, error=f"recording the outcome failed: {type(e).__name__}: {e}"[:2000])

    @staticmethod
    def _kill(proc):
        try:
            if hasattr(os, "killpg"):
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except (ProcessLookupError, PermissionError):
            pass
        proc.wait()

    def _run(self, job):
        battles, by_pack, engine, pack = [], {}, None, None
        for r in job["rows"]:
            by_pack.setdefault(r["pack_hash"], []).append(r)
        with tempfile.TemporaryDirectory(prefix="web-replay-") as tmp:
            for n, (ph, rows) in enumerate(sorted(by_pack.items(), key=lambda kv: str(kv[0]))):
                folder = self.pack_folder(ph)
                if folder is None:
                    battles += [{"key": r["battle_key"], "seed": r["seed"], "kind": "other pack", "stored": _stored(r),
                                 "new": None, "detail": "no pack folder matches this battle's pack"} for r in rows]
                    continue
                out = Path(tmp) / f"out{n}.json"
                err = Path(tmp) / f"err{n}.txt"
                with open(err, "wb") as ef:
                    proc = subprocess.Popen(self.child_cmd(self.history_dir, out, sorted(r["battle_key"] for r in rows)),
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=ef,
                                            env=dict(os.environ, GAMELAB_WORK_DIR=str(folder)), cwd=self.cwd,
                                            start_new_session=True)
                    with self._lock:
                        self._proc = proc
                        stopping = self._stopping
                    if stopping:
                        self._kill(proc)
                    try:
                        proc.wait(timeout=self.timeout)
                    except subprocess.TimeoutExpired:
                        self._kill(proc)
                        with self._lock:
                            if self._proc is proc:
                                self._proc = None
                        self._set(job["id"], state="cancelled" if self._stopping else "timeout",
                                  error=None if self._stopping else f"the replay took more than {self.timeout} s")
                        return
                    finally:
                        with self._lock:
                            self._proc = None
                if self._stopping:
                    self._set(job["id"], state="cancelled")
                    return
                text = err.read_text(encoding="utf-8", errors="replace")[:2000]
                if proc.returncode != 0:
                    self._set(job["id"], state="failed", error=f"exit {proc.returncode}: {text}"[:2000])
                    return
                try:
                    doc = json.loads(out.read_text(encoding="utf-8"))
                    got = doc["battles"]
                    if not isinstance(got, list):
                        raise TypeError("battles")
                except (OSError, ValueError, KeyError, TypeError) as e:
                    self._set(job["id"], state="failed", error=f"no usable result file ({type(e).__name__}): {text}"[:2000])
                    return
                engine, pack = doc.get("engine_digest"), doc.get("pack_hash") or ph
                for b in got:  # each outcome keeps the pack and engine of the child that played it
                    b.setdefault("pack_hash", pack)
                    b.setdefault("engine_digest", engine)
                battles += got
        battles.sort(key=lambda b: (str(b.get("seed")), b.get("key") or ""))
        self._set(job["id"], state="done", result={"engine_digest": engine, "pack_hash": pack, "battles": battles})


def _stored(r):
    return {"result": r.get("result"), "damage": r.get("damage"), "battle_secs": r.get("battle_secs")}
