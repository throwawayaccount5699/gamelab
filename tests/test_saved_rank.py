"""OPT-65: a result saved before the time key ranks as it did (maintainer decision 3: saved results stay as they are).

`reference` is `tools.stage_pngs.winners` as it was before OPT-65: it compares an artifact row and
sorts by (wins, damage). The readers now use `gamelab.sim.search_key.row_key`, which is (wins, damage) for a row
without `ms`, so for every document saved without the time both must give the same teams, in the same order, with the
same value in every field the reference has. WEB-14 added what the row itself says: `pets`, and the squares of a ranking
row that names them. `added` holds those to the row, so they cannot contradict the reference.

Synthetic: hand-made documents (ties, placed rows, artifact rows), and one timed document on which the reference and
the reader differ, so the comparison is not empty.

Real data (skips without saved results): every stage document `gamelab.web.data.saved_entries` reads in the lineup
folders (`tools.frontier.lineup_dirs()`) and in each folder `WORK/modes/<name>/`. A property, never a snapshot:
`saved stage documents that rank as before: N of M`, N == M. A document of a file saved with the time key
(`inputs.key` "time") is new, not "saved before": it is counted on its own line and not compared.
"""
import unittest

from gamelab.sim import search_key


def _same_team(a, b):
    return sorted(a) == sorted(b)


def reference(stage_doc, min_wins=1):
    """tools.stage_pngs.winners before OPT-65, unchanged: (wins, damage) decides."""
    out = []
    for r in stage_doc["ranking"]:
        w = {"team": r["team"], "order": r["team"], "slots": None, "artifact": None, "level": None, "wins": r["wins"],
             "seeds": r["seeds"], "damage": r["damage"]}
        p = next((p for p in stage_doc.get("placed", []) if _same_team(p["team"], r["team"])), None)
        if p:
            w.update(order=p["order"], slots=p.get("slots"), wins=p["wins"], damage=p["damage"])
            a = next((a for a in stage_doc.get("artifacts", []) if a["order"] == p["order"]), None)
            for c in (a["ranking"] if a else []):
                if (c["wins"], c["damage"]) > (w["wins"], w["damage"]):
                    w.update(artifact=c["artifact"], level=c["level"], wins=c["wins"], damage=c["damage"])
        if w["wins"] >= min_wins:
            out.append(w)
    out.sort(key=lambda w: (-w["wins"], -w["damage"]))
    for i, w in enumerate(out, 1):
        w["rank"] = i
    return out


def outcome(fn, doc, min_wins=0):
    """What `fn` gives for a document: its list, or the name of the exception it raises (an unusable document must
    stay unusable in the same way)."""
    try:
        return fn(doc, min_wins)
    except Exception as e:  # noqa: BLE001 - the kind of failure is the thing compared
        return type(e).__name__


def added(doc, want, got):
    """What `got` has beyond `want` (WEB-14), or None when it is not exactly what the winner's own row says: `pets` of the
    placed row (else the ranking row) if it has them, and the squares of a ranking row whose team was not placed. The
    squares of a placed row are the reference's own. A pet stands on one of the squares of its row."""
    out = {}
    for w, g in zip(want, got, strict=True):
        placed = next((p for p in doc.get("placed", []) if _same_team(p["team"], w["team"])), None)
        source = placed or next(r for r in doc["ranking"] if r["team"] == w["team"])
        new = {k: source[k] for k in ("pets",) if k in source}
        if not placed and source.get("slots") is not None:
            new["slots"] = source["slots"]
        slots = source.get("slots")
        if g != {**w, **new} or (slots and any(p["slot"] not in slots for p in new.get("pets", ()))):
            return None
        for k in new:
            out[k] = out.get(k, 0) + 1
    return out


def as_before(fn, doc, min_wins=0):
    """Whether `fn` gives what the reference gives, but for the fields of `added`."""
    want, got = outcome(reference, doc, min_wins), outcome(fn, doc, min_wins)
    if isinstance(want, str) or isinstance(got, str):
        return got == want
    return len(got) == len(want) and added(doc, want, got) is not None


def row(team, wins, damage, seeds=3, **more):
    return {"team": list(team), "wins": wins, "seeds": seeds, "damage": damage, **more}


# no `ms` anywhere: ties on (wins, damage), a placed row that lowers the score, artifact rows above, equal and below
UNTIMED = {
    "ranking": [row([1, 2], 3, 30), row([3, 4], 2, 90), row([5, 6], 0, 99), row([7, 8], 2, 10), row([9, 10], 3, 30),
                row([11, 12], 2, 90), row([13, 14], 2, 90)],
    "placed": [row([1, 2], 3, 40, order=[2, 1], slots=[9, 13]), row([4, 3], 3, 95, order=[4, 3]),
               row([7, 8], 1, 500, order=[8, 7])],
    "artifacts": [{"order": [4, 3], "ranking": [{"artifact": 8005, "level": 25, "wins": 3, "damage": 100},
                                                {"artifact": 8001, "level": 9, "wins": 1, "damage": 1}]},
                  {"order": [2, 1], "ranking": [{"artifact": 8002, "level": 3, "wins": 3, "damage": 40}]}],
}


