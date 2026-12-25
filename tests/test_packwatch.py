"""tools.packwatch: import, describe, adopt and status of startup hotfix files (SIM-22). Files, key and packs are made by
hand; the child that would start the engine is replaced by a small script."""
import contextlib
import io
import json
import os
import re
import shutil
import signal
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lupa import lua54

from gamelab import hotfix, packs, paths
from tests.test_hotfix import LABEL, PATCH, VERSION, adopt, make_pack
from tests.test_mystical import TEXT, blob
from tests.test_pkg import KEY
from tools import history, packwatch

ANSWER = {"version": VERSION, "patch": PATCH, "ended": 3, "label": LABEL, "names": ["ed.Json"], "hooks": {}}
NOT_YET = packwatch.NOT_YET  # every other test runs as if the readers were done


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.work = self.top / "afk-work"
        (self.work / "keys").mkdir(parents=True)
        (self.work / "keys" / "asset.key").write_bytes(KEY)
        self.pack = self.whole(self.work / "packscope" / "copy")
        self.sandbox = mock.Mock(return_value=True)
        for patch in (mock.patch.dict(os.environ), mock.patch.object(packwatch, "main_work", lambda: self.work),
                      mock.patch.object(packwatch, "NOT_YET", ""), mock.patch.object(packwatch, "sandbox", self.sandbox),
                      mock.patch.object(packwatch, "box", lambda tmp: [])):
            patch.start()
            self.addCleanup(patch.stop)
        for name in (hotfix.ENV, history.HISTORY_ENV):
            os.environ.pop(name, None)
        self.file = self.top / "fetched.codee"
        self.file.write_bytes(blob(TEXT))
        self.answer(ANSWER)

    def whole(self, folder, build="hotupdate-1234"):
        make_pack(folder, build)
        for name in ("Src/game_base.luae", "Pb/igame.pbe"):
            path = folder / "igame" / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"x")
        return folder

    def child(self, code):
        patch = mock.patch.object(packwatch, "CHILD", [sys.executable, "-c", code])
        patch.start()
        self.addCleanup(patch.stop)

    def answer(self, facts):
        self.child(f"import sys; open(sys.argv[2], 'w').write({json.dumps(facts)!r})")

    def run_(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = packwatch.main([str(a) for a in argv])
        self.err = err.getvalue()
        return code, out.getvalue()

    def imported(self, data=None):
        if data is not None:
            self.file.write_bytes(data)
        self.assertEqual(self.run_("import", self.file)[0], 0)


class Import(Case):
    def test_a_whole_file_is_stored_once(self):
        self.assertIn("new file", self.run_("import", self.file)[1])
        code, out = self.run_("import", self.file)
        self.assertEqual(code, 0)
        self.assertIn("known file", out)
        self.assertIn("stored files: 1", out)

    def test_a_broken_file_is_not_stored(self):
        self.file.write_bytes(blob(TEXT, digest=b"0123456789abcdef"))
        self.assertEqual(self.run_("import", self.file)[0], 4)
        self.assertEqual(hotfix.index(self.work), {})

    def test_no_file_and_no_key(self):
        self.assertEqual(self.run_("import", self.top / "none")[0], 2)
        (self.work / "keys" / "asset.key").unlink()
        self.assertEqual(self.run_("import", self.file)[0], 2)


class Describe(Case):
    def describe(self):
        return self.run_("describe", self.file, "--pack", self.pack)

    def test_a_file_for_the_pack(self):
        code, out = self.describe()
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "hotfix file: 3 of 3 checks; chunk ended at 3 of 3 points; "
                                              "names the pack: yes; unknown client names: 0")

    def test_a_chunk_that_loops_is_killed(self):
        self.child("while True: pass")
        with mock.patch.object(packwatch, "TIMEOUT", 1):
            code, _ = self.describe()
        self.assertEqual(code, 4)
        self.assertIn("unsure", self.err)

    def test_a_child_that_dies(self):
        self.child("raise SystemExit(1)")
        self.assertEqual(self.describe()[0], 4)

    def test_a_file_for_another_pack(self):
        self.answer({"version": "afkarena_v9.8.7.6.1235", "patch": "1235"})
        code, out = self.describe()
        self.assertEqual(code, 4)
        self.assertIn("names the pack: no", out)
        self.assertIn("for patch 1235", self.err)

    def test_a_chunk_that_does_not_end_or_sets_no_label(self):
        for change in ({"ended": 2}, {"label": None}, {"patch": None}):
            self.answer({**ANSWER, **change})
            self.assertEqual(self.describe()[0], 4, change)

    def test_a_name_that_the_adopted_file_never_touched(self):
        self.imported()
        self.assertEqual(self.run_("adopt", "--pack", self.pack)[0], 0)
        self.answer({**ANSWER, "names": ["ed.Json", "os.new"]})
        code, out = self.describe()
        self.assertEqual(code, 4)
        self.assertIn("unknown client names: 1", out)
        self.assertNotIn("os.new", out + self.err)
        # and on a pack that has none yet, against the file adopted last
        other = self.whole(self.work / "packscope" / "other")
        self.assertEqual(self.run_("describe", self.file, "--pack", other)[0], 4)

    def test_without_a_sandbox_the_file_is_not_run(self):
        self.sandbox.return_value = False
        with mock.patch.object(packwatch, "ask_child", return_value=ANSWER) as ask:
            self.assertEqual(self.describe()[0], 5)
            self.assertIn("--no-sandbox", self.err)
            ask.assert_not_called()
            self.assertEqual(self.run_("describe", self.file, "--pack", self.pack, "--no-sandbox")[0], 0)
            self.assertFalse(ask.call_args[0][2])

    def test_bytecode_runs_only_from_a_stored_file(self):
        raw = lua54.LuaRuntime(encoding=None)
        self.file.write_bytes(blob(bytes(raw.eval("string.dump")(raw.eval("load")(b"return 1")))))
        with mock.patch.object(packwatch, "ask_child", return_value=ANSWER) as ask:
            self.assertEqual(self.describe()[0], 4)
            self.assertIn("import it first", self.err)
            ask.assert_not_called()
            self.imported()
            self.assertEqual(self.describe()[0], 0, self.err)

    def test_the_child_gets_a_bare_environment_and_an_empty_folder(self):
        os.environ["A_SECRET"] = "x"
        self.child("import json, os, sys; json.dump({'env': sorted(os.environ), 'here': os.listdir()}, open(sys.argv[2], 'w'))")
        got = packwatch.ask_child(b"", self.pack)
        self.assertEqual(got["here"], [])
        self.assertLessEqual({"GAMELAB_WORK_DIR", "PYTHONPATH"}, set(got["env"]))
        # what Python and macOS add by themselves aside
        self.assertLessEqual(set(got["env"]), {"GAMELAB_WORK_DIR", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "TMPDIR", "LC_CTYPE",
                                               "__CF_USER_TEXT_ENCODING"})

    def test_no_decoded_pack(self):
        self.assertEqual(self.run_("describe", self.file, "--pack", self.top / "none")[0], 3)


