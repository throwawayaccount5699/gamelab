"""gamelab.web.jobs, replay_child and the replay routes with a fake child command (invented ids). The real child runs
the engine and is checked by hand against tools.recheck (WEB-1 step 8)."""
import fcntl
import http.client
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

from gamelab.web import jobs, pages, replay_child, server, store
from gamelab.web.jobs import JobRunner, QueueFull
from tests import test_web_server as _ws
from tools import web

ENG, PACK = "e" * 16, "p"
OK = ("import json, os, sys; a = sys.argv; out = a[a.index('--out') + 1]; keys = a[a.index('--out') + 2:]; "
      "json.dump({'engine_digest': 'e' * 16, 'pack_hash': 'p', 'battles': [{'key': k, 'seed': i, "
      "'kind': 'same', 'stored': {'result': 1, 'damage': 5, 'battle_secs': 3}, 'new': {'result': 1, 'damage': 5, "
      "'battle_secs': 3}, 'detail': os.environ['GAMELAB_WORK_DIR']} for i, k in enumerate(keys)]}, open(out, 'w'))")
HOLD = ("import fcntl, os, sys, time; f = open(os.environ['LOCK'], 'w'); fcntl.flock(f, fcntl.LOCK_EX); "
        "f.write(str(os.getpid())); f.flush(); time.sleep(60)")


def cmd(code):
    def make(history, out, keys):
        return [sys.executable, "-c", code, "--history", str(history), "--out", str(out), *keys]
    return make


def rows(*keys, pack=PACK):
    return [{"battle_key": k, "seed": i, "pack_hash": pack, "result": 1, "damage": 1, "battle_secs": 1}
            for i, k in enumerate(keys)]


def wait_state(runner, job_id, states=("done", "failed", "timeout", "cancelled"), within=30):
    end = time.monotonic() + within
    while time.monotonic() < end:
        j = runner.get(job_id)
        if j["state"] in states:
            return j
        time.sleep(0.05)
    raise AssertionError(f"job still {runner.get(job_id)['state']}")


def lock_free(path, within=10):
    with open(path, encoding="utf-8") as f:
        end = time.monotonic() + within
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                if time.monotonic() >= end:
                    return False
                time.sleep(0.05)