def readers():
    from gamelab.web import data
    from tools import stage_pngs
    return stage_pngs.winners, data.winners


class Synthetic(unittest.TestCase):
    def test_a_document_without_ms_gives_the_same_order_and_fields(self):
        for fn in readers():
            for mw in (0, 1, 2, 3, 4):
                got = fn(UNTIMED, mw)
                self.assertEqual(got, reference(UNTIMED, mw))
                self.assertTrue(all("ms" not in w for w in got))
        want = [(1, [4, 3], 8005, 3, 100), (2, [2, 1], None, 3, 40), (3, [9, 10], None, 3, 30),
                (4, [11, 12], None, 2, 90), (5, [13, 14], None, 2, 90),  # a tie keeps the ranking's order
                (6, [8, 7], None, 1, 500), (7, [5, 6], None, 0, 99)]
        self.assertEqual([(w["rank"], w["order"], w["artifact"], w["wins"], w["damage"])
                          for w in readers()[0](UNTIMED, 0)], want)

    def test_an_unusable_document_fails_the_same_way(self):
        for doc in ({}, {"ranking": [{"team": [1]}]}, {"ranking": 3}, None,
                    {"ranking": [row([1], 1, 1)], "placed": [{"team": [1]}]}):
            want = outcome(reference, doc)
            self.assertIsInstance(want, str)
            for fn in readers():
                self.assertEqual(outcome(fn, doc), want, doc)

    def test_the_reference_is_the_old_key_and_differs_on_a_timed_document(self):
        timed = {"ranking": [row([1, 2], 3, 900, ms=240000), row([3, 4], 3, 100, ms=90000)]}
        self.assertEqual([w["team"] for w in reference(timed)], [[1, 2], [3, 4]])
        for fn in readers():
            self.assertEqual([w["team"] for w in fn(timed)], [[3, 4], [1, 2]])

    def test_only_what_the_row_says_may_be_added(self):
        pets = [{"tid": 71, "slot": 13, "row": 1}]
        doc = {"ranking": [row([1, 2], 3, 30, slots=[1, 2], pets=[]), row([3, 4], 2, 20, slots=[5, 6], pets=[]),
                           row([5, 6], 1, 10)],
               "placed": [row([1, 2], 3, 40, order=[2, 1], slots=[9, 13], pets=pets)]}
        want = reference(doc, 0)
        for fn in readers():
            got = fn(doc, 0)
            self.assertTrue(as_before(fn, doc))
            self.assertEqual(added(doc, want, got), {"pets": 2, "slots": 1})
            self.assertEqual([(w["slots"], w.get("pets")) for w in got], [([9, 13], pets), ([5, 6], []), (None, None)])
            for i, change in ((0, {"slots": [13, 9]}), (0, {"slots": [1, 2]}), (0, {"order": [1, 2]}), (0, {"pets": []}),
                              (0, {"damage": 30}), (1, {"slots": [6, 5]}), (1, {"slots": None}), (1, {"wins": 3}),
                              (2, {"slots": [7, 8]}), (2, {"pets": []}), (2, {"other": 1})):
                wrong = [{**w, **change} if n == i else w for n, w in enumerate(got)]
                self.assertFalse(as_before(lambda *_a, wrong=wrong: wrong, doc), (i, change))
            for wrong in (got[::-1], got[:2], [*got, got[2]], "KeyError"):
                self.assertFalse(as_before(lambda *_a, wrong=wrong: wrong, doc))
            self.assertFalse(as_before(lambda *_a: [{k: v for k, v in w.items() if k != "pets"} for w in got], doc))
        outside = {**doc, "placed": [{**doc["placed"][0], "pets": [{"tid": 71, "slot": 4, "row": 1}]}]}
        self.assertFalse(as_before(readers()[0], outside))


class Saved(unittest.TestCase):
    def test_every_saved_stage_document_ranks_as_before(self):
        from gamelab import paths
        from gamelab.web import data
        from tools import frontier
        modes = paths.work_dir() / "modes"
        folders = list(frontier.lineup_dirs())
        folders += sorted(d for d in (modes.iterdir() if modes.is_dir() else ()) if d.is_dir())
        same = total = timed = 0
        differ = []
        for folder in folders:
            for e in data.saved_entries(folder)[0]:
                if e["inputs"].get("key") == search_key.KEY_TIME:
                    timed += 1
                    continue
                total += 1
                if all(as_before(fn, e["doc"]) for fn in readers()):
                    same += 1
                elif len(differ) < 5:
                    differ.append(f"{folder.name}/{e['file']} stage {e['stage']}")
        if not total:
            self.skipTest(f"no saved stage document in {len(folders)} folders of {paths.work_dir()}")
        print(f"\nsaved stage documents that rank as before: {same} of {total}")
        if timed:
            print(f"saved with the time key, not compared: {timed}")
        self.assertEqual(same, total, differ)


if __name__ == "__main__":
    unittest.main()
