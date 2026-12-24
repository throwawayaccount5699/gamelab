"""tools.catalog_doc on a hand-built doc, plus the committed docs/protocol/messages.md (no game files needed)."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from tools import catalog_doc as cd

HEAD = "| ID | Name | Dir | Pair | Feature | Status | Evidence |\n|---|---|---|---|---|---|---|\n"


def row(i, d, status, ev="`x.proto`"):
    return f"| `{i}` | `a.b` (`msg.Empty`) | {d} | `{i}` | a | {status} | {ev} |\n"


def doc(*rs, totals=None):
    t = totals if totals is not None else cd.totals_paragraph(cd.counts(cd.rows(HEAD + "".join(rs))), "2026-01-02")
    return "# T\n\n" + t + "\n\n" + HEAD + "".join(rs) + "\n## More\n\ntext\n"


R = (row("1/1", "C→S", "SCHEMA"), row("1/1", "S→C", "SCHEMA"), row("2/1", "C→S", "IMPLEMENTED", "`y`"),
     row("push/3", "push", "SEEN"))


class CatalogDocTest(unittest.TestCase):
    def test_same_id_two_directions(self):
        rs = cd.rows(doc(*R))
        self.assertEqual([(r.id, r.direction) for r in rs][:2], [("1/1", "C→S"), ("1/1", "S→C")])
        c = cd.counts(rs)
        self.assertEqual((c["rows"], c["dir"]["C→S"], c["status"]["SCHEMA"]), (4, 2, 2))

    def test_promote_statuses_and_marker(self):
        t = doc(*R)
        out = cd.promote(t, {("1/1", "C→S"): "decoded: 2 frames in 1 captures (first: a 001 up #0)",
                             ("2/1", "C→S"): "decoded: 1 frames in 1 captures (first: a 001 up #1)",
                             ("push/3", "push"): "decoded: 1 frames in 1 captures (first: a 002 dn #0)"})
        st = {(r.id, r.direction): r.status for r in cd.rows(out)}
        self.assertEqual(st[("1/1", "C→S")], "DECODED")
        self.assertEqual(st[("1/1", "S→C")], "SCHEMA")
        self.assertEqual(st[("2/1", "C→S")], "IMPLEMENTED")
        self.assertEqual(st[("push/3", "push")], "DECODED")
        self.assertIn("`y`; decoded: 1 frames", out)
        self.assertEqual(len(out.split("\n")), len(t.split("\n")))
        # only the touched lines differ
        diff = [i for i, (a, b) in enumerate(zip(t.split("\n"), out.split("\n"))) if a != b]
        self.assertEqual(len(diff), 3)

    def test_existing_marker_replaced_not_doubled(self):
        t = doc(row("1/1", "C→S", "DECODED", "`x`; decoded: 1 frames in 1 captures (first: a 001 up #0)"))
        out = cd.promote(t, {("1/1", "C→S"): "decoded: 5 frames in 2 captures (first: a 001 up #0)"})
        self.assertEqual(out.count("decoded:"), 1)
        self.assertIn("5 frames in 2", out)

    def test_old_and_new_markers_are_both_read_back(self):
        old = "`x`; decoded: 1 frames in 1 captures"
        t = doc(row("1/1", "C→S", "DECODED", old), row("1/1", "S→C", "DECODED", "`x`; decoded: yes"),
                row("2/1", "C→S", "IMPLEMENTED", old))
        out = cd.promote(t, {(r.id, r.direction): "decoded: yes" for r in cd.rows(t)})
        self.assertEqual([r.cells[6] for r in cd.rows(out)], ["`x`; decoded: yes"] * 3)
        self.assertEqual([r.status for r in cd.rows(out)], [r.status for r in cd.rows(t)])

    def test_committed_catalog_reads_and_says_no_count(self):
        """No game files: the committed catalog parses, its Totals agree, and no marker holds a number."""
        text = cd.DEFAULT_PATH.read_text(encoding="utf-8")
        self.assertTrue(cd.totals_agree(text))
        marks = [r.cells[6] for r in cd.rows(text) if "; decoded: " in r.cells[6]]
        self.assertTrue(marks)
        self.assertEqual([m for m in marks if not m.endswith("; decoded: yes")], [])

    def test_idempotent_and_empty(self):
        t = doc(*R)
        m = {("1/1", "C→S"): "decoded: 2 frames in 1 captures (first: a 001 up #0)"}
        once = cd.promote(t, m)
        self.assertEqual(cd.promote(once, m), once)
        self.assertEqual(cd.promote(t, {}), t)

    def test_thousands_separators(self):
        c = {"rows": 3034, "dir": {"C→S": 1446, "S→C": 1441, "push": 147}, "status": {"SCHEMA": 3006}}
        p = cd.totals_paragraph(c, "2026-12-09")
        self.assertIn("3,034 table rows (1,446 C→S, 1,441 S→C, 147 push), 3,006 SCHEMA", p)

    def test_set_totals_roundtrip(self):
        t = doc(*R, totals="Totals: old.")
        self.assertFalse(cd.totals_agree(t))
        out = cd.set_totals(t, cd.counts(cd.rows(t)), "2026-03-04")
        self.assertTrue(cd.totals_agree(out))
        self.assertIn("2026-03-04", out)
        self.assertEqual(cd.set_totals(out, cd.counts(cd.rows(out)), "2026-03-04"), out)
        self.assertTrue(out.endswith("## More\n\ntext\n"))

    def test_reject_cells(self):
        with self.assertRaisesRegex(ValueError, "line 8.*6 cells"):
            cd.rows(doc(*R, ) .replace("| a | SCHEMA | `x.proto` |\n", "| SCHEMA | `x.proto` |\n", 1))

    def test_reject_status(self):
        with self.assertRaisesRegex(ValueError, "BOGUS"):
            cd.rows(doc(row("1/1", "C→S", "BOGUS")))

    def test_reject_duplicate(self):
        with self.assertRaisesRegex(ValueError, "duplicate row .*1/1"):
            cd.rows(doc(row("1/1", "C→S", "SCHEMA"), row("1/1", "C→S", "SCHEMA")))

    def test_reject_unknown_key(self):
        with self.assertRaisesRegex(ValueError, "9/9"):
            cd.promote(doc(*R), {("9/9", "C→S"): "decoded: x"})

    def test_reject_no_totals(self):
        with self.assertRaisesRegex(ValueError, "Totals"):
            cd.set_totals("# T\n\n" + HEAD + "".join(R), cd.counts(cd.rows(HEAD + "".join(R))), "2026-01-01")

    def test_cli_fix_totals(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.md"
            p.write_text(doc(*R, totals="Totals: old."), encoding="utf-8", newline="\n")
            with contextlib.redirect_stdout(io.StringIO()) as o:
                self.assertEqual(cd.main([str(p)]), 1)
                self.assertIn("DISAGREES", o.getvalue())
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    cd.main([str(p), "--fix-totals"])
                with self.assertRaises(SystemExit):
                    cd.main([str(p), "--fix-totals", "--as-of", "9 Dec"])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cd.main([str(p), "--fix-totals", "--as-of", "2026-05-06"]), 0)
            self.assertTrue(cd.totals_agree(p.read_text(encoding="utf-8")))

    def test_committed_doc(self):
        text = cd.DEFAULT_PATH.read_text(encoding="utf-8")
        rs = cd.rows(text)
        self.assertTrue(rs)
        self.assertTrue(all(len(r.cells) == 7 for r in rs))
        self.assertTrue(cd.totals_agree(text), "the Totals paragraph and the table disagree")


if __name__ == "__main__":
    unittest.main()