class Box(unittest.TestCase):
    """The real sandbox of macOS around a small script."""

    def test_no_network_no_process_and_no_write_outside(self):
        if not packwatch.sandbox():
            self.skipTest("no sandbox-exec")
        with tempfile.TemporaryDirectory() as tmp, socket.create_server(("127.0.0.1", 0)) as server:
            code = f"""
import json, os, socket, subprocess, sys
def tried(f):
    try: f()
    except OSError as e: return type(e).__name__
    return "done"
json.dump({{"net": tried(lambda: socket.create_connection(("127.0.0.1", {server.getsockname()[1]}), 5)),
           "file": tried(lambda: open({str(Path(tmp) / "f")!r}, "w")),
           "process": tried(lambda: subprocess.run(["/usr/bin/true"])),
           "own": tried(lambda: open(os.path.join(os.environ["TMPDIR"], "f"), "w"))}}, open(sys.argv[2], "w"))
"""
            with mock.patch.object(packwatch, "CHILD", [sys.executable, "-c", code]):
                boxed, plain = (packwatch.ask_child(b"", Path(tmp), box) for box in (True, False))
        no = "PermissionError"
        self.assertEqual(boxed, {"net": no, "file": no, "process": no, "own": "done"})
        self.assertEqual(set(plain.values()), {"done"})


class Here(Case):
    def test_a_file_for_another_pack_is_not_run_in_full(self):
        runs = []

        def run(chunk, version):
            runs.append(version)
            return mock.Mock(eval=lambda _: "afkarena_v9.8.7.6.1235")
        os.environ["GAMELAB_WORK_DIR"] = str(self.pack)
        with mock.patch.object(packwatch, "_run", run):
            got = packwatch.describe_here(b"")
        self.assertEqual((got["patch"], runs), ("1235", [packwatch.NO_VERSION]))


