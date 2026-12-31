"""scripts/site_restart.py: move the site to `origin/main` and restart it (ENV-4), with every outside effect faked.

No test here starts a process or runs git, and only the one of the real `can_bind` opens a socket: `Fake` stands in for the script's `Outside` object, and
the checkout and the work folder are empty temporary folders.
"""
import io
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import site_restart  # noqa: E402

OLD, NEW, NEWER = "a" * 40, "b" * 40, "c" * 40
SERVE_CMD = "/x/.venv/bin/python -m tools.web serve --port 8765"
NAME = "mac-of-nobody.tail0000.ts.net"  # made up
OLD_PID, NEW_PID = 111, 222


class Fake:
    """The outside world: one site worktree, the processes on the port, a Tailscale CLI, a clock."""

    def __init__(self, head=NEW, origin=NEW, listening=(), commands=None):
        self.head, self.origin = head, origin
        self.listening = list(listening)
        self.commands = dict(commands or {p: SERVE_CMD for p in self.listening})
        self.living = set(self.listening)
        self.branch = None          # a branch name when the worktree is not detached
        self.dirty = ""             # `git status --porcelain` output
        self.fetch_code = 0
        self.origin_moves_to = None  # another session's fetch: `origin/main` after it was read once
        self.checkout_code = 0
        self.lock_changed = False   # uv.lock or pyproject.toml differ between the two commits
        self.sync_code = 0
        self.build_codes = [0]      # what each run of scripts/webui_build.py exits with; the last one stays
        self.install_code = 0
        self.tailscale = (127, "tailscale is not installed")
        self.stubborn = False       # the old process ignores SIGTERM
        self.child_lives = True
        self.health = 200           # what GET answers once the child runs
        self.old_health = 200       # what GET answers before any spawn
        self.log_text = "serving http://127.0.0.1:8765/\n"
        self.held = 0               # how often the port cannot be bound yet
        self.asked = []             # the ports asked for
        self.t = 1_700_000_000.0
        self.calls, self.terms, self.spawns, self.gets, self.slept = [], [], [], [], []

    # --- the injected methods -------------------------------------------------------------------------------
    def run(self, argv, cwd=None):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if argv[:2] == ["git", "fetch"]:
            return self.fetch_code, "" if not self.fetch_code else "fatal: unable to access the remote"
        if argv[:2] == ["git", "symbolic-ref"]:
            return (0, f"refs/heads/{self.branch}\n") if self.branch else (1, "")
        if argv[:2] == ["git", "status"]:
            return 0, self.dirty
        if argv[:2] == ["git", "rev-parse"]:
            if argv[2] != "origin/main":
                return 0, self.head + "\n"
            read, self.origin = self.origin, self.origin_moves_to or self.origin
            return 0, read + "\n"
        if argv[:2] == ["git", "diff"]:
            return (1 if self.lock_changed else 0), ""
        if argv[:2] == ["git", "checkout"]:
            if self.checkout_code:
                return self.checkout_code, "fatal: reference is not a tree"
            self.head = self.origin if argv[-1] == "origin/main" else argv[-1]  # a name is resolved at this moment
            return 0, ""
        if argv[:2] == ["uv", "sync"]:
            return self.sync_code, "" if not self.sync_code else "error: the lockfile needs to be updated"
        if argv[1:2] == ["scripts/webui_build.py"]:
            if argv[2:] == ["--install"]:
                return self.install_code, "" if not self.install_code else "npm error"
            code = self.build_codes.pop(0) if len(self.build_codes) > 1 else self.build_codes[0]
            return code, "" if not code else "webui: the build says why"
        if argv[0] == "lsof":
            return (0, "".join(f"p{p}\nf5\n" for p in self.listening)) if self.listening else (1, "")
        if argv[0] == "ps":
            return 0, self.commands.get(int(argv[-1]), "") + "\n"
        if argv[1:] == ["status", "--json"]:
            return self.tailscale
        raise AssertionError(f"unexpected command {argv}")

    def spawn(self, argv, cwd, env, log):
        self.spawns.append({"argv": [str(a) for a in argv], "cwd": Path(cwd), "env": dict(env), "log": Path(log)})
        Path(log).write_text(self.log_text, encoding="utf-8")
        if self.child_lives:
            self.living.add(NEW_PID)
            self.listening = [NEW_PID]
            self.commands[NEW_PID] = SERVE_CMD
        return NEW_PID

    def alive(self, pid):
        return pid in self.living

    def term(self, pid):
        self.terms.append(pid)
        if not self.stubborn:
            self.living.discard(pid)
            self.listening = [p for p in self.listening if p != pid]

    def get(self, url):
        self.gets.append(url)
        return self.health if self.spawns else self.old_health

    def can_bind(self, port):
        self.asked.append(port)
        self.held -= 1
        return self.held < 0

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds

    def now(self):
        return self.t

    # --- what the tests ask -----------------------------------------------------------------------------------
    def ran(self, *head):
        return [c for c in self.calls if c[:len(head)] == list(head)]


class SiteRestartTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.main, self.work = root / "checkout", root / "work"
        self.tree = self.main / ".claude" / "worktrees" / "site"
        (self.tree / ".venv" / "bin").mkdir(parents=True)
        (self.tree / ".venv" / "bin" / "python").write_text("", encoding="utf-8")
        self.web = self.work / "web"
        self.web.mkdir(parents=True)
        self.state = self.web / "serve-site.json"

    def go(self, fake, env=None, **kw):
        out = io.StringIO()
        code = site_restart.restart(ops=fake, main=self.main, work=self.work, env=env or {}, out=out, **kw)
        return code, out.getvalue()

    def write_state(self, pid=OLD_PID, sha=NEW):
        self.state.write_text(json.dumps({"pid": pid, "sha": sha, "port": 8765, "started": "x"}), encoding="utf-8")

    def assert_untouched(self, fake):
        self.assertEqual(fake.terms, [])
        self.assertEqual(fake.spawns, [])
        self.assertEqual(fake.ran("git", "checkout"), [])
        self.assertEqual(fake.ran("uv"), [])

    # --- nothing running ----------------------------------------------------------------------------------------
    def test_nothing_running_starts_and_prints_three_lines(self):
        fake = Fake(head=OLD, origin=NEW)
        code, text = self.go(fake)
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines(), [f"site worktree: {OLD[:7]} -> {NEW[:7]}", "allow-host: none",
                                             f"site: {NEW[:7]} on 8765, pid {NEW_PID}"])
        self.assertEqual(fake.terms, [])
        self.assertEqual(fake.ran("git", "checkout"), [["git", "checkout", "--detach", NEW]])
        (spawn,) = fake.spawns
        self.assertEqual(spawn["argv"], [str(self.tree / ".venv" / "bin" / "python"), "-m", "tools.web", "serve",
                                         "--port", "8765"])
        self.assertEqual(spawn["cwd"], self.tree)
        self.assertEqual(spawn["log"], self.web / "serve-site.log")
        self.assertEqual(fake.gets, ["http://127.0.0.1:8765/lore"])
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual({k: state[k] for k in ("pid", "sha", "port")}, {"pid": NEW_PID, "sha": NEW, "port": 8765})
        self.assertEqual(sorted(state), ["pid", "port", "sha", "started"])
        self.assertNotIn(b"\r", self.state.read_bytes())

    def test_same_sha_and_nothing_running_says_unchanged(self):
        fake = Fake()
        code, text = self.go(fake, port=9001)
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines(), [f"site worktree: {NEW[:7]}, unchanged", "allow-host: none",
                                             f"site: {NEW[:7]} on 9001, pid {NEW_PID}"])
        self.assertEqual(fake.ran("git", "checkout"), [])
        self.assertEqual(fake.spawns[0]["argv"][-2:], ["--port", "9001"])
        self.assertIn("-iTCP:9001", fake.ran("lsof")[0])

    # --- the React bundle ---------------------------------------------------------------------------------------
    def builds(self, fake):
        return [c[2:] for c in fake.calls if c[1:2] == ["scripts/webui_build.py"]]

    def test_the_bundle_is_built_in_the_worktree_before_the_start(self):
        fake = Fake(head=OLD)
        self.assertEqual(self.go(fake)[0], 0)
        self.assertEqual(self.builds(fake), [[]])
        self.assertIn([str(self.tree / ".venv" / "bin" / "python"), "scripts/webui_build.py"], fake.calls)

    def test_missing_packages_are_installed_once(self):
        fake = Fake(head=OLD)
        fake.build_codes = [3, 0]
        self.assertEqual(self.go(fake)[0], 0)
        self.assertEqual(self.builds(fake), [[], ["--install"], []])

    def test_no_bundle_no_start(self):
        for codes, install, runs in (([1], 0, [[]]), ([3], 0, [[], ["--install"], []]), ([3], 1, [[], ["--install"]])):
            fake = Fake(head=OLD)
            fake.build_codes, fake.install_code = codes, install
            code, text = self.go(fake)
            self.assertEqual((code, fake.spawns, self.builds(fake)), (1, [], runs))
            self.assertIn("the site is stopped", text.splitlines()[-1])

    # --- refusals before anything is changed --------------------------------------------------------------------
    def test_port_held_by_another_program_refuses(self):
        fake = Fake(head=OLD, listening=[OLD_PID], commands={OLD_PID: "/usr/bin/python3 -m http.server 8765"})
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertEqual(len(text.splitlines()), 1)
        self.assertIn(f"pid {OLD_PID}", text)
        self.assertNotIn("http.server", text)  # another program's command line is not echoed
        self.assert_untouched(fake)

    def test_two_listeners_refuses(self):
        fake = Fake(listening=[OLD_PID, 112])
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertIn("2 processes", text)
        self.assert_untouched(fake)

    def test_dirty_worktree_refuses_nothing_stopped(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.dirty = " M tools/web.py\n"
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertIn("uncommitted", text)
        self.assert_untouched(fake)

    def test_worktree_on_a_branch_refuses(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.branch = "web-9-thing"
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertIn("branch", text)
        self.assert_untouched(fake)

    def test_no_worktree_refuses_and_names_the_commands(self):
        (self.tree / ".venv" / "bin" / "python").unlink()
        for d in (self.tree / ".venv" / "bin", self.tree / ".venv", self.tree):
            d.rmdir()
        fake = Fake(listening=[OLD_PID])
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertIn("git worktree add --detach .claude/worktrees/site origin/main", text)
        self.assertIn("uv sync", text)
        self.assert_untouched(fake)

    def test_fetch_fails_nothing_stopped(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.fetch_code = 128
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertIn("git fetch origin failed", text)
        self.assertEqual(fake.ran("git", "fetch"), [["git", "fetch", "origin", "--quiet"]])
        self.assertEqual(fake.ran("lsof"), [])
        self.assert_untouched(fake)

    def test_no_fetch_skips_the_fetch(self):
        fake = Fake()
        fake.fetch_code = 128  # would fail if it ran
        code, _ = self.go(fake, fetch=False)
        self.assertEqual(code, 0)
        self.assertEqual(fake.ran("git", "fetch"), [])
        with_fetch = Fake()
        self.go(with_fetch)
        self.assertEqual(len(with_fetch.ran("git", "fetch")), 1)

    # --- already current ----------------------------------------------------------------------------------------
    def test_same_sha_healthy_state_matches_is_already_current(self):
        fake = Fake(listening=[OLD_PID])
        self.write_state()
        code, text = self.go(fake)
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines(), [f"site: {NEW[:7]} on 8765, pid {OLD_PID} (already current)"])
        self.assert_untouched(fake)

    def test_already_current_with_force_restarts(self):
        fake = Fake(listening=[OLD_PID])
        self.write_state()
        code, text = self.go(fake, force=True)
        self.assertEqual(code, 0)
        self.assertEqual(fake.terms, [OLD_PID])
        self.assertEqual(len(fake.spawns), 1)
        self.assertEqual(text.splitlines()[-1], f"site: {NEW[:7]} on 8765, pid {NEW_PID}")
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["pid"], NEW_PID)

    def test_state_file_names_another_pid_restarts(self):
        fake = Fake(listening=[OLD_PID])
        self.write_state(pid=999)
        code, text = self.go(fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.terms, [OLD_PID])
        self.assertEqual(len(fake.spawns), 1)
        self.assertNotIn("already current", text)

    def test_not_current_when_state_sha_old_site_unhealthy_or_state_missing(self):
        for label, prepare in (("sha", lambda f: self.write_state(sha=OLD)),
                               ("unhealthy", lambda f: (self.write_state(), setattr(f, "old_health", None))),
                               ("no state", lambda f: self.state.unlink(missing_ok=True)),
                               ("bad state", lambda f: self.state.write_text("{not json", encoding="utf-8"))):
            with self.subTest(label):
                fake = Fake(listening=[OLD_PID])
                prepare(fake)
                code, text = self.go(fake)
                self.assertEqual(code, 0)
                self.assertEqual(fake.terms, [OLD_PID])
                self.assertNotIn("already current", text)

    def test_running_site_on_an_old_commit_is_stopped_moved_and_started(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        self.write_state(sha=OLD)
        code, text = self.go(fake)
        self.assertEqual(code, 0)
        order = [c[:2] for c in fake.calls if c[:2] in (["git", "fetch"], ["git", "checkout"])]
        self.assertEqual(order, [["git", "fetch"], ["git", "checkout"]])
        self.assertEqual(fake.terms, [OLD_PID])
        self.assertEqual(text.splitlines()[0], f"site worktree: {OLD[:7]} -> {NEW[:7]}")

    def test_checkout_names_the_sha_that_was_read_not_origin_main(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.origin_moves_to = NEWER  # another session fetches between the read and the checkout
        fake.lock_changed = True
        code, text = self.go(fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.origin, NEWER)
        self.assertEqual(fake.ran("git", "rev-parse", "origin/main"), [["git", "rev-parse", "origin/main"]])
        self.assertEqual(fake.ran("git", "checkout"), [["git", "checkout", "--detach", NEW]])
        self.assertEqual(fake.head, NEW)  # the worktree is on the commit the lines and the state file name
        self.assertEqual(fake.ran("git", "diff")[0][2:5], ["--quiet", OLD, NEW])
        self.assertEqual(text.splitlines()[0], f"site worktree: {OLD[:7]} -> {NEW[:7]}")
        self.assertEqual(text.splitlines()[-1], f"site: {NEW[:7]} on 8765, pid {NEW_PID}")
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["sha"], NEW)
        self.assertNotIn(NEWER[:7], text)

    def test_checkout_failure_names_the_sha_and_nothing_is_started(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.checkout_code = 128
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertEqual(text.splitlines(), [f"site restart: git checkout --detach {NEW[:7]} failed in the site "
                                             "worktree (fatal: reference is not a tree); the site is stopped"])
        self.assertEqual(fake.terms, [OLD_PID])
        self.assertEqual(fake.spawns, [])
        self.assertFalse(self.state.exists())

    # --- the stop -----------------------------------------------------------------------------------------------
    def test_old_process_does_not_exit_in_20_s(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.stubborn = True
        start = fake.t
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertIn("nothing started", text)
        self.assertEqual(fake.terms, [OLD_PID])  # one SIGTERM, no second signal
        self.assertEqual(fake.spawns, [])
        self.assertEqual(fake.ran("git", "checkout"), [])
        self.assertGreaterEqual(fake.t - start, 20)
        self.assertLess(fake.t - start, 22)

    def test_port_still_held_after_the_process_exits_is_not_free(self):
        fake = Fake(listening=[OLD_PID])
        fake.term = lambda pid: (fake.terms.append(pid), fake.living.discard(pid))  # exits, the port stays held
        code, text = self.go(fake, force=True)
        self.assertEqual(code, 1)
        self.assertEqual(fake.spawns, [])

    # --- uv sync ------------------------------------------------------------------------------------------------
    def test_uv_lock_changed_runs_sync_before_the_start(self):
        fake = Fake(head=OLD)
        fake.lock_changed = True
        code, _ = self.go(fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.ran("uv"), [["uv", "sync", "--locked"]])
        self.assertEqual(fake.ran("git", "diff")[0][2:], ["--quiet", OLD, NEW, "--", "uv.lock", "pyproject.toml"])
        self.assertEqual(len(fake.spawns), 1)

    def test_sync_failure_is_exit_1_and_nothing_is_started(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.lock_changed, fake.sync_code = True, 2
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertIn("uv sync --locked failed", text)
        self.assertIn("the site is stopped", text)
        self.assertEqual(fake.spawns, [])
        self.assertFalse(self.state.exists())

    def test_lock_unchanged_no_sync(self):
        fake = Fake(head=OLD)
        code, _ = self.go(fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.ran("uv"), [])

    def test_missing_venv_python_runs_sync(self):
        (self.tree / ".venv" / "bin" / "python").unlink()
        fake = Fake()
        self.go(fake)
        self.assertEqual(fake.ran("uv"), [["uv", "sync", "--locked"]])

    # --- health -------------------------------------------------------------------------------------------------
    def test_the_port_is_free_at_once(self):
        for fake in (Fake(head=OLD, listening=[OLD_PID]), Fake(head=OLD)):  # with an old process to stop, and without
            code, out = self.go(fake)
            self.assertEqual((code, fake.asked, fake.slept, len(fake.spawns)), (0, [8765], [], 1), out)

    def test_the_port_is_free_after_three_asks(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.held = 2
        code, out = self.go(fake, port=9001)
        self.assertEqual((code, fake.asked, fake.slept, len(fake.spawns)), (0, [9001] * 3, [1, 1], 1), out)

    def test_the_port_is_never_free(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.held = 99
        code, out = self.go(fake, wait=5)
        self.assertEqual((code, fake.slept, fake.spawns, fake.head), (1, [1] * 5, [], NEW))
        self.assertEqual(out.splitlines()[-1], "site restart: port 8765 cannot be bound after 5 s (connections just "
                                               f"closed, or another program); the site worktree is at {NEW[:7]} and the site is stopped")
        self.assertFalse(self.state.exists())

    def test_the_port_is_not_asked_for_when_nothing_starts(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        self.go(fake, dry_run=True)
        self.write_state()
        current = Fake(listening=[OLD_PID])
        self.go(current)
        self.assertEqual((fake.asked, current.asked, current.spawns), ([], [], []))

    def test_the_real_question_on_a_held_a_closing_and_a_free_port(self):
        ask = site_restart.Outside().can_bind
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            self.assertFalse(ask(port))
            s.listen()
            with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
                served, _ = s.accept()
                served.close()  # the server's side closes first, as the site's does: its end waits in TIME_WAIT
                self.assertEqual(client.recv(1), b"")
        self.assertFalse(ask(port))  # nobody listens, and the port is held all the same
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.assertTrue(ask(port))

    def test_child_exits_before_answering_fails_at_once(self):
        fake = Fake()
        fake.child_lives, fake.health = False, None
        fake.log_text = "web: no site cache\n"
        code, text = self.go(fake, wait=60)
        self.assertEqual(code, 1)
        self.assertEqual(fake.slept, [])  # at once, not after --wait
        self.assertIn(str(self.web / "serve-site.log"), text)
        self.assertIn("web: no site cache", text)
        self.assertFalse(self.state.exists())

    def test_no_200_within_wait_names_the_log(self):
        fake = Fake()
        fake.health = None
        fake.log_text = "first\nstill loading\n\n"
        code, text = self.go(fake, wait=5)
        self.assertEqual(code, 1)
        self.assertEqual(fake.slept, [1] * 5)
        self.assertIn(str(self.web / "serve-site.log"), text)
        self.assertIn("still loading", text)
        self.assertEqual(len(text.splitlines()), 3)  # worktree, allow-host, the reason
        self.assertEqual(fake.terms, [])
        self.assertFalse(self.state.exists())

    def test_health_is_polled_until_200(self):
        fake = Fake()
        answers = iter([None, 503, 200])
        fake.get = lambda url: next(answers)
        code, _ = self.go(fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.slept, [1, 1])

    # --- Tailscale ----------------------------------------------------------------------------------------------
    def test_tailscale_found_name_only_in_the_child_environment(self):
        fake = Fake()
        fake.tailscale = (0, json.dumps({"Self": {"DNSName": NAME + "."}}))
        code, text = self.go(fake, env={"HOME": "/h"})
        self.assertEqual(code, 0)
        self.assertEqual(fake.spawns[0]["env"], {"HOME": "/h", "GAMELAB_WEB_ALLOW_HOST": NAME})
        self.assertEqual(text.splitlines()[1], "allow-host: 1 name (tailscale)")
        self.assertNotIn(NAME, text)
        self.assertNotIn("tail0000", text)
        self.assertNotIn(NAME, self.state.read_text(encoding="utf-8"))

    def test_tailscale_not_installed_is_none(self):
        fake = Fake()
        code, text = self.go(fake, env={"HOME": "/h"})
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines()[1], "allow-host: none")
        self.assertEqual(fake.spawns[0]["env"], {"HOME": "/h"})

    def test_tailscale_bad_json_is_none(self):
        for reply in ("not json", "[]", "{}", json.dumps({"Self": {"DNSName": 5}}),
                      json.dumps({"Self": {"DNSName": "."}}), json.dumps({"Self": None})):
            with self.subTest(reply):
                fake = Fake()
                fake.tailscale = (0, reply)
                code, text = self.go(fake)
                self.assertEqual(code, 0)
                self.assertEqual(text.splitlines()[1], "allow-host: none")
                self.assertNotIn("GAMELAB_WEB_ALLOW_HOST", fake.spawns[0]["env"])

    def test_variable_already_set_is_passed_on_and_the_cli_is_not_asked(self):
        fake = Fake()
        fake.tailscale = (0, json.dumps({"Self": {"DNSName": NAME + "."}}))
        code, text = self.go(fake, env={"GAMELAB_WEB_ALLOW_HOST": "other.example"})
        self.assertEqual(code, 0)
        self.assertEqual(fake.spawns[0]["env"]["GAMELAB_WEB_ALLOW_HOST"], "other.example")
        self.assertEqual(text.splitlines()[1], "allow-host: from the environment")
        self.assertEqual([c for c in fake.calls if c[1:] == ["status", "--json"]], [])
        self.assertNotIn("other.example", text)

    def test_failure_line_does_not_quote_the_name_from_the_log(self):
        fake = Fake()
        fake.tailscale = (0, json.dumps({"Self": {"DNSName": NAME + "."}}))
        fake.child_lives, fake.health = False, None
        fake.log_text = f"web: bad allow-host {NAME}\n"
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertNotIn(NAME, text)
        self.assertIn("web: bad allow-host <allow-host>", text)

    # --- dry run ------------------------------------------------------------------------------------------------
    def test_dry_run_calls_no_spawn_no_term_and_no_checkout(self):
        fake = Fake(head=OLD, listening=[OLD_PID])
        fake.lock_changed = True
        fake.tailscale = (0, json.dumps({"Self": {"DNSName": NAME + "."}}))
        code, text = self.go(fake, dry_run=True)
        self.assertEqual(code, 0)
        self.assert_untouched(fake)
        self.assertEqual(fake.ran("git", "fetch"), [])
        self.assertEqual(fake.slept, [])
        self.assertFalse(self.state.exists())
        self.assertFalse((self.web / "serve-site.log").exists())
        lines = text.splitlines()
        self.assertEqual(len(lines), 4)
        self.assertIn(f"would stop pid {OLD_PID}", lines[0])
        self.assertIn(f"would move {OLD[:7]} -> {NEW[:7]}", lines[1])
        self.assertIn("uv sync --locked", lines[1])
        self.assertEqual(lines[2], "allow-host: 1 name (tailscale)")
        self.assertIn("would start", lines[3])
        self.assertNotIn(NAME, text)

    def test_dry_run_with_nothing_running(self):
        fake = Fake()
        code, text = self.go(fake, dry_run=True)
        self.assertEqual(code, 0)
        self.assert_untouched(fake)
        self.assertIn("nothing listens on port 8765", text.splitlines()[0])
        self.assertIn(f"{NEW[:7]}, unchanged", text.splitlines()[1])

    def test_dry_run_still_refuses(self):
        fake = Fake(listening=[OLD_PID], commands={OLD_PID: "nc -l 8765"})
        code, _ = self.go(fake, dry_run=True)
        self.assertEqual(code, 1)
        self.assert_untouched(fake)

    # --- the command line ---------------------------------------------------------------------------------------
    def test_usage_errors_exit_2_before_anything_runs(self):
        for argv in (["--port", "0"], ["--port", "65536"], ["--wait", "0"], ["--port", "x"]):
            with self.subTest(argv), mock.patch.dict(os.environ), \
                    mock.patch.object(site_restart, "restart") as restart, \
                    mock.patch("sys.stderr", new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as e:
                    site_restart.main(argv)
                self.assertEqual(e.exception.code, 2)
                restart.assert_not_called()

    def test_main_passes_the_options_on(self):
        with mock.patch.dict(os.environ), mock.patch.object(site_restart, "restart", return_value=0) as restart:
            self.assertEqual(site_restart.main(["--port", "9001", "--force", "--no-fetch", "--wait", "7",
                                                "--dry-run"]), 0)
            restart.assert_called_once_with(9001, force=True, fetch=False, wait=7, dry_run=True)
            restart.reset_mock()
            site_restart.main([])
            restart.assert_called_once_with(8765, force=False, fetch=True, wait=60, dry_run=False)

    def test_work_folder_inside_a_source_tree_is_refused(self):
        (self.work / ".analysis-root").write_text("", encoding="utf-8")
        fake = Fake(listening=[OLD_PID])
        code, text = self.go(fake)
        self.assertEqual(code, 1)
        self.assertEqual(fake.calls, [])
        self.assert_untouched(fake)


if __name__ == "__main__":
    unittest.main()