class Runner(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.lock = os.path.join(self.tmp, "child.lock")
        Path(self.lock).write_text("", encoding="utf-8")
        os.environ["LOCK"] = self.lock
        self.addCleanup(os.environ.pop, "LOCK", None)

    def runner(self, code=OK, **kw):
        kw.setdefault("timeout", 30)
        r = JobRunner(self.tmp, lambda ph: Path(self.tmp) / "pack" if ph == PACK else None, cmd(code), **kw).start()
        self.addCleanup(r.stop)
        return r

    def test_a_job_runs_in_the_pack_folder_and_finishes(self):
        r = self.runner()
        j = wait_state(r, r.submit(rows("k1", "k2"))["id"])
        self.assertEqual(j["state"], "done")
        self.assertEqual({b["detail"] for b in j["result"]["battles"]}, {str(Path(self.tmp) / "pack")})  # GAMELAB_WORK_DIR
        self.assertEqual([b["key"] for b in j["result"]["battles"]], ["k1", "k2"])

    def test_same_team_while_queued_or_running_is_the_same_job(self):
        r = self.runner(HOLD)
        a = r.submit(rows("k1", "k2"))
        b = r.submit(list(reversed(rows("k1", "k2"))))
        self.assertEqual(a["id"], b["id"])
        wait_state(r, a["id"], ("running",))
        self.assertEqual(r.submit(rows("k1", "k2"))["id"], a["id"])
        self.assertNotEqual(r.submit(rows("k3"))["id"], a["id"])

    def test_queue_full(self):
        r = self.runner(HOLD, limit=1)
        first = r.submit(rows("a"))
        wait_state(r, first["id"], ("running",))
        r.submit(rows("b"))
        with self.assertRaises(QueueFull):
            r.submit(rows("c"))

    def test_rows_of_an_unknown_pack_are_other_pack_and_nothing_starts(self):
        r = self.runner("raise SystemExit(9)")
        j = wait_state(r, r.submit(rows("k1", pack="zz"))["id"])
        self.assertEqual(j["state"], "done")
        self.assertEqual([(b["kind"], b["new"]) for b in j["result"]["battles"]], [("other pack", None)])

    def test_a_child_that_fails_is_failed_with_its_stderr(self):
        r = self.runner("import sys; sys.stderr.write('x' * 5000); raise SystemExit(3)")
        j = wait_state(r, r.submit(rows("k1"))["id"])
        self.assertEqual(j["state"], "failed")
        self.assertTrue(j["error"].startswith("exit 3: xxx"))
        self.assertEqual(len(j["error"]), 2000)

    def test_no_file_and_bad_json_are_failed(self):
        for code in ("pass", "import sys; open(sys.argv[sys.argv.index('--out') + 1], 'w').write('{not json')",
                     "import sys; open(sys.argv[sys.argv.index('--out') + 1], 'w').write('{\"battles\": 3}')"):
            r = self.runner(code)
            j = wait_state(r, r.submit(rows("k1"))["id"])
            self.assertEqual(j["state"], "failed", code)
            self.assertIn("no usable result file", j["error"])

    def test_a_timeout_kills_the_child(self):
        r = self.runner(HOLD, timeout=1)
        j = wait_state(r, r.submit(rows("k1"))["id"])
        self.assertEqual(j["state"], "timeout")
        self.assertTrue(lock_free(self.lock), "the child still holds its lock after the timeout")

    def test_stopping_the_runner_during_a_job_leaves_no_child(self):
        r = self.runner(HOLD)
        a = r.submit(rows("k1"))
        queued = r.submit(rows("k2"))
        wait_state(r, a["id"], ("running",))
        end = time.monotonic() + 10  # the child has the lock once it wrote its pid
        while not Path(self.lock).read_text(encoding="utf-8") and time.monotonic() < end:
            time.sleep(0.05)
        r.stop()
        self.assertTrue(lock_free(self.lock), "the child still holds its lock after stop()")
        self.assertEqual(r.get(a["id"])["state"], "cancelled")
        self.assertEqual(r.get(queued["id"])["state"], "cancelled")
        with self.assertRaises(QueueFull):
            r.submit(rows("k9"))

    def test_finished_jobs_are_pruned_by_count_and_by_age(self):
        clock = [0.0]
        r = self.runner(keep=2, max_age=100, clock=lambda: clock[0])
        ids = []
        for k in "abcd":
            clock[0] += 1.0  # distinct finish times, so "newest" is well defined
            ids.append(r.submit(rows(k))["id"])
            wait_state(r, ids[-1])
        self.assertEqual([r.get(i) is not None for i in ids], [False, False, True, True])  # the last 2 kept
        clock[0] = 110.0  # older than max_age: dropped when the next job is queued
        new = r.submit(rows("e"))["id"]
        wait_state(r, new)
        self.assertEqual([r.get(i) is not None for i in ids], [False] * 4)
        self.assertEqual(r.get(new)["state"], "done")

    def test_each_outcome_keeps_the_pack_of_its_own_child(self):
        os.makedirs(Path(self.tmp) / "p", exist_ok=True)
        os.makedirs(Path(self.tmp) / "q", exist_ok=True)
        code = OK.replace("'pack_hash': 'p'", "'pack_hash': os.path.basename(os.environ['GAMELAB_WORK_DIR'])")
        r = JobRunner(self.tmp, lambda ph: Path(self.tmp) / ph if ph in ("p", "q") else None, cmd(code), timeout=30).start()
        self.addCleanup(r.stop)
        mixed = rows("k1", "k2", pack="p") + rows("k3", pack="q")
        j = wait_state(r, r.submit(mixed)["id"])
        self.assertEqual({b["key"]: b["pack_hash"] for b in j["result"]["battles"]}, {"k1": "p", "k2": "p", "k3": "q"})
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            self.assertEqual(server.record_outcome(db, j["result"], "t"), 3)
            self.assertEqual(dict(db.execute("SELECT battle_key, pack_hash FROM replays")), {"k1": "p", "k2": "p", "k3": "q"})
            db.close()

    def test_on_done_gets_the_finished_job(self):
        seen = []
        r = self.runner(on_done=seen.append)
        wait_state(r, r.submit(rows("k1"))["id"])
        time.sleep(0.2)
        self.assertEqual([j["state"] for j in seen], ["done"])


class Child(unittest.TestCase):
    """replay_child.play with a fake `replay`."""
    COLS = ("battle_key", "input_hash", "pack_hash", "result", "damage", "battle_secs", "error", "data_blob", "team_blob",
            "ults", "seed")

    def db(self, *rows):
        db = sqlite3.connect(":memory:")
        db.execute(f"CREATE TABLE battles ({', '.join(self.COLS)})")
        db.executemany(f"INSERT INTO battles VALUES ({','.join('?' * len(self.COLS))})", rows)
        return db

    def row(self, key, pack="p", seed=7):
        return (key, "h", pack, 1, 10, 3, None, "d", "t", "u", seed)

    def test_every_verdict_is_reported_and_unplayed_rows_are_labelled(self):
        db = self.db(*[self.row(k) for k in "abcdefgh"], self.row("z", pack="other"))
        kinds = {"a": "same", "b": "differ", "c": "same error", "d": "other error", "e": "hash differs",
                 "f": "not rebuilt", "g": "not logged", "h": "raises"}

        def fake(store, rows):
            self.assertEqual(sorted(r["battle_key"] for r in rows), sorted(kinds))  # the other pack's row is not played
            return [(r, kinds[r["battle_key"]], "why" if kinds[r["battle_key"]] != "same" else None,
                     {"result": 0, "damage": 99, "battle_secs": 4}) for r in rows]
        got = {b["key"]: b for b in replay_child.play(db, sorted(kinds) + ["z", "missing"], "p", replay=fake)}
        self.assertEqual({k: v["kind"] for k, v in got.items()},
                         {"a": "same", "b": "differ", "c": "same", "d": "raises", "e": "hash differs",
                          "f": "not rebuilt", "g": "not logged", "h": "raises", "z": "other pack", "missing": "no such battle"})
        self.assertEqual(got["b"]["new"], {"result": 0, "damage": 99, "battle_secs": 4})
        self.assertEqual(got["b"]["stored"], {"result": 1, "damage": 10, "battle_secs": 3})
        self.assertEqual(got["z"]["new"], None)


class Api(_ws.Matched):
    """The replay routes on the synthetic cache with a fake child."""

    def setUp(self):
        super().setUp()
        self.lockdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.lockdir.cleanup)

    def serve(self, code=OK, **kw):
        self.start()
        pack_dir = Path(self.lockdir.name) / "pack"

        self.runner = JobRunner(self.hist, lambda ph: pack_dir if ph == PACK else None, cmd(code), timeout=30,
                                on_done=web.make_record(self.app, self.site_dir), **kw).start()
        self.addCleanup(self.runner.stop)
        self.app.jobs = self.runner

    def post(self, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
        h = {"Host": f"127.0.0.1:{self.port}", "Content-Length": str(len(data)), "Content-Type": "application/json",
             **(headers or {})}
        c.putrequest("POST", path, skip_host=True)
        for k, v in h.items():
            c.putheader(k, v)
        c.endheaders(data)
        r = c.getresponse()
        out = r.read()
        c.close()
        return r.status, json.loads(out) if r.getheader("Content-Type", "").startswith("application/json") else out

    def job(self, job_id, within=30):
        end = time.monotonic() + within
        while time.monotonic() < end:
            status, doc = self.get(f"/api/job/{job_id}")[0], json.loads(self.get(f"/api/job/{job_id}")[2])
            if doc["state"] not in ("queued", "running"):
                return doc
            time.sleep(0.05)
        raise AssertionError("job did not finish")

    def test_post_then_poll_reaches_done_with_one_battle_per_seed_and_the_now_figure(self):
        self.serve()
        self.assertIsNone(self.app.site.stage(1)["best"]["now"])
        status, doc = self.post("/api/stage/1/replay")
        self.assertEqual(status, 200)
        done = self.job(doc["job"])
        self.assertEqual(done["state"], "done")
        self.assertEqual(len(done["battles"]), 2)  # the seeds 7 and 8
        self.assertEqual({b["kind"] for b in done["battles"]}, {"same"})
        end = time.monotonic() + 10  # `on_done` records the outcome just after the job turns done
        while self.app.site.stage(1)["best"]["now"] is None and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(self.app.site.stage(1)["best"]["now"], {"wins": 2, "source": "replays"})
        self.assertIn("2 of 2 seeds won (replays)", self.get("/stage/1")[2])

    def test_body_with_file_and_rank_picks_that_team(self):
        self.serve()
        self.assertEqual(self.post("/api/stage/1/replay", {"file": "a.json", "rank": 1})[0], 200)
        self.assertEqual(self.post("/api/stage/1/replay", {"file": "a.json", "rank": 5})[0], 409)
        self.assertEqual(self.post("/api/stage/1/replay", {"file": "no.json"})[0], 409)

    def test_body_with_the_team_token_picks_that_team(self):
        self.serve()
        self.assertEqual(self.post("/api/stage/1/replay", {"team": pages.team_token("a.json", 1)})[0], 200)
        self.assertEqual(self.post("/api/stage/1/replay", {"team": "zzz"})[0], 409)

    def test_the_same_team_twice_is_one_job(self):
        self.serve(HOLD)
        os.environ["LOCK"] = os.path.join(self.lockdir.name, "l")
        Path(os.environ["LOCK"]).write_text("", encoding="utf-8")
        self.addCleanup(os.environ.pop, "LOCK", None)
        a, b = self.post("/api/stage/1/replay")[1], self.post("/api/stage/1/replay")[1]
        self.assertEqual(a["job"], b["job"])

    def test_404_and_409(self):
        self.serve()
        self.assertEqual(self.post("/api/stage/999/replay")[0], 404)
        self.assertEqual(self.post("/api/stage/101/replay")[0], 409)  # a cache stage with no saved result
        self.assertIn("no winning team", self.post("/api/stage/101/replay")[1]["error"])
        self.assertEqual(self.get("/api/job/abc")[0], 404)
        self.assertEqual(self.get("/api/job/" + "0" * 12)[0], 404)

    def test_409_when_the_match_is_not_replayable(self):
        self.serve()
        rank, placed = self.win(team=(1, 2, 3, 4, 6), wins=1)
        self.result("b.json", [rank], [placed], stage="2")
        self.db.execute("INSERT INTO stages VALUES (2, 7, 3, 2, 'regular AFK', 'left', 'ASSUMED', 1002, 4, 55)")
        self.db.commit()
        status, doc = self.post("/api/stage/2/replay")
        self.assertEqual(status, 409)
        self.assertIn("history store", doc["error"])

    def test_403_for_a_foreign_origin_or_host(self):
        self.serve()
        self.assertEqual(self.post("/api/stage/1/replay", headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.post("/api/stage/1/replay", headers={"Origin": f"http://127.0.0.1:{self.port + 1}"})[0], 403)
        self.assertEqual(self.post("/api/stage/1/replay", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.post("/api/stage/1/replay", headers={"Origin": f"http://127.0.0.1:{self.port}"})[0], 200)

    def test_429_when_the_queue_is_full(self):
        self.serve()

        class Full:
            def submit(self, rows, meta=None):
                raise QueueFull("20 replay jobs are waiting")
        self.app.jobs = Full()
        status, doc = self.post("/api/stage/1/replay")
        self.assertEqual((status, doc["error"]), (429, "20 replay jobs are waiting"))

    def test_a_negative_content_length_is_400(self):
        self.serve()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest("POST", "/api/stage/1/replay", skip_host=True)
        for k, v in (("Host", f"127.0.0.1:{self.port}"), ("Content-Type", "application/json"), ("Content-Length", "-1")):
            c.putheader(k, v)
        c.endheaders()
        self.assertEqual(c.getresponse().status, 400)
        c.close()

    def test_a_post_needs_content_type_json(self):
        self.serve()
        for headers in ({"Content-Type": "text/plain"}, {"Content-Type": "application/x-www-form-urlencoded"}):
            self.assertEqual(self.post("/api/stage/1/replay", raw=b"{}", headers=headers)[0], 415, headers)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)  # no Content-Type at all
        c.putrequest("POST", "/api/stage/1/replay", skip_host=True)
        c.putheader("Host", f"127.0.0.1:{self.port}")
        c.putheader("Content-Length", "0")
        c.endheaders()
        self.assertEqual(c.getresponse().status, 415)
        c.close()
        self.assertEqual(self.post("/api/stage/1/replay", headers={"Content-Type": "application/json; charset=utf-8"})[0], 200)
        self.assertIn('"Content-Type": "application/json"', (Path(web.__file__).parent.parent / "gamelab" / "web" / "static" / "site.js").read_text(encoding="utf-8"))

    def test_bad_bodies_and_other_methods(self):
        self.serve()
        self.assertEqual(self.post("/api/stage/1/replay", raw=b"{nope")[0], 400)
        self.assertEqual(self.post("/api/stage/1/replay", raw=b"[1]")[0], 400)
        self.assertEqual(self.post("/api/stage/1/replay", raw=b"x" * 5000)[0], 413)
        self.assertEqual(self.post("/")[0], 405)
        self.assertEqual(self.post("/api/stage/1/other")[0], 405)

    def test_a_failed_child_is_shown_failed(self):
        self.serve("import sys; sys.stderr.write('boom'); raise SystemExit(2)")
        with self.assertLogs("gamelab.web.jobs", level="ERROR") as log:
            doc = self.job(self.post("/api/stage/1/replay")[1]["job"])
        self.assertEqual(doc["state"], "failed")
        self.assertEqual(doc["error"], "The test battles could not be run again.")  # one plain sentence on the page
        self.assertNotIn("boom", json.dumps(doc))
        self.assertIn("boom", "\n".join(log.output))  # the full text is in the server's log
        self.assertIsNone(self.app.site.stage(1)["best"]["now"])  # nothing recorded

    def test_the_page_has_the_button_and_the_script_when_replayable(self):
        self.serve()
        body = self.get("/stage/1")[2]
        self.assertIn('id="replay"', body)
        self.assertIn('data-team="' + pages.team_token("a.json", 1) + '"', body)
        self.assertIn('<script src="/static/site.js" defer></script>', body)
        self.assertEqual(self.get("/static/site.js")[0], 200)
        self.assertNotIn('id="replay"', self.get("/stage/101")[2])

    def test_record_outcome_writes_only_replayed_battles(self):
        self.serve()
        res = {"engine_digest": ENG, "pack_hash": PACK, "battles": [
            {"key": "a", "kind": "same", "new": {"result": 1, "damage": 2, "battle_secs": 3}},
            {"key": "b", "kind": "raises", "new": None}, {"key": "c", "kind": "other pack", "new": None}]}
        self.assertEqual(server.record_outcome(self.db, res, "t"), 1)
        self.assertEqual(self.db.execute("SELECT * FROM replays").fetchall(), [("a", ENG, PACK, "same", 1, 2.0, 3.0, "t")])


for _n in dir(_ws.Matched):  # Api inherits Matched's tests: run only its own
    if _n.startswith("test") and _n not in vars(Api):
        setattr(Api, _n, None)
del _n

if __name__ == "__main__":
    unittest.main()
