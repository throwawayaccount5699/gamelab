"""tools.replay_all: merging one child per pack into one total (SIM-13). Child text is hand-written."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import hotfix, packs
from scripts import pr_gate
from tests.test_hotfix import adopt
from tools import replay_all

HEADER = ("captures: 2 folders, 3 connections: gate 1, own server 0, aoi 0, tls 0, http 0, other 0 (ports {}), empty 0\n"
          "  s1: 3 battles\n"
          "gate streams with battles: 1 of 1; battles 3 (3 distinct)\n")


def child(counts, mine, rows, bad=(), header=HEADER, current=None, total=None, modes=None, mode_rows=None,
          deep=None, leaves=0):
    """Hand-written `replay_battles --captures --pack` output; `rows` are the version-table lines, `modes` the
    enumerated battles per mode and `mode_rows` the by-mode lines (default: every battle is mode 1),
    `deep` the battles equal in every number (default: the exact count) and `leaves` the numbers compared."""
    total = sum(counts.values()) if total is None else total
    modes = ({1: total} if total else {}) if modes is None else modes
    if mode_rows is None:
        mode_rows = [f"  1: {mine - len(bad)} of {mine} reproduce exactly"] if mine else []
    cur = current if current is not None else (max(counts, key=counts.get) if counts else None)
    n = sum(int(r.split(" of ")[1].split()[0]) for r in rows)
    m = sum(int(r.split(": ")[1].split(" of ")[0]) for r in rows)
    return (header + f"{mine} recorded battles; btSvrVersion counts {counts}; current {cur}\n"
            + "".join(f"  s1 #{i} x.y mode 1 v6: match\n" for i in range(max(0, mine - len(bad)))) + "".join(bad)
            + "by btSvrVersion\n" + "".join(r + "\n" for r in rows) + "by message\n  x.y: 1 of 1 reproduce exactly\n"
            + "by mode\n" + "".join(r + "\n" for r in mode_rows) + f"enumerated by mode {modes}\n"
            + f"{m} of {n} recorded battles reproduce exactly\n"
            + f"{m if deep is None else deep} of {n} recorded battles equal in every number ({leaves} numbers compared)\n"
            + f"played {n} of {total} enumerated battles; not played {total - n}\n"
            + "open lists of 24 or more nodes: 0\n")


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name) / "afk-work"
        (self.work / "captures" / "streams").mkdir(parents=True)
        p = mock.patch.object(packs, "BY_BT_VERSION", {6: "v6"})
        p.start()
        self.addCleanup(p.stop)

    def make(self, name):
        d = packs.folder(name, self.work)
        (d / "igame" / "Src").mkdir(parents=True)
        (d / "igame" / "Pb").mkdir(parents=True)
        (d / "igame" / "Src" / "game_base.luae").write_bytes(b"")
        (d / "igame" / "Pb" / "igame.pbe").write_bytes(b"")
        (d / "keys").mkdir()
        (d / "keys" / "request.key").write_bytes(b"k")
        (d / "igame" / "manifest.json").write_text(f'{{"n": "{name}"}}', encoding="utf-8", newline="\n")
        return d

    def run_all(self, outs, work=None):
        """Run main with run_children patched to give `outs` (name -> (rc, out, err)) in job order."""
        def fake(jobs):
            return [outs[j[0]] for j in jobs]
        buf = io.StringIO()
        with mock.patch.object(replay_all, "run_children", fake), contextlib.redirect_stdout(buf):
            rc = replay_all.main(["--work", str(work or self.work)])
        return rc, buf.getvalue().splitlines()

    def exit_msg(self, outs, work=None):
        with self.assertRaises(SystemExit) as cm:
            self.run_all(outs, work)
        return str(cm.exception)

    def two(self, a=None, b=None):
        counts = {1: 1, 6: 2}
        a = a or child(counts, 1, ["  1: 1 of 1 reproduce exactly"])
        b = b or child(counts, 2, ["  6: 2 of 2 reproduce exactly"])
        return {"hotupdate": (0, a, ""), "v6": (0, b, "")}

    def test_all_match(self):
        self.make("hotupdate"), self.make("v6")
        rc, out = self.run_all(self.two())
        h = packs.manifest_hash(packs.folder("hotupdate", self.work))
        v = packs.manifest_hash(packs.folder("v6", self.work))
        self.assertEqual(out, HEADER.splitlines() + [
            "3 recorded battles; btSvrVersion counts {1: 1, 6: 2}; current 6",
            f"pack hotupdate {h}: 1 of 1 reproduce exactly (btSvrVersion 1)",
            f"pack v6 {v}: 2 of 2 reproduce exactly (btSvrVersion 6)",
            "by btSvrVersion", "  1: 1 of 1 reproduce exactly", "  6: 2 of 2 reproduce exactly",
            "by mode", "  1: 3 of 3 reproduce exactly",
            "3 of 3 recorded battles reproduce exactly",
            "3 of 3 recorded battles equal in every number (0 numbers compared)",
            "played 3 of 3 enumerated battles; not played 0"])
        self.assertEqual(rc, 0)
        self.assertEqual(pr_gate.replay_counts("\n".join(out)), "3 of 3 exact, deep 3 of 3 (current 6: 2 of 2)")

    def test_the_line_of_a_pack_with_a_hotfix_file(self):
        d = self.make("hotupdate")
        self.make("v6")
        (d / "igame" / "manifest.json").write_text('{"build": "hotupdate-1234"}', encoding="utf-8")
        adopt(d)
        outs = self.two()
        line = "hotfix file: plays the battles of btSvrVersion 1; version label equal 1 of 1"
        outs["hotupdate"] = (0, outs["hotupdate"][1] + line + "\n", "")
        rc, out = self.run_all(outs)
        i = next(k for k, x in enumerate(out) if x.startswith("pack hotupdate"))
        self.assertEqual((rc, out[i + 1]), (0, f"  {hotfix.pack_hash(d)} with its {line}"))
        self.assertIn(packs.manifest_hash(d), out[i])
        self.assertEqual(sum("hotfix" in x for x in out), 1)
        self.assertEqual(pr_gate.replay_counts("\n".join(out)), "3 of 3 exact, deep 3 of 3 (current 6: 2 of 2)")

    def test_the_streams_of_the_record_fetches(self):
        self.make("hotupdate"), self.make("v6")
        roots = []

        def fake(jobs):
            roots.extend(j[2] for j in jobs)
            return [self.two()[j[0]] for j in jobs]
        with mock.patch.object(replay_all, "run_children", fake), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                replay_all.main(["--work", str(self.work), "--streams", "records"])
            self.assertEqual(str(e.exception), "replay_all: the work folder has no sessions folder under records")
            (self.work / "records" / "sessions").mkdir(parents=True)
            for argv in (["--streams", "records"], ["--streams", "captures"], []):
                self.assertEqual(replay_all.main(["--work", str(self.work), *argv]), 0)
        self.assertEqual(roots, [self.work / "records" / "sessions"] * 2 + [self.work / "captures" / "streams"] * 4)

    A_ROWS, B_ROWS = ["  1: 1 of 1 reproduce exactly"], ["  6: 2 of 2 reproduce exactly"]

    def deep_line(self, name, old, new):
        """The exit message when the every-number line of pack `name`'s child has `old` replaced by `new`."""
        self.make("hotupdate"), self.make("v6")
        outs = self.two()
        text = outs[name][1]
        self.assertIn(old, text)
        outs[name] = (0, text.replace(old, new), "")
        return self.exit_msg(outs)

    def test_deep_counts_are_summed(self):
        self.make("hotupdate"), self.make("v6")
        a = child({1: 1, 6: 2}, 1, self.A_ROWS, deep=1, leaves=10)
        b = child({1: 1, 6: 2}, 2, self.B_ROWS, deep=2, leaves=20)
        _, out = self.run_all(self.two(a, b))
        i = out.index("3 of 3 recorded battles reproduce exactly")
        self.assertEqual(out[i + 1], "3 of 3 recorded battles equal in every number (30 numbers compared)")

    def test_no_deep_line(self):
        self.assertEqual(self.deep_line("hotupdate", "1 of 1 recorded battles equal in every number (0 numbers compared)\n", ""),
                         "replay_all: pack hotupdate: output does not parse")

    def test_deep_count_above_the_exact_count(self):
        self.make("hotupdate"), self.make("v6")
        b = child({1: 1, 6: 2}, 2, ["  6: 1 of 2 reproduce exactly"], mode_rows=["  1: 1 of 2 reproduce exactly"], deep=2)
        self.assertEqual(self.exit_msg(self.two(b=b)), "replay_all: pack v6: output does not parse")

    def test_deep_line_of_another_number_of_battles(self):
        self.assertEqual(self.deep_line("hotupdate", "1 of 1 recorded battles equal", "1 of 2 recorded battles equal"),
                         "replay_all: pack hotupdate: output does not parse")

    def test_a_match_with_other_numbers_is_listed_under_its_pack(self):
        self.make("hotupdate"), self.make("v6")
        row = "  s1 #0 x.y mode 1 v6: match, 2 numbers differ"
        b = child({1: 1, 6: 2}, 2, self.B_ROWS, bad=[row + "\n"], mode_rows=["  1: 2 of 2 reproduce exactly"], deep=1)
        _, out = self.run_all(self.two(b=b))
        i = next(k for k, l in enumerate(out) if l.startswith("pack v6"))
        self.assertEqual(out[i + 1], row)
        self.assertIn("2 of 3 recorded battles equal in every number (0 numbers compared)", out)

    def test_deep_total_counts_the_battles_of_a_missing_pack(self):
        self.make("hotupdate")
        rc, out = self.run_all({"hotupdate": (0, child({1: 1, 6: 2}, 1, self.A_ROWS, leaves=10), "")})
        self.assertIn("1 of 3 recorded battles equal in every number (10 numbers compared)", out)
        self.assertEqual(rc, 1)

    def test_one_differs(self):
        self.make("hotupdate"), self.make("v6")
        bad = ["  s1 #7 x.y mode 1 v6: differ\n"]
        b = child({1: 1, 6: 2}, 2, ["  6: 1 of 2 reproduce exactly"], bad=bad)
        rc, out = self.run_all(self.two(b=b))
        i = next(k for k, l in enumerate(out) if l.startswith("pack v6"))
        self.assertEqual(out[i + 1], "  s1 #7 x.y mode 1 v6: differ")
        self.assertIn("2 of 3 recorded battles reproduce exactly", out)
        self.assertEqual(rc, 0)

    def test_modes_summed_across_packs(self):
        self.make("hotupdate"), self.make("v6")
        counts, modes = {1: 2, 6: 3}, {11: 3, 17: 2}
        hdr = HEADER.replace("battles 3 (3", "battles 5 (5")
        a = child(counts, 2, ["  1: 2 of 2 reproduce exactly"], modes=modes, header=hdr,
                  mode_rows=["  11: 1 of 1 reproduce exactly", "  17: 1 of 1 reproduce exactly"])
        b = child(counts, 3, ["  6: 2 of 3 reproduce exactly (1 errors)"], modes=modes, header=hdr,
                  mode_rows=["  11: 1 of 2 reproduce exactly (1 errors)", "  17: 1 of 1 reproduce exactly"])
        _, out = self.run_all(self.two(a, b))
        i = out.index("by mode")
        self.assertEqual(out[i:i + 3], ["by mode", "  11: 2 of 3 reproduce exactly (1 errors)",
                                        "  17: 2 of 2 reproduce exactly"])
        self.assertEqual(out[i + 3], "4 of 5 recorded battles reproduce exactly")

    def test_modes_sorted(self):
        self.make("hotupdate"), self.make("v6")
        modes = {96: 1, 11: 1, 20: 1}
        a = child({1: 1, 6: 2}, 1, ["  1: 1 of 1 reproduce exactly"], modes=modes,
                  mode_rows=["  96: 1 of 1 reproduce exactly"])
        b = child({1: 1, 6: 2}, 2, ["  6: 2 of 2 reproduce exactly"], modes=modes,
                  mode_rows=["  20: 1 of 1 reproduce exactly", "  11: 1 of 1 reproduce exactly"])
        _, out = self.run_all(self.two(a, b))
        i = out.index("by mode")
        self.assertEqual([l.split(":")[0].strip() for l in out[i + 1:i + 4]], ["11", "20", "96"])

    def test_error_counts_in_b_not_a(self):
        self.make("hotupdate"), self.make("v6")
        b = child({1: 1, 6: 2}, 2, ["  6: 1 of 2 reproduce exactly (1 errors)"],
                  mode_rows=["  1: 1 of 2 reproduce exactly (1 errors)"])
        _, out = self.run_all(self.two(b=b))
        self.assertIn("  1: 2 of 3 reproduce exactly (1 errors)", out)

    def test_missing_pack_mode_rows(self):
        self.make("hotupdate")
        modes = {1: 1, 5: 2}
        a = child({1: 1, 6: 2}, 1, ["  1: 1 of 1 reproduce exactly"], modes=modes,
                  mode_rows=["  1: 1 of 1 reproduce exactly"])
        rc, out = self.run_all({"hotupdate": (0, a, "")})
        self.assertIn("  1: 1 of 1 reproduce exactly", out)
        self.assertIn("  5: 0 of 2 reproduce exactly (no pack)", out)
        self.assertEqual(rc, 1)

    def test_mode_block_absent(self):
        self.make("hotupdate"), self.make("v6")
        outs = self.two()
        outs["v6"] = (0, outs["v6"][1].replace("by mode\n", ""), "")
        self.assertEqual(self.exit_msg(outs), "replay_all: pack v6: output does not parse")

    def test_mode_rows_must_match_the_rest_of_the_output(self):
        self.make("hotupdate"), self.make("v6")
        for rows in ([], ["  1: 1 of 1 reproduce exactly"], ["  1: 1 of 2 reproduce exactly"],
                     ["  2: 2 of 2 reproduce exactly"]):  # none; wrong count; wrong total; a mode not enumerated
            b = child({1: 1, 6: 2}, 2, ["  6: 2 of 2 reproduce exactly"], mode_rows=rows)
            self.assertEqual(self.exit_msg(self.two(b=b)), "replay_all: pack v6: output does not parse", rows)

    def test_error_row_carried(self):
        self.make("hotupdate"), self.make("v6")
        b = child({1: 1, 6: 2}, 2, ["  6: 1 of 2 reproduce exactly (1 errors)"],
                  mode_rows=["  1: 1 of 2 reproduce exactly (1 errors)"])
        _, out = self.run_all(self.two(b=b))
        self.assertIn("  6: 1 of 2 reproduce exactly (1 errors)", out)

    def test_missing_pack_with_battles(self):
        self.make("hotupdate")
        a = child({1: 1, 6: 2}, 1, ["  1: 1 of 1 reproduce exactly"])
        rc, out = self.run_all({"hotupdate": (0, a, "")})
        self.assertIn("pack v6: MISSING (packs/v6 in the work folder); 2 battles not played (btSvrVersion 6)", out)
        self.assertIn("  6: 0 of 2 reproduce exactly (no pack)", out)
        self.assertIn("1 of 3 recorded battles reproduce exactly", out)
        self.assertEqual(out[-1], "played 1 of 3 enumerated battles; not played 2 (no pack: v6)")
        self.assertEqual(rc, 1)

    def test_missing_pack_without_battles(self):
        self.make("hotupdate")
        a = child({1: 1}, 1, ["  1: 1 of 1 reproduce exactly"], header=HEADER.replace("battles 3 (3", "battles 1 (1"))
        rc, out = self.run_all({"hotupdate": (0, a, "")})
        self.assertIn("pack v6: MISSING (packs/v6 in the work folder); 0 battles not played", out)
        self.assertEqual(out[-1], "played 1 of 1 enumerated battles; not played 0")
        self.assertEqual(rc, 0)

    def test_default_missing(self):
        self.make("v6")
        b = child({1: 1, 6: 2}, 2, ["  6: 2 of 2 reproduce exactly"])
        rc, out = self.run_all({"v6": (0, b, "")})
        self.assertIn("pack hotupdate: MISSING (afk-work-hotupdate beside the work folder); 1 battles not played "
                      "(btSvrVersion 1)", out)
        self.assertEqual(out[-1], "played 2 of 3 enumerated battles; not played 1 (no pack: hotupdate)")
        self.assertEqual(rc, 1)

    def test_no_pack(self):
        msg = self.exit_msg({})
        self.assertIn("hotupdate", msg)
        self.assertIn("v6", msg)

    def test_child_fails(self):
        self.make("hotupdate"), self.make("v6")
        outs = self.two()
        outs["v6"] = (1, "", "something\n--captures: no gate\n\n")
        msg = self.exit_msg(outs)
        self.assertIn("pack v6", msg)
        self.assertIn("--captures: no gate", msg)

    def test_pack_without_key_is_missing(self):
        self.make("hotupdate"), self.make("v6")
        (packs.folder("v6", self.work) / "keys" / "request.key").unlink()
        a = child({1: 1, 6: 2}, 1, ["  1: 1 of 1 reproduce exactly"])
        rc, out = self.run_all({"hotupdate": (0, a, "")})
        self.assertIn("pack v6: MISSING (packs/v6 in the work folder); 2 battles not played (btSvrVersion 6)", out)
        self.assertEqual(rc, 1)

    def test_child_played_wrong_battles(self):
        self.make("hotupdate"), self.make("v6")
        counts = {1: 52, 6: 18}
        hdr = HEADER.replace("battles 3 (3", "battles 70 (70")
        a = child(counts, 52, ["  1: 52 of 52 reproduce exactly"], header=hdr)
        b = child(counts, 18, ["  6: 18 of 18 reproduce exactly"], header=hdr)
        _, out = self.run_all(self.two(a, b))
        self.assertIn("70 of 70 recorded battles reproduce exactly", out)
        # hotupdate child played 18 of its 52 only
        a2 = child(counts, 18, ["  1: 18 of 18 reproduce exactly"], header=hdr, total=70)
        msg = self.exit_msg(self.two(a2, b))
        self.assertEqual(msg, "replay_all: pack hotupdate did not play exactly its own battles")
        # v6 child reports the wrong version row
        b2 = child(counts, 18, ["  1: 18 of 18 reproduce exactly"], header=hdr)
        self.assertIn("pack v6", self.exit_msg(self.two(a, b2)))

    def test_child_error_line_has_no_absolute_path(self):
        self.make("hotupdate"), self.make("v6")
        outs = self.two()
        outs["v6"] = (1, "", "error: cannot open /Volumes/x/afk-work/keys/request.key now\n")
        msg = self.exit_msg(outs)
        self.assertNotIn("/Volumes", msg)
        self.assertIn("request.key", msg)

    def test_runs_as_script(self):
        import subprocess
        p = subprocess.run([sys.executable, "-I", str(Path(replay_all.__file__)), "--work", "/nonexistent"],
                           capture_output=True, text=True)
        self.assertIn("replay_all: the work folder is not a folder", p.stderr)

    def test_no_total_line(self):
        self.make("hotupdate"), self.make("v6")
        outs = self.two()
        outs["v6"] = (0, outs["v6"][1].replace("2 of 2 recorded battles reproduce exactly\n", ""), "")
        self.assertTrue(self.exit_msg(outs).startswith("replay_all:"))

    def test_headers_differ(self):
        self.make("hotupdate"), self.make("v6")
        b = child({1: 1, 6: 2}, 2, ["  6: 2 of 2 reproduce exactly"], header=HEADER.replace("2 folders", "9 folders"))
        msg = self.exit_msg(self.two(b=b))
        self.assertIn("hotupdate", msg)
        self.assertIn("v6", msg)

    def test_zero_battles(self):
        self.make("hotupdate"), self.make("v6")
        h = "captures: 1 folders, 0 connections: gate 1\ngate streams with battles: 0 of 1; battles 0 (0 distinct)\n"
        a = child({}, 0, [], header=h)
        b = child({}, 0, [], header=h)
        rc, out = self.run_all(self.two(a, b))
        self.assertIn("0 recorded battles; btSvrVersion counts {}; current None", out)
        self.assertIn("0 of 0 recorded battles reproduce exactly", out)
        self.assertIn("pack v6 " + packs.manifest_hash(packs.folder("v6", self.work)) + ": 0 of 0 reproduce exactly (no battle)",
                      out)
        self.assertEqual(rc, 0)

    def test_bad_work(self):
        self.assertNotIn("/", self.exit_msg({}, work=Path(self.tmp.name) / "nope"))
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        self.assertNotIn("/", self.exit_msg({}, work=empty))

    def test_real_child_environment(self):
        self.make("hotupdate"), self.make("v6")
        script = Path(self.tmp.name) / "child.py"
        script.write_text("import os, sys\nprint(' '.join(sys.argv[1:]))\nprint(os.environ['GAMELAB_WORK_DIR'])\n",
                          encoding="utf-8", newline="\n")
        root = self.work / "captures" / "streams"
        with mock.patch.object(replay_all, "CHILD", [sys.executable, str(script)]), \
                mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": "/elsewhere"}):
            rc, so, _ = replay_all.run_child("v6", packs.folder("v6", self.work), root, self.work)
        self.assertEqual(rc, 0)
        self.assertEqual(so.splitlines(), [f"--captures --root {root} --pack v6 --main {self.work}",
                                           str(packs.folder("v6", self.work))])

    def test_the_children_are_told_the_main_work_folder(self):
        self.make("hotupdate"), self.make("v6")
        told = []

        def fake(jobs):
            told.extend(j[3] for j in jobs)
            return [self.two()[j[0]] for j in jobs]
        with mock.patch.object(replay_all, "run_children", fake), contextlib.redirect_stdout(io.StringIO()):
            replay_all.main(["--work", str(self.work)])
        self.assertEqual(told, [self.work] * 2)

    def test_registry(self):
        with mock.patch.object(packs, "BY_BT_VERSION", {125010: "v125010"}), \
                mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}):
            self.assertEqual(packs.names(), ["hotupdate", "v125010"])


if __name__ == "__main__":
    unittest.main()