class Adopt(Case):
    def adopt(self, *more, pack=None):
        return self.run_("adopt", "--pack", pack or self.pack, *more)

    def test_nothing_is_adopted_before_every_reader_knows_such_a_pack(self):
        self.imported()
        with mock.patch.object(packwatch, "NOT_YET", NOT_YET):
            for more in ((), ("--yes",)):
                self.assertEqual(self.adopt(*more)[0], 5)
                self.assertIn("do not know a pack with a hotfix file yet", self.err)
        self.assertEqual(sorted(p.name for p in self.pack.iterdir()), ["igame"])

    def test_a_pack_gets_the_file(self):
        self.imported()
        code, out = self.adopt()
        self.assertEqual(code, 0, self.err)
        got = hotfix.selected(self.pack)
        self.assertEqual((got.chunk, got.facts["label"]), (TEXT, LABEL))
        self.assertIn(hotfix.pack_hash(self.pack), out)
        self.assertEqual(self.run_("status")[1].splitlines()[-1],
                         "packs looked at: 1; packs with a file: 1; pack in use: no file")
        self.assertEqual(self.adopt(), (0, "adopted already\n"))

    def test_another_file_does_not_replace_it(self):
        self.imported()
        self.adopt()
        before = hotfix.pack_hash(self.pack)
        self.imported(blob(TEXT + b"-- two\n"))
        sha = hotfix.sha256(self.file.read_bytes())
        self.assertEqual(self.adopt("--file", sha[:12])[0], 1)
        self.assertEqual(hotfix.pack_hash(self.pack), before)

    def test_an_unsure_file_is_not_adopted(self):
        self.imported()
        self.answer({**ANSWER, "ended": 1})
        self.assertEqual(self.adopt()[0], 4)
        self.assertEqual(sorted(p.name for p in self.pack.iterdir()), ["igame"])

    def test_a_live_run_refuses(self):
        if history.fcntl is None:
            self.skipTest("no fcntl")
        self.imported()
        lock = self.work / "history" / "spool" / "abc.lock"
        lock.parent.mkdir(parents=True)
        with open(lock, "w") as f:
            history.fcntl.flock(f, history.fcntl.LOCK_EX)
            self.assertEqual(self.adopt()[0], 5)
            self.assertIn("1 runs are live", self.err)
        self.assertEqual(self.adopt()[0], 0)  # a lock file nobody holds

    def test_the_pack_in_use_and_the_packs_folder_need_yes(self):
        self.imported()
        used = self.whole(packs.folder(packs.DEFAULT, self.work))
        named = self.whole(self.work / "packs" / "v9")
        for pack in (used, packs.DEFAULT, named):
            self.assertEqual(self.adopt(pack=pack)[0], 5)
            self.assertIn("--yes", self.err)
        self.assertEqual(self.adopt("--yes", pack=used)[0], 0)
        self.assertRegex(self.run_("status")[1], "pack in use: file [0-9a-f]{8}\n$")

    def test_status_without_any_pack(self):
        shutil.rmtree(self.pack)
        self.assertEqual(self.run_("status"), (3, "packs looked at: 0; packs with a file: 0; pack in use: no file\n"))

    def test_a_mixed_pack_takes_no_file(self):
        self.imported()
        mix = self.whole(self.work / "packscope" / "mix", "hotupdate-1234+App.ipa:1")
        self.assertEqual(self.adopt(pack=mix)[0], 1)

    def test_nothing_imported(self):
        self.assertEqual(self.adopt()[0], 2)


