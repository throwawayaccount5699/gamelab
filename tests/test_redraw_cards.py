"""tools.redraw_cards on hand-made data: made-up ids, a fake site, no battle, no game data."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

from tests.test_card_rules import rec, tables
from tools import redraw_cards as rc
from tools import stage_pngs
from tools import share_card

T = tables()
for _t, _row in T["unit"].items():  # heroes 1 to 3 and their second units are of camp 1; 12 and 22 are its pet units
    _row["camp"] = int(_t not in ("12", "22"))
T.update(camp_pet={"1": [12, 0]}, pets_num={"4": 0})
SQUARES = {str(i): [i % 4, 2 + i // 4] for i in range(1, 14)}
TEAM = {"source": "battle", "login_ms": None, "logins": 0, "why": "", "what_if": False,
        "heroes": {1: rec(tid=1, gemIDs=[5, 6, 7]), 2: rec(tid=2), 3: rec(tid=3)}}


def winner(order=(1,), slots=None, artifact=None, level=None, rank=1, wins=3, seeds=3):
    return {"team": list(order), "order": list(order), "slots": slots, "artifact": artifact, "level": level, "wins": wins,
            "seeds": seeds, "damage": 9e12, "rank": rank}


def doc_of(*order):
    return {"rule": 4, "ranking": [{"team": list(order), "wins": 3, "seeds": 3, "damage": 9e12}]}


def ctx(enemies=True, templates=None, pets=(), need=1):
    """`pets`: the pet units the rule gives a team with `need` units of camp 1; () a rule without camp pets."""
    t = dict(T, camp_pet={"1": [*pets, 0][:2]}, pets_num={"4": need}) if pets else T
    return rc.Ctx(t, SQUARES, object(), {5: [{"tid": 2, "cell": [3, 1]}]} if enemies else {}, {5: (3, "3-1")},
                  templates if templates is not None else {"h": {"hero_slots": [4, 5, 6], "pets": [(12, 9)],
                                                                 "pet_start": [13, 12], "artifact": (900, 7)}})


def entry(**inputs):
    return {"file": "5-abc.json", "stage": 5, "inputs": {"template_hash": "h", **inputs}, "doc": doc_of(1)}


def match(verdict="matched", units=None, template=None):
    return {"verdict": verdict, "units": units, "hero_blobs": None, "template": template}


def pic(c, w=None, m=None, e=None, team=TEAM):
    with mock.patch("gamelab.web.levels.team", return_value=team):
        return rc.picture(c, 5, e or entry(), w or winner(), m or match(units=[["hero", 1, 4], ["sub", 11, 5]]))


class TemplatesReader(unittest.TestCase):
    def read(self, units):
        data = mock.MagicMock()
        data.self.players = [mock.MagicMock(fairies=[])]
        with tempfile.TemporaryDirectory() as d, mock.patch("gamelab.server.codec.request_key"), \
                mock.patch("gamelab.sim.host.pool"), mock.patch("gamelab.sim.host.lua_shape", return_value={"slotUnits": units}), \
                mock.patch("tools.lineup.template_hash", return_value="h"), \
                mock.patch("tools.lineup.scan_captures", return_value=([], [(0, 0, d, 0, mock.MagicMock(), data)], None)):
            return rc._templates_reader(d, d)()["h"]

    def test_pet_start_is_the_templates_own_squares_else_the_highest_free(self):
        hero = {"slotID": 13, "unitKey": {"player": {"uid": 1, "hid": 1}}}
        pet = {"slotID": 9, "unitKey": {"campPet": {"tid": 12}}}
        second = {"slotID": 4, "unitKey": {"subordinate": {"tid": 22, "superior": {"campPet": {"tid": 12}}}}}
        self.assertEqual([self.read(u)["pet_start"] for u in ([hero, pet, second], [hero, pet], [hero])],
                         [(9, 4), (9, 12), (12, 11)])
        self.assertEqual((self.read([hero])["pets"], self.read([hero, pet, second])["pets"]), ([], [(12, 9), (22, 4)]))


class Picture(unittest.TestCase):
    def test_matched_uses_stored_units_and_squares(self):
        card, info = pic(ctx(pets=(12,)), m=match(units=[["hero", 1, 4], ["sub", 11, 5], ["pet", 12, 9]]))
        self.assertEqual([(u["kind"], u["cell"]) for u in card["units"]],
                         [("hero", SQUARES["4"]), ("sub", SQUARES["5"]), ("pet", SQUARES["9"])])
        self.assertEqual((info["squares"], info["pets"], info["records"], info["subs"], info["subs_unsaved"]),
                         ("battle", "battle", "battle", 1, 0))
        self.assertEqual(card["sources"], {"squares": "battle", "records": "battle"})
        self.assertEqual(len(card["squares"]), 13)

    def test_winner_slots_give_hero_and_second_unit_squares(self):
        card, info = pic(ctx(), w=winner(slots=[4, 6]), m=match("no run"))
        self.assertEqual([(u["kind"], u["slot"]) for u in card["units"]], [("hero", 4), ("sub", 6)])
        self.assertEqual((info["squares"], info["subs_unsaved"]), ("winner", 0))

    def test_template_squares_and_second_unit_not_saved(self):
        card, info = pic(ctx(), m=match("no run"))
        self.assertEqual([(u["kind"], u["slot"], u["cell"]) for u in card["units"]],
                         [("hero", 4, SQUARES["4"]), ("sub", None, None)])
        self.assertEqual((info["squares"], info["subs"], info["subs_unsaved"], info["pets"]), ("template", 1, 1, "none"))

    def test_template_pets_only_when_the_rule_has_camp_pets(self):
        card, info = pic(ctx(pets=(12,)), m=match("no run"))
        self.assertEqual([(u["kind"], u["tid"], u["slot"]) for u in card["units"] if u["kind"] == "pet"], [("pet", 12, 9)])
        self.assertEqual(info["pets"], "template")

    def test_artifact_winner_then_run_then_template(self):
        self.assertEqual(pic(ctx(), w=winner(artifact=800, level=3), m=match("no run"))[0]["artifact"]["id"], 800)
        self.assertEqual(pic(ctx(), m=match("no run", template=(801, 4)))[0]["artifact"]["id"], 801)
        self.assertEqual(pic(ctx(), m=match("no run"))[0]["artifact"]["id"], 900)

    def test_footer_texts(self):
        self.assertEqual(rc.footer({"source": "battle", "login_ms": None}), "Levels as played")
        self.assertEqual(rc.footer({"source": "login", "login_ms": 1_700_000_000_000}), "Levels as of 14 Nov 2023")
        self.assertIn("newest login", rc.footer({"source": "newest", "login_ms": 1_700_000_000_000}))
        self.assertIn("not saved", rc.footer({"source": "newest", "login_ms": None}))

    def test_title_and_result(self):
        card, _ = pic(ctx())
        self.assertEqual((card["title"], card["result"]), ("Stage 3-1", {"line": 3, "wins": 3, "seeds": 3, "damage": 9e12}))

    def test_each_skip_reason(self):
        cases = {
            "no_enemies": lambda: pic(ctx(enemies=False)),
            "what_if": lambda: pic(ctx(), e=entry(what_if=[{"x": 1}])),
            "no_record": lambda: pic(ctx(), team={**TEAM, "heroes": {}}),
            "no_template": lambda: pic(ctx(templates={}), m=match("no run")),
            "too_many_heroes": lambda: pic(ctx(), w=winner(order=(1, 2, 3, 3)), m=match("no run"),
                                           team={**TEAM, "heroes": {**TEAM["heroes"]}}),
            "card_error": lambda: pic(ctx(), team={**TEAM, "heroes": {1: rec(tid=1, gemIDs=[999, 6, 7])}}),
            "pets_unknown": lambda: pic(ctx(), m=match(units=[["hero", 1, 4], ["sub", 999, 5]])),
        }
        for reason, fn in cases.items():
            with self.subTest(reason), self.assertRaises(rc.Skip) as cm:
                fn()
            self.assertEqual(cm.exception.reason, reason)

    def test_slot_missing_from_the_squares_row_is_a_skip_for_every_kind(self):
        for units in ([["hero", 1, 99]], [["hero", 1, 4], ["sub", 11, 99]], [["hero", 1, 4], ["pet", 12, 99]]):
            with self.subTest(units=units), self.assertRaises(rc.Skip) as cm:
                pic(ctx(pets=(12,) if units[-1][0] == "pet" else ()), m=match(units=units))
            self.assertEqual(cm.exception.reason, "no_square")
        with self.assertRaises(rc.Skip) as cm:  # a template hero square
            pic(ctx(templates={"h": {"hero_slots": [99], "pets": [], "artifact": None}}), m=match("no run"))
        self.assertEqual(cm.exception.reason, "no_square")

    def test_winner_slots_follow_full_slots_heroes_subs_then_pet_squares(self):
        c = ctx(pets=(12, 22), templates={"h": {"hero_slots": [4], "pets": [(12, 9), (22, 10)], "artifact": None}})
        # hero 1 (one second unit in its config): heroes, subordinates, then the pet and its subordinate
        card, info = pic(c, w=winner(slots=[4, 6, 2, 3]), m=match("no run"))
        got = [(u["kind"], u["tid"], u["slot"]) for u in card["units"]]
        self.assertEqual(got, [("hero", 1, 4), ("sub", 11, 6), ("pet", 12, 2), ("pet", 22, 3)])
        # without the pet part of the slots the pets stand on their template squares
        card, _ = pic(c, w=winner(slots=[4, 6]), m=match("no run"))
        self.assertEqual([(u["tid"], u["slot"]) for u in card["units"] if u["kind"] == "pet"], [(12, 9), (22, 10)])

    def test_every_subordinate_of_a_hero_is_fielded(self):  # OPT-58
        # unit 3 has two entries in its config (21, 22): both are units, one square each
        recs = {**TEAM, "heroes": {3: rec(tid=3)}}
        card, info = pic(ctx(), w=winner(order=(3,), slots=[4, 6, 7]), m=match("no run"), team=recs)
        self.assertEqual([(u["kind"], u["tid"], u["slot"]) for u in card["units"]],
                         [("hero", 3, 4), ("sub", 21, 6), ("sub", 22, 7)])
        self.assertEqual(len({u["label"] for u in card["units"] if u["kind"] == "sub"}), 2)  # distinct labels
        self.assertEqual(rc.second_units([3], [4, 6, 7], T), [(21, 6), (22, 7)])
        # one-unit heroes as before; only heroes that have one count
        self.assertEqual(rc.second_units([3, 2, 1], [4, 5, 6, 7, 8, 9], T), [(21, 7), (22, 8), (11, 9)])
        self.assertEqual(rc.second_units([2, 1], [4, 5, 6], T), [(11, 6)])
        self.assertEqual(rc.second_units([3], None, T), [(21, None), (22, None)])

    def test_hero_with_two_units_before_a_one_unit_hero_and_the_pets(self):  # OPT-58 review
        # winner order (3, 1, 2): units 21, 22 of hero 3, then 11 of hero 1; slots = heroes, units, pet, pet subordinate
        c = ctx(pets=(12, 22), templates={"h": {"hero_slots": [4], "pets": [(12, 9), (22, 10)], "artifact": None}})
        recs = {**TEAM, "heroes": {3: rec(tid=3), 1: rec(tid=1), 2: rec(tid=2)}}
        card, _ = pic(c, w=winner(order=(3, 1, 2), slots=[4, 5, 3, 6, 7, 8, 2, 1]), m=match("no run"), team=recs)
        got = [(u["kind"], u["tid"], u["slot"]) for u in card["units"]]
        self.assertEqual(got[3:6], [("sub", 21, 6), ("sub", 22, 7), ("sub", 11, 8)])
        self.assertEqual([(t, s) for k, t, s in got if k == "pet"], [(12, 2), (22, 1)])  # the winner's pet squares

    def test_a_template_pet_square_missing_from_the_squares_row_is_a_skip(self):
        c = ctx(pets=(12,), templates={"h": {"hero_slots": [4], "pets": [(12, 99)], "artifact": None}})
        with self.assertRaises(rc.Skip) as cm:
            pic(c, m=match("no run"))
        self.assertEqual(cm.exception.reason, "no_square")

    # WEB-14: the pet the rule gives the team, on the squares it was played on
    NEW = {"pet_search": "none"}

    def pets_of(self, c, **kw):
        card, info = pic(c, **kw)
        return info["pets"], [(u["tid"], u["slot"], u["cell"]) for u in card["units"] if u["kind"] == "pet"]

    def unknown(self, c, says, **kw):
        with self.assertRaises(rc.Skip) as cm:
            pic(c, **kw)
        self.assertEqual(cm.exception.reason, "pets_unknown")
        self.assertIn(says, str(cm.exception))

    def test_a_new_file_plays_the_rules_pet_on_the_start_squares(self):
        no_pet = {"h": {"hero_slots": [4, 5, 6], "pets": [], "pet_start": [13, 12], "artifact": None}}  # unplaced, a template without pets
        kw = {"m": match("no run"), "e": entry(**self.NEW)}
        self.assertEqual(self.pets_of(ctx(templates=no_pet, pets=(12, 22)), **kw),
                         ("rule", [(12, 13, SQUARES["13"]), (22, 12, SQUARES["12"])]))
        self.assertEqual(self.pets_of(ctx(templates=no_pet, pets=(12,)), **kw), ("rule", [(12, 13, SQUARES["13"])]))
        self.assertEqual(self.pets_of(ctx(templates=no_pet, pets=(12, 22)), w=winner(slots=[4, 6, 2, 3]), **kw),
                         ("result", [(12, 2, SQUARES["2"]), (22, 3, SQUARES["3"])]))
        # the template's own pet is not what a new file played
        self.assertEqual(self.pets_of(ctx(pets=(22,)), **kw), ("rule", [(22, 13, SQUARES["13"])]))

    def test_too_few_units_of_a_camp_play_no_pet(self):  # hero 1 and its second unit are two
        for m in (match("no run"), match(units=[["hero", 1, 4], ["sub", 11, 5], ["pet", 12, 9]])):
            self.assertEqual(self.pets_of(ctx(pets=(12,), need=3), m=m), ("none", []))
            self.assertEqual(self.pets_of(ctx(pets=(12,), need=2), m=m)[1], [(12, 9, SQUARES["9"])])

    def test_an_old_file_whose_template_holds_another_pet_is_a_skip(self):
        self.unknown(ctx(pets=(22,)), "holds another pet", m=match("no run"))
        self.unknown(ctx(pets=(12, 22)), "holds another pet", m=match("no run"))
        self.assertEqual(self.pets_of(ctx(pets=(22,)), m=match("no run"), w=winner(slots=[4, 6, 2]))[0], "result")

    def test_a_stored_battle_with_another_pet_than_the_rules_is_a_skip(self):
        units = [["hero", 1, 4], ["sub", 11, 5]]
        self.unknown(ctx(pets=(22,)), "stored battle", m=match(units=[*units, ["pet", 12, 9]]))
        self.unknown(ctx(pets=(12,)), "stored battle", m=match(units=units))
        # a pet the rule does not give: an old request held the template's; a new one never sends it
        self.assertEqual(self.pets_of(ctx(), m=match(units=[*units, ["pet", 12, 9]])), ("none", []))
        self.unknown(ctx(), "stored battle", m=match(units=[*units, ["pet", 12, 9]]), e=entry(**self.NEW))
        # the log may hold the pet's second unit first
        self.assertEqual(self.pets_of(ctx(pets=(12, 22)), m=match(units=[*units, ["pet", 22, 8], ["pet", 12, 9]]))[0], "battle")

    def test_a_pet_square_another_unit_stands_on_is_a_skip(self):
        for slots in ([13, 6], [4, 13]):  # the hero, then its second unit
            self.unknown(ctx(pets=(12,)), "another unit", m=match("no run"), e=entry(**self.NEW), w=winner(slots=slots))
        self.unknown(ctx(pets=(12,)), "another unit", m=match("no run"), w=winner(slots=[9, 6]))

    def test_a_field_with_units_of_its_own_is_a_skip_unless_the_pets_squares_are_saved(self):
        for battle in ({"crystals": {"7": 13}}, {"npcs": {"7": [[1, 2, 13]]}}):  # OPT-76: the crystal moves them too
            kw = {"m": match("no run"), "e": entry(battle=battle, **self.NEW)}
            self.unknown(ctx(pets=(12,)), "units of its own", **kw)
        self.assertEqual(self.pets_of(ctx(pets=(12,)), w=winner(slots=[4, 6, 2]), **kw)[0], "result")
        self.assertEqual(self.pets_of(ctx(), **kw), ("none", []))

    def test_tables_or_templates_from_before_the_rule_name_the_build(self):
        build = "tools.web build --part stages"
        for m in (match("no run"), match()):
            m["units"] = [["hero", 1, 4]]
            c = ctx()
            c.tables = {k: v for k, v in T.items() if k != "pets_num"}
            self.unknown(c, build, m=m)
        old = {"h": {"hero_slots": [4], "pets": [], "artifact": None}}
        self.unknown(ctx(pets=(12,), templates=old), build, m=match("no run"), e=entry(**self.NEW))
        c = ctx()
        c.tables = dict(T, pets_num={"5": 0})
        self.unknown(c, "rule 4 is not in the tables", m=match("no run"))

    def test_unknown_stage_is_a_skip(self):
        c = ctx()
        c.stage_rows.clear()
        with self.assertRaises(rc.Skip):
            pic(c)


class FakeSite:
    def __init__(self, entries, cards=None):
        self.by = {}
        for e in entries:
            self.by.setdefault(e["stage"], []).append(e)
        self.cards = cards or {}

    def _index(self):
        return {"by_stage": self.by}

    def match(self, entry, w):
        return match(units=[["hero", 1, 4], ["sub", 11, 5]])

    def stage(self, stage):
        out = []
        for e in self.by.get(stage, []):
            out += [{"file": e["file"], "winner": w} for w in stage_pngs.winners(e["doc"], 1)]
        return {"candidates": out}

    def card(self, stage, w):
        return self.cards.get((stage, w["rank"]))


@unittest.skipIf(Image is None, "Pillow is not installed")
class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.share = self.root / "share"
        (self.share / "5").mkdir(parents=True)
        self.name = "1-3of3-1.png"
        Image.new("RGB", (8, 8), (1, 2, 3)).save(self.share / "5" / self.name)
        self.index = {"key": "abc", "files": [self.name]}
        (self.share / "5" / "index.json").write_text(json.dumps(self.index), encoding="utf-8")
        self.site = FakeSite([entry()])

    def plan(self, c=None, site=None, **kw):
        with mock.patch("gamelab.web.levels.team", return_value=TEAM):
            return rc.plan(c or ctx(), site or self.site, self.share, **kw)

    def snapshot(self):
        return {str(p.relative_to(self.root)): (p.stat().st_mtime_ns, p.stat().st_size) for p in self.root.rglob("*") if p.is_file()}

    def test_plan_and_counts_draw_nothing_and_write_nothing(self):
        before = self.snapshot()
        pics = self.plan()
        lines, absent = rc.counts(pics, T, self.root / "no-art", True)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(pics), 1)
        self.assertTrue(lines[0].startswith("pictures: 1 indexed in 1 stage folders; drawable 1; skipped 0"))
        self.assertIn("second units: 1 pictures; on a square 1, square not saved 0", lines)
        self.assertTrue(absent)  # the art folder is absent: its files are listed

    def test_skips_by_reason_are_counted_not_drawn(self):
        def reasons(**kw):
            return [p[5].reason if p[5] else None for p in self.plan(**kw)]
        self.assertEqual(reasons(site=FakeSite([])), ["no_result"])
        other = FakeSite([{**entry(), "doc": doc_of(2)}])
        self.assertEqual(reasons(site=other), ["no_winner"])
        (self.share / "5" / self.name).unlink()
        self.assertEqual(reasons(), ["not_on_disk"])
        Image.new("RGB", (8, 8)).save(self.share / "5" / self.name)
        pics = self.plan(c=ctx(enemies=False))
        self.assertEqual(pics[0][5].reason, "no_enemies")
        lines, _ = rc.counts(pics, T, None, True)
        self.assertIn("skipped: no enemies row: 1", lines)
        self.assertTrue(lines[0].endswith("drawable 0; skipped 1"))

    def test_a_picture_drawn_from_a_real_battle_is_never_redrawn(self):
        from tools import share_card as sc
        path = self.share / "5" / self.name
        card, _ = pic(ctx())
        card["sources"] = {"squares": "engine", "records": "played"}
        sc.draw(card, path, None, None, T)
        before = path.read_bytes()
        pics = self.plan()
        self.assertEqual(pics[0][5].reason, "from_battle")
        lines, _ = rc.counts(pics, T, None, True)
        self.assertIn("skipped: a picture drawn from a real battle (its manifest says the squares are the engine's): 1", lines)
        self.assertEqual(rc.backup_and_draw((5, self.name, path, card), None, None, T, True), "from_battle")  # even --again
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.root / "share-old").exists())

    def test_hero_records_total_counts_the_heroes_of_skipped_pictures(self):
        name2 = stage_pngs.png_name(winner(order=(1, 2), rank=2))
        Image.new("RGB", (4, 4)).save(self.share / "5" / name2)
        (self.share / "5" / "index.json").write_text(json.dumps({"key": "abc", "files": [self.name, name2]}), encoding="utf-8")
        site = FakeSite([{**entry(), "doc": {"rule": 4, "ranking": [{"team": [1], "wins": 3, "seeds": 3, "damage": 9e12},
                                                         {"team": [1, 2], "wins": 3, "seeds": 3, "damage": 9e12}]}}])
        with mock.patch("gamelab.web.levels.team", return_value={**TEAM, "heroes": {1: TEAM["heroes"][1]}}):
            pics = rc.plan(ctx(), site, self.share)
        lines, _ = rc.counts(pics, T, None, True)
        line = next(x for x in lines if x.startswith("hero records"))
        self.assertTrue(line.startswith("hero records: 1 of 3;"), line)  # 1 hero drawn, 2 heroes skipped without a record

    def test_stage_and_limit_filters(self):
        self.assertEqual(self.plan(stages={"6"}), [])
        self.assertEqual(len(self.plan(limit=1)), 1)

    def test_backup_first_never_overwritten_and_resume(self):
        pic_ = self.plan()[0]
        path = pic_[2]
        old = path.read_bytes()
        self.assertEqual(rc.backup_and_draw(pic_, None, None, T, False), "drawn")
        backup = self.root / "share-old" / "5" / self.name
        self.assertEqual(backup.read_bytes(), old)
        self.assertEqual(share_card.read_manifest(path)["design"], "A")
        self.assertEqual(rc.backup_and_draw(pic_, None, None, T, False), "done")  # a done picture is skipped
        self.assertEqual(rc.backup_and_draw(pic_, None, None, T, True), "drawn")  # --again
        self.assertEqual(backup.read_bytes(), old)  # the backup is never overwritten
        # an interrupted run: the backup exists but the file was not redrawn
        path.write_bytes(old)
        self.assertEqual(rc.backup_and_draw(pic_, None, None, T, False), "drawn")
        self.assertEqual(backup.read_bytes(), old)

    def test_untouched_files_stay_untouched(self):
        other = self.share / "5" / "9-1of3-9.png"
        Image.new("RGB", (4, 4)).save(other)
        index_bytes = (self.share / "5" / "index.json").read_bytes()
        other_bytes = other.read_bytes()
        for p in self.plan():
            rc.backup_and_draw(p, None, None, T, False)
        self.assertEqual(other.read_bytes(), other_bytes)
        self.assertEqual((self.share / "5" / "index.json").read_bytes(), index_bytes)
        self.assertFalse((self.root / "lineup").exists())

    def test_verify_counts_manifests_and_the_site_file(self):
        p = self.plan()
        self.assertEqual(rc.verify(rc.plan_files(self.share, None, None), self.site)[0], "design A: 0 of 1 indexed pictures")
        rc.backup_and_draw(p[0], None, None, T, False)
        site = FakeSite([entry()], {(5, 1): p[0][2]})
        lines = rc.verify(rc.plan_files(self.share, None, None), site)
        self.assertEqual(rc.verify(rc.plan_files(self.share, None, None), FakeSite([entry()], {(5, 1): self.root / "other.png"}))[2],
                         "site: 0 of 1 are the file `Site.card` serves for the site's own candidate of that file and name")
        self.assertEqual(lines[0], "design A: 1 of 1 indexed pictures")
        self.assertEqual(lines[1], "pair heroes: 1 of 1 pictures show two different portraits; second unit on its square 1, beside the board 0")
        self.assertEqual(lines[2], "site: 1 of 1 are the file `Site.card` serves for the site's own candidate of that file and name")

    def test_refuse_message(self):
        absent = {f"ui/x{i}.png" for i in range(15)}
        msg = rc.refuse_message(absent, "/art", False)
        self.assertIn("15 referenced art files", msg)
        self.assertEqual(msg.count("ui/x"), 10)  # at most 10 listed
        self.assertIsNone(rc.refuse_message(absent, "/art", True))
        self.assertIsNone(rc.refuse_message(set(), "/art", False))

    def test_art_refs_lists_what_a_card_draws(self):
        card, _ = pic(ctx())
        refs = rc.art_refs(card)
        self.assertIn("ui/sprites/common/h1.png", refs)  # a bare name is a Common sprite, as Parts.get reads it
        self.assertTrue(all(r == r.lower() and r.endswith(".png") for r in refs))
        self.assertNotIn("ui/sprites/common/f/12.png", refs)


class Accounts(unittest.TestCase):
    def make(self, names, with_share):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        (root / "keys").mkdir()
        for i, n in enumerate(names):
            (root / "keys" / f"{n}.uid").write_text(str(1000 + i), encoding="ascii")
        for n in with_share:
            (root / "share" / n / "5").mkdir(parents=True)
        return root

    def run_main(self, argv, work):
        return Main.run_main(self, argv, work)

    def test_per_account_folder_found_and_single_account_default(self):
        from gamelab import accounts as registry
        root = self.make(["a1", "a2"], ["a1"])
        table = registry.load(root / "keys")
        self.assertEqual(rc.choose_share("a2", root / "share", table), ("a2", root / "share" / "a2"))
        self.assertEqual(rc.choose_share(None, root / "share", table), ("a1", root / "share" / "a1"))
        self.assertEqual(rc.choose_share(None, root / "share", {}), (None, root / "share"))

    def test_two_accounts_without_acct_exit_2(self):
        root = self.make(["a1", "a2"], ["a1", "a2"])
        code, err = self.run_main(["--dry-run"], root)
        self.assertEqual(code, 2)
        self.assertIn("--acct", err)

    def test_unknown_account_exits_2(self):
        root = self.make(["a1"], ["a1"])
        code, err = self.run_main(["--dry-run", "--acct", "zzz"], root)
        self.assertEqual(code, 2)
        self.assertIn("unknown account", err)

    def test_dry_run_writes_nothing(self):
        import sqlite3
        root = self.make(["a1"], ["a1"])
        db = root / "site.db"
        c = sqlite3.connect(db)
        c.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        c.commit()
        c.close()
        before = sorted(str(p) for p in root.rglob("*") if p != db)
        with mock.patch.object(share_card, "_site_cache", return_value=db):
            code, _ = self.run_main(["--dry-run", "--acct", "a1"], root)
        self.assertEqual(code, 2)  # stops at the missing login list, before any write
        self.assertEqual(sorted(str(p) for p in root.rglob("*") if p != db), before)

    def test_account_with_no_share_folder_yet(self):
        root = self.make(["a1", "a2"], ["a1"])
        self.assertEqual(rc.plan_files(root / "share" / "a2", [], None), [])
        with mock.patch("gamelab.web.levels.team", return_value=TEAM):
            self.assertEqual(rc.plan(ctx(), FakeSite([]), root / "share" / "a2"), [])
        lines, _ = rc.counts([], T, root / "no-art", True, 0)
        self.assertTrue(lines[0].startswith("pictures: 0 indexed in 0 stage folders"))

    def test_backup_path_is_per_account(self):
        root = self.make(["a1"], [])
        folder = root / "share" / "a1" / "5"
        folder.mkdir(parents=True)
        Image.new("RGB", (8, 8), (1, 2, 3)).save(folder / "1-3of3-1.png")
        (folder / "index.json").write_text(json.dumps({"key": "abc", "files": ["1-3of3-1.png"]}), encoding="utf-8")
        with mock.patch("gamelab.web.levels.team", return_value=TEAM):
            pic_ = rc.plan(ctx(), FakeSite([entry()]), root / "share" / "a1")[0]
        self.assertEqual(rc.backup_and_draw(pic_, None, None, T, False, "a1"), "drawn")
        self.assertTrue((root / "share-old" / "a1" / "5" / "1-3of3-1.png").is_file())


class Main(unittest.TestCase):
    def run_main(self, argv, work):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(work)}), contextlib.redirect_stderr(err):
            try:
                return rc.main(argv), err.getvalue()
            except SystemExit as e:
                return e.code, err.getvalue()

    def test_argparse_errors(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_main(["--dry-run", "--verify"], d)[0], 2)
            self.assertEqual(self.run_main(["--limit", "0"], d)[0], 2)
            code, err = self.run_main(["--stage", "5"], d)  # no folder for the stage
            self.assertEqual(code, 2)
            self.assertIn("no folder", err)

    def test_no_account_levels_exits_2_naming_the_command(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "share").mkdir()
            db = Path(d) / "site.db"
            c = sqlite3.connect(db)
            c.execute("CREATE TABLE meta (key TEXT, value TEXT)")
            c.commit()
            c.close()
            with mock.patch.object(share_card, "_site_cache", return_value=db):
                code, err = self.run_main(["--dry-run"], d)
            self.assertEqual(code, 2)
            self.assertIn("tools.web account", err)

    def test_no_site_cache_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(share_card, "_site_cache", return_value=Path(d) / "none.db"):
                code, err = self.run_main(["--dry-run"], d)
            self.assertEqual(code, 2)
            self.assertIn("tools.web build", err)


if __name__ == "__main__":
    unittest.main()