class Use(Case):
    """`use` on made-up packs: `old` is in use, `new` lies in packscope."""

    def setUp(self):
        super().setUp()
        self.packs()

    def packs(self):
        self.old = self.real(self.work / "igame-hotupdate-1234", "hotupdate-1234", b"old")
        self.used = packs.folder(packs.DEFAULT, self.work)
        self.used.mkdir()
        (self.used / "igame").symlink_to(self.old)
        (self.used / "keys").symlink_to(self.work / "keys")
        self.new = self.work / "packscope" / "1235"
        self.real(self.new / "igame", "hotupdate-1235", b"new")

    def real(self, igame, build, data):
        """A decoded pack whose manifest is true."""
        files = {"Src/game_base.luae": data, "Pb/igame.pbe": b"schema of " + data}
        for name, body in files.items():
            (igame / name).parent.mkdir(parents=True, exist_ok=True)
            (igame / name).write_bytes(body)
        (igame / "manifest.json").write_text(json.dumps({"build": build, "entries": [
            {"name": n, "sha256": hotfix.sha256(b)} for n, b in files.items()]}), encoding="utf-8")
        return igame

    def tree(self):
        """Every path below the top folder: a link's target, a file's bytes, None for a folder."""
        return {str(p.relative_to(self.top)): os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
                for p in sorted(self.top.rglob("*"))}

    def use(self, *more, keep="v126"):
        return self.run_("use", "--pack", self.new, "--keep-as", keep, *more)

    def refused(self, code, text, *more, **kw):
        before = self.tree()
        self.assertEqual(self.use(*more, **kw)[0], code, self.err)
        self.assertIn(text, self.err)
        self.assertEqual(self.tree(), before)

    def test_the_plan_changes_nothing(self):
        before = self.tree()
        code, out = self.use("--plan")
        self.assertEqual((code, out.splitlines()[-1]), (0, "plan: 5 steps, nothing changed"))
        self.assertEqual(self.tree(), before)

    def test_the_new_pack_is_in_use_and_the_old_one_is_kept(self):
        old, new = packs.manifest_hash(self.used), packs.manifest_hash(self.new)
        self.assertEqual(packs.pack_of(126012, self.work), "hotupdate")
        code, out = self.use()
        self.assertEqual(code, 0, self.err)
        kept = self.work / "packs" / "v126"
        self.assertEqual((packs.manifest_hash(self.used), packs.manifest_hash(kept)), (new, old))
        self.assertEqual(self.used.joinpath("igame").resolve(), self.work / "igame-hotupdate-1235")
        self.assertEqual(packs.manifest_hash(self.new), new)  # through the link that stays
        self.assertEqual((os.readlink(kept / "igame"), os.readlink(kept / "keys")),
                         ("../../igame-hotupdate-1234", "../../keys"))
        self.assertEqual((packs.pack_of(126012, self.work), packs.pack_of(127001, self.work)), ("v126", "hotupdate"))
        told = json.loads((self.work / "packscope" / "in-use.json").read_text(encoding="utf-8"))
        self.assertEqual([(x["before"], x["kept_as"]) for x in told], [(str(self.old), "v126")])
        self.assertEqual(out.splitlines()[-1], f"pack in use: {new}; the one before: v126")
        self.assertFalse([p for p in self.tree() if ".part-" in p])

    def test_each_hotfix_file_goes_with_its_pack(self):
        adopt(self.used)
        adopt(self.new, data=b"for the new one", patch="1235", label=LABEL + 1000)
        before = hotfix.versions(self.used), hotfix.versions(self.new)
        self.assertEqual(self.use()[0], 0, self.err)
        self.assertEqual((hotfix.versions(self.work / "packs" / "v126"), hotfix.versions(self.used)), before)

    def test_the_old_file_does_not_stay_with_a_new_pack_without_one(self):
        adopt(self.used)
        self.assertEqual(self.use()[0], 0, self.err)
        self.assertIsNone(hotfix.selected(self.used))
        self.assertIsNotNone(hotfix.selected(self.work / "packs" / "v126"))

    def test_a_part_of_the_new_pack_under_its_name_is_set_aside(self):
        part = self.work / "igame-hotupdate-1235" / "Pb"
        part.mkdir(parents=True)
        (part / "igame.pbe").write_bytes(b"schema of new")
        self.assertEqual(self.use()[0], 0, self.err)
        self.assertEqual((self.new / "igame-hotupdate-1235-before" / "Pb" / "igame.pbe").read_bytes(), b"schema of new")
        self.assertTrue((self.work / "igame-hotupdate-1235" / "Src" / "game_base.luae").is_file())

    def test_other_files_under_the_new_packs_name(self):
        part = self.work / "igame-hotupdate-1235" / "Pb"
        part.mkdir(parents=True)
        (part / "igame.pbe").write_bytes(b"other")
        self.refused(1, "is there already")

    def test_a_live_run(self):
        if history.fcntl is None:
            self.skipTest("no fcntl")
        lock = self.work / "history" / "spool" / "abc.lock"
        lock.parent.mkdir(parents=True)
        with open(lock, "w") as f:
            history.fcntl.flock(f, history.fcntl.LOCK_EX)
            self.refused(5, "1 runs are live here")
            self.assertIn("refused now: 1 runs are live here", self.use("--plan")[1])

    def test_a_run_of_the_pc_that_is_not_fetched(self):
        run = self.work / "pc-runs" / "r1"
        run.mkdir(parents=True)
        (run / "ticket.json").write_text("{}", encoding="utf-8")
        self.refused(5, "1 runs of the PC are not fetched")
        (run / "fetched").write_text("fetched\n", encoding="utf-8")
        self.assertEqual(self.use()[0], 0, self.err)

    def test_a_pack_whose_files_are_not_its_manifests(self):
        for folder, what in ((self.old, "the pack in use"), (self.new / "igame", "the new pack")):
            path = folder / "Src" / "game_base.luae"
            whole = path.read_bytes()
            path.write_bytes(b"edited")
            self.refused(1, f"the files of {what} are not those of its manifest: differ 1")
            path.write_bytes(whole)

    def test_a_kept_pack_is_never_replaced(self):
        (self.work / "packs" / "v126").mkdir(parents=True)
        self.refused(1, "is there already")

    def test_a_name_that_no_line_plays_on(self):
        self.refused(2, "--keep-as is one of v126", keep="v127")

    def test_the_pack_in_use_a_mix_and_no_pack(self):
        shutil.rmtree(self.new)
        self.refused(3, "no decoded pack")
        self.real(self.new / "igame", "hotupdate-1235+App.ipa:1", b"new")
        self.refused(1, "no single hot update")
        shutil.rmtree(self.new)
        self.real(self.new / "igame", "hotupdate-1234", b"old")
        self.refused(1, "this is the pack in use")

    def test_a_step_that_fails_says_what_is_done(self):
        with mock.patch.object(packwatch, "point", side_effect=PermissionError):
            self.assertEqual(self.use()[0], 1)
        self.assertIn("stopped at step 2 of 5", self.err)
        self.assertIn("Run the same command again", self.err)
        self.assertEqual(self.used.joinpath("igame").resolve(), self.old)

    def test_a_pack_inside_the_repository_is_refused(self):
        (self.top / "checkout").mkdir()
        (self.top / "checkout" / paths.MARKER).write_text("", encoding="utf-8")
        self.new = self.new.rename(self.top / "checkout" / "1235")
        self.refused(2, "inside the source tree")
        self.refused(2, "inside the source tree", "--plan")

    def world(self, old_file=True, new_file=True):
        """The packs of setUp, each with a hotfix file or not, and a part of the new pack under its later name: 6 steps."""
        for p in self.top.iterdir():
            shutil.rmtree(p) if p.is_dir() else p.unlink()
        (self.work / "keys").mkdir(parents=True)
        Use.packs(self)
        if old_file:
            adopt(self.used)
        if new_file:
            adopt(self.new, data=b"for the new one", chunk=b"return 2", patch="1235", label=LABEL + 1000)
        part = self.work / "igame-hotupdate-1235" / "Pb"
        part.mkdir(parents=True)
        (part / "igame.pbe").write_bytes(b"schema of new")

    def plays(self, folder):
        """What the engine plays on a pack: (manifest hash, sha256 of its file or None), or None when it refuses."""
        try:
            file = hotfix.selected(folder, "auto")
        except hotfix.HotfixError:
            return None
        return packs.manifest_hash(folder), file and file.sha256

    FILES = [(old, new) for old in (True, False) for new in (True, False)]

    @contextlib.contextmanager
    def stop_at(self, k, stop, after=False):
        """Call number `k` of those that change a folder calls `stop`, before or after it does its work."""
        calls = iter(range(10**6))
        self.fired = False

        def stopping(f):
            def call(*a, **kw):
                if kw.get("ignore_errors") or next(calls) != k:  # a cleanup is not a step
                    return f(*a, **kw)
                self.fired = True
                if after:
                    f(*a, **kw)
                stop()
            return call
        with contextlib.ExitStack() as patches:
            for o, n in ((os, "rename"), (os, "replace"), (os, "unlink"), (Path, "symlink_to"), (Path, "write_bytes"),
                         (shutil, "copytree"), (Path, "mkdir"), (shutil, "rmtree")):
                patches.enter_context(mock.patch.object(o, n, stopping(getattr(o, n))))
            yield

    def stopped_runs(self, run, pairs=FILES):
        """For each pair of packs and each k: a run that `run(k)` stops, a look at what is there then, and a second run.
        Returns the states seen in between, by pair."""
        def tidy(tree):
            return {p: body for p, body in tree.items() if ".part" not in p}  # what a killed process left
        seen = {}
        with mock.patch.object(packwatch, "now", lambda: "then"):
            for files in pairs:
                self.world(*files)
                old, new = self.plays(self.used), self.plays(self.new)
                self.assertEqual(self.use()[0], 0, self.err)
                self.assertEqual(self.plays(self.used), new)
                want, k = tidy(self.tree()), 0
                while True:
                    self.world(*files)
                    if not run(k):
                        break
                    now, kept = self.plays(self.used), self.work / "packs" / "v126"
                    self.assertIn(now, (None, old, new), (files, k))
                    seen.setdefault(files, set()).add("refuses" if now is None else "old" if now == old else "new")
                    if kept.exists():
                        self.assertEqual(self.plays(kept), old, (files, k))
                    self.assertEqual(self.use()[0], 0, (files, k, self.err))
                    self.assertEqual(self.plays(self.used), new, (files, k))
                    self.assertEqual(tidy(self.tree()), want, (files, k))
                    k += 1
                self.assertGreater(k, 12)
        return seen

    # Without files no state is refused; with one, what is in between is.
    SEEN = {(True, True): {"old", "refuses", "new"}, (False, True): {"old", "refuses", "new"},
            (True, False): {"old", "refuses", "new"}, (False, False): {"old", "new"}}

    def test_a_run_that_stopped_anywhere_goes_on(self):
        """Every call that changes a folder fails once, in a run of its own, before or after its work. What is there then
        plays as the old or the new pack or is refused, and the same command ends as a run that was not disturbed."""
        def refuse():
            raise PermissionError
        for after in (False, True):
            stopped = set()

            def run(k):
                with self.stop_at(k, refuse, after):
                    code = self.use()[0]
                if self.fired and code:
                    self.assertEqual(code, 1, self.err)
                    stopped.add(int(re.search(r"stopped at step (\d) of 6", self.err)[1]))
                return self.fired
            self.assertEqual(self.stopped_runs(run), self.SEEN)
            self.assertEqual(stopped, {1, 2, 3, 4, 5, 6})

    def test_a_new_pack_with_a_file_is_refused_before_every_reader_knows_such_a_pack(self):
        with mock.patch.object(packwatch, "NOT_YET", NOT_YET):
            for old_file in (True, False):
                for ready in (lambda: None, self.stop_inside_the_move):  # that one goes on before any other check
                    self.world(old_file, True)
                    if ready == self.stop_inside_the_move:
                        shutil.rmtree(self.work / "igame-hotupdate-1235")
                    ready()
                    for more in ((), ("--plan",)):
                        self.refused(5, "refused, nothing changed: the new pack has a hotfix file", *more)
            self.world(False, True)
            (self.new / "hotfix" / hotfix.FACTS).unlink()  # not whole
            self.refused(5, "the new pack has a hotfix file")

    def test_a_new_pack_without_a_file_goes_on_before_every_reader_knows_such_a_pack(self):
        def refuse():
            raise PermissionError

        def run(k):
            with self.stop_at(k, refuse):
                self.use()
            return self.fired
        pairs = [f for f in self.FILES if not f[1]]
        with mock.patch.object(packwatch, "NOT_YET", NOT_YET):
            self.assertEqual(self.stopped_runs(run, pairs), {f: self.SEEN[f] for f in pairs})

    @unittest.skipUnless(hasattr(os, "fork"), "no fork")
    def test_a_run_killed_anywhere_goes_on(self):
        """The same with a process that is gone at once, so that no cleanup runs and its lock is left to the system."""
        def run(k):
            pid = os.fork()
            if not pid:
                try:
                    with self.stop_at(k, lambda: os._exit(9)):
                        self.use()
                finally:
                    os._exit(0)
            return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 9
        self.assertEqual(self.stopped_runs(run), self.SEEN)

    def other_use(self):
        """(pid, function that lets it go on) of another process inside `use`, after its first step."""
        ready, go = os.pipe(), os.pipe()
        pid = os.fork()
        if not pid:
            try:
                real = packwatch.point

                def point(*a):
                    os.write(ready[1], b"x")
                    os.read(go[0], 1)
                    real(*a)
                with mock.patch.object(packwatch, "point", point):
                    os._exit(self.use()[0])
            finally:
                os._exit(99)
        self.addCleanup(lambda: self.gone or os.kill(pid, signal.SIGKILL) or os.waitpid(pid, 0))
        self.gone = False
        for fd in (ready[0], go[1], ready[1], go[0]):
            self.addCleanup(os.close, fd)
        os.read(ready[0], 1)
        return pid, lambda: os.write(go[1], b"xxxx")

    @unittest.skipUnless(hasattr(os, "fork"), "no fork")
    def test_two_at_once(self):
        self.world()
        new = self.plays(self.new)
        pid, go_on = self.other_use()
        for more in ((), ("--plan",)):
            self.refused(5, "another `use` is at work", *more)
        go_on()
        code, self.gone = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), True
        self.assertEqual(code, 0)
        self.assertEqual(self.plays(self.used), new)
        self.assertIsNotNone(new[1])

    @unittest.skipUnless(hasattr(os, "fork"), "no fork")
    def test_the_lock_of_a_dead_process_does_not_block(self):
        self.world()
        new = self.plays(self.new)
        pid, _ = self.other_use()
        os.kill(pid, signal.SIGKILL)
        self.gone = bool(os.waitpid(pid, 0))
        self.assertEqual(self.use()[0], 0, self.err)
        self.assertEqual(self.plays(self.used), new)

    def test_two_packs_of_one_patch_with_a_file_are_refused(self):
        shutil.rmtree(self.new)
        self.real(self.new / "igame", "hotupdate-1234-0123abcd", b"new")
        adopt(self.used)
        self.refused(1, "both packs are of patch 1234")

    def test_a_finished_run_has_nothing_left_to_do(self):
        self.world()
        self.assertEqual(self.use()[0], 0, self.err)
        want = self.tree()
        code, out = self.use()
        self.assertEqual((code, out.count("done before")), (0, 6), self.err)
        self.assertEqual(self.tree(), want)
        self.assertEqual(self.use("--plan")[1].splitlines()[-1], "plan: 6 steps, 6 done before, nothing changed")

    def stop_inside_the_move(self):
        packwatch.point(self.new / packwatch.MOVED, "../../igame-hotupdate-1235")
        os.rename(self.new / "igame", self.work / "igame-hotupdate-1235")

    def test_a_refusal_after_the_finished_move_does_not_say_that_nothing_changed(self):
        self.stop_inside_the_move()
        run = self.work / "pc-runs" / "r1"
        run.mkdir(parents=True)
        (run / "ticket.json").write_text("{}", encoding="utf-8")
        code, out = self.use()
        self.assertEqual(code, 5)
        self.assertIn("finished the move that the last run stopped in", out)
        self.assertIn("nothing else changed", self.err)
        self.assertNotIn("nothing changed", out + self.err)
        self.refused(5, "nothing changed")  # and the next one did not change anything

    def test_a_run_killed_inside_the_move_goes_on(self):
        want = self.new / "igame"
        self.stop_inside_the_move()
        self.refused(1, "without --plan to go on", "--plan")
        code, out = self.use()
        self.assertEqual((code, "3. done before: move" in out, "2. done before: move" in out), (0, False, True), self.err)
        self.assertEqual(want.resolve(), self.work / "igame-hotupdate-1235")
        self.assertFalse(os.path.lexists(self.new / packwatch.MOVED))

    def test_a_step_counts_by_what_it_holds(self):
        """Names alone do not make a step done."""
        self.world()
        with mock.patch.object(packwatch, "move_pack", side_effect=PermissionError):
            self.assertEqual(self.use()[0], 1)
        self.assertIn("stopped at step 3 of 6", self.err)
        kept = self.work / "packs" / "v126"
        (kept / "hotfix" / hotfix.FILE).write_bytes(b"other")
        self.refused(1, "is not the one of its")
        shutil.rmtree(kept / "hotfix")
        self.refused(1, "is there already, with another hotfix file")
        shutil.rmtree(kept)
        (self.new / "igame-hotupdate-1235-before" / "Pb" / "igame.pbe").write_bytes(b"other")
        self.refused(1, "is there already, with files that the new pack has not")


if __name__ == "__main__":
    unittest.main()
