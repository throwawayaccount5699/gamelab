"""tools.phase_buff: the client's daily-buff rule on hand-made rows, and on the game's own rows."""
import os
import unittest
from datetime import datetime, timezone

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from tools import phase_buff as pb

P1_OPEN, P2_OPEN, P3_OPEN = 1893481200, 1896134400, 1898553600  # 2030-01-01 07:00, 02-01 and 03-01 UTC
CONFIG = {
    "season": 900,
    "phases": [{"phase": 1, "open": P1_OPEN, "close": P2_OPEN - 1, "lines": [7, 8]},
               {"phase": 2, "open": P2_OPEN, "close": P3_OPEN - 1, "lines": [9, 10]},
               {"phase": 3, "open": P3_OPEN, "close": P3_OPEN + 40 * 86400, "lines": [11, 12]}],
    # made-up rows: from day 5, one level more a day up to a cap
    "buffs": {1: [{"days": d, "id": 98, "param": min(d - 4, 8)} for d in range(5, 15)],
              2: [{"days": d, "id": 98, "param": min(d - 4, 6)} for d in range(5, 13)],
              3: [{"days": d, "id": 97, "param": min(d - 4, 10)} for d in range(5, 21)]},
}


def at(day, hour=12, month=2, year=2030):
    return datetime(year, month, day, hour, tzinfo=timezone.utc)


def _buffs():
    f = descriptor_pb2.FileDescriptorProto(name="t_buff.proto", package="t", syntax="proto3")
    m = f.message_type.add(name="BtBuff")
    m.field.add(name="id", number=1, type=13, label=1)
    m.field.add(name="params", number=2, type=13, label=3)
    h = f.message_type.add(name="Set")
    h.field.add(name="buffs", number=5, type=11, label=3, type_name=".t.BtBuff")
    pool = descriptor_pool.DescriptorPool()
    pool.Add(f)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("t.Set"))


class Days(unittest.TestCase):
    def test_whole_utc_calendar_days(self):
        self.assertEqual(pb.days_between(P2_OPEN, P2_OPEN + 86399), 0)
        self.assertEqual(pb.days_between(P2_OPEN, P2_OPEN + 86400), 1)
        # a phase that opens at 07:00: 23:00 the same day is day 0, 00:00 the next calendar day is day 1
        self.assertEqual(pb.days_between(P1_OPEN, P1_OPEN + 16 * 3600), 0)
        self.assertEqual(pb.days_between(P1_OPEN, P1_OPEN + 17 * 3600), 1)


class PhaseBuff(unittest.TestCase):
    def test_day_4_has_no_buff_5_is_level_1(self):
        b4 = pb.phase_buff(CONFIG, P2_OPEN + 3 * 86400 + 5)  # day 4
        self.assertEqual((b4.phase, b4.day, b4.id, b4.param), (2, 4, None, None))
        b5 = pb.phase_buff(CONFIG, P2_OPEN + 4 * 86400)
        self.assertEqual((b5.phase, b5.day, b5.id, b5.param), (2, 5, 98, 1))

    def test_day_8_is_level_4_and_next_day_5(self):
        self.assertEqual(pb.phase_buff(CONFIG, at(8, 3)), pb.Buff(900, 2, 8, 98, 4))
        self.assertEqual(pb.phase_buff(CONFIG, at(9, 0)).param, 5)

    def test_cap_repeats_the_last_row(self):
        late = {**CONFIG, "phases": [{**CONFIG["phases"][1], "close": P2_OPEN + 99 * 86400}]}
        b = pb.phase_buff(late, P2_OPEN + 60 * 86400)  # day 61, rows end at day 12 (cap 6)
        self.assertEqual((b.day, b.id, b.param), (61, 98, 6))

    def test_phase_3_uses_buff_97(self):
        b = pb.phase_buff(CONFIG, P3_OPEN + 4 * 86400)
        self.assertEqual((b.phase, b.day, b.id, b.param), (3, 5, 97, 1))

    def test_server_open_later_than_phase_open_lowers_the_day(self):
        b = pb.phase_buff(CONFIG, P2_OPEN + 20 * 86400, server_open=P2_OPEN + 5 * 86400)
        self.assertEqual(b.day, 16)

    def test_last_phase_has_no_end_like_get_season_phase(self):
        after = CONFIG["phases"][2]["close"] + 10 * 86400  # `now <= CloseTs or index == #rows`
        self.assertEqual(pb.phase_at(CONFIG["phases"], after)["phase"], 3)
        b = pb.phase_buff(CONFIG, after)
        self.assertEqual((b.phase, b.id, b.param), (3, 97, 10))
        self.assertEqual(pb.phase_at(CONFIG["phases"], P2_OPEN)["phase"], 2)  # earlier phases still end at CloseTs
        self.assertIsNone(pb.phase_at(CONFIG["phases"], P1_OPEN - 1))

    def test_no_phase_open_gives_none(self):
        self.assertIsNone(pb.phase_buff(CONFIG, P1_OPEN - 1))

    def test_line_warning(self):
        b = pb.phase_buff(CONFIG, at(20))
        self.assertEqual(pb.line_warning(CONFIG, b, 10), "")
        self.assertIn("phase 3", pb.line_warning(CONFIG, b, 11))
        # phase 3 day 1: the phase-2 line gets no daily buff, and the warning says so
        b = pb.phase_buff(CONFIG, P3_OPEN + 3600)
        self.assertIn("no daily buff", pb.line_warning(CONFIG, b, 10))
        self.assertIn("ASSUMED", pb.line_warning(CONFIG, b, 10))

    def test_parse_when(self):
        self.assertEqual(pb.parse_when("2030-02-03"), int(at(3).timestamp()))
        self.assertEqual(pb.parse_when("1896134400"), P2_OPEN)
        with self.assertRaises(ValueError):
            pb.parse_when("yesterday")


class Apply(unittest.TestCase):
    def setUp(self):
        self.Set = _buffs()

    def _set(self, *entries):
        s = self.Set()
        for i, p in entries:
            s.buffs.add(id=i, params=p)
        return s

    def got(self, s):
        return [(b.id, list(b.params)) for b in s.buffs]

    def test_replaces_the_daily_buff_in_place_and_keeps_the_others(self):
        s = self._set((5, [1, 2]), (98, [9]), (7, [3]))
        pb.apply_buff(s.buffs, pb.Buff(900, 2, 26, 98, 10))
        self.assertEqual(self.got(s), [(5, [1, 2]), (98, [10]), (7, [3])])

    def test_phase_3_swaps_the_buff_id(self):
        s = self._set((98, [9]))
        pb.apply_buff(s.buffs, pb.Buff(900, 3, 17, 97, 1))
        self.assertEqual(self.got(s), [(97, [1])])

    def test_removed_when_none_is_due(self):
        s = self._set((5, [1]), (98, [9]))
        pb.apply_buff(s.buffs, pb.Buff(900, 2, 10, None, None))
        self.assertEqual(self.got(s), [(5, [1])])
        pb.apply_buff(s.buffs, None)
        self.assertEqual(self.got(s), [(5, [1])])

    def test_added_when_the_template_had_none(self):
        s = self._set((5, [1]))
        pb.apply_buff(s.buffs, pb.Buff(900, 2, 26, 98, 10))
        self.assertEqual(self.got(s), [(5, [1]), (98, [10])])

    def test_template_buff_and_describe(self):
        s = self._set((5, [1]), (98, [9]))
        t = pb.template_buff(s.buffs)
        self.assertEqual(t, (98, [9]))
        self.assertEqual(pb.describe(pb.Buff(900, 2, 26, 98, 10), t),
                         "phase 2 day 26: buff 98 level 10 (template had 98 level 9)")


class RealData(unittest.TestCase):
    def test_the_games_own_rows_give_the_days_buff(self):
        from gamelab.paths import work_dir
        if not (work_dir("igame") / "Pb" / "igame.pbe").is_file():
            self.skipTest("no decoded pack in the work folder")
        from gamelab.sim import host
        lua = host.new_runtime()
        host.load(lua)
        cfg = pb.load_config(lua, 108)
        b = pb.phase_buff(cfg, at(25, month=11, year=2026), 108)  # a made-up day of phase 2
        self.assertEqual((b.phase, b.day, b.id, b.param), (2, 25, 98, 9))
        self.assertEqual(pb.phase_buff(cfg, at(26, month=11, year=2026), 108).param, 10)
        b3 = pb.phase_buff(cfg, at(22, month=12, year=2026), 108)  # phase 3 day 17
        self.assertEqual((b3.phase, b3.id, b3.param), (3, 97, 1))

    def test_recorded_stage_battles_carry_the_rule_buff(self):
        """MEASURED on the captures: each btrecord.queryBtRecord mode 17 record's daily buff is
        the one the rule gives at the record's `ts`."""
        from gamelab.paths import work_dir, main_checkout, WORK_DIR_NAME
        if not (work_dir("igame") / "Pb" / "igame.pbe").is_file():
            self.skipTest("no decoded pack in the work folder")
        streams = work_dir("captures") / "streams"
        if not streams.is_dir():
            streams = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        if not streams.is_dir():
            self.skipTest("no captures")
        from gamelab.server import codec
        from gamelab.sim import host
        from tools import lineup
        pool, key = host.pool(), codec.request_key()
        lua = host.new_runtime()
        host.load(lua)
        cfg = pb.load_config(lua, 108)

        def records(m):
            """(BtData, ts) for every BtData that sits directly in a message with a `ts` (a btrecord record)."""
            for f, v in m.ListFields():
                if f.message_type is None or f.message_type.GetOptions().map_entry:
                    continue
                for x in (v if f.label == f.LABEL_REPEATED else [v]):
                    if f.message_type.full_name == "msg.BtData" and getattr(m, "ts", 0) and data_mode(x):
                        yield x, m.ts
                    else:
                        yield from records(x)

        def data_mode(d):
            return d.mode == 17

        seen, ok = set(), 0
        for cap in sorted(p for p in streams.iterdir() if p.is_dir()):
            for dn in sorted(cap.glob("*_dn.bin")):
                for m in lineup._messages(dn, pool, key, "cs.Dn"):
                    for data, ts in records(m):
                        k = data.SerializeToString()
                        if k in seen:
                            continue
                        seen.add(k)
                        b = pb.phase_buff(cfg, ts, 108)
                        got = [(x.id, list(x.params)) for x in data.self.players[0].buffs if x.id in pb.DAILY_BUFFS]
                        want = [(b.id, [b.param])] if b and b.id else []
                        ok += got == want
        if not seen:
            self.skipTest("no recorded stage battles in the captures")
        self.assertEqual(ok, len(seen), f"matched {ok} of {len(seen)}")


class Played(unittest.TestCase):
    """`played(mode, buff, tpl)`: (id, level, mode) for every mode."""

    def test_template(self):
        self.assertEqual(pb.played("template", None, (98, [9])), (98, 9, "template"))
        self.assertEqual(pb.played("template", pb.Buff(900, 2, 5, 97, 3), (98, [9, 2])), (98, 9, "template"))

    def test_template_without_buff(self):
        self.assertEqual(pb.played("template", None, None), (None, None, "template"))

    def test_template_empty_params(self):
        self.assertEqual(pb.played("template", None, (98, [])), (98, None, "template"))

    def test_none(self):
        self.assertEqual(pb.played("none", None, (98, [9])), (None, None, "none"))

    def test_computed(self):
        self.assertEqual(pb.played("computed", pb.Buff(900, 2, 20, 98, 4), None), (98, 4, "computed"))
        self.assertEqual(pb.played("computed", pb.Buff(900, 3, 1, None, None), None), (None, None, "computed"))

    def test_computed_without_buff(self):
        self.assertEqual(pb.played("computed", None, (98, [9])), (None, None, "computed"))


if __name__ == "__main__":
    unittest.main()


class RegularLines(unittest.TestCase):
    """OPT-16: lines 2 and 3 get no daily buff by default, the asked-for one with an explicit date."""

    def setUp(self):
        self.saved = pb.stage_season_line, pb.load_config
        self.line = 2
        pb.stage_season_line = lambda lua, stage: (900, self.line)
        pb.load_config = lambda lua, season: CONFIG

    def tearDown(self):
        pb.stage_season_line, pb.load_config = self.saved

    def test_auto_drops_the_daily_buff_on_lines_2_and_3(self):
        for line in (2, 3):
            self.line = line
            for spec in ("auto", "auto@1897000000"):
                mode, buff, text, cfg = pb.resolve(None, spec, 80901, (98, [9]))
                self.assertEqual((mode, buff, cfg), ("none", None, None))
                self.assertIn(f"line {line} is a regular line", text)
                self.assertIn("ASSUMED", text)
                b = _buffs()()
                b.buffs.add(id=98, params=[9])
                b.buffs.add(id=7, params=[1])
                pb.apply_buff(b.buffs, buff)
                self.assertEqual([x.id for x in b.buffs], [7])

    def test_explicit_date_applies_it_with_a_warning(self):
        mode, buff, text, _ = pb.resolve(None, "2030-02-09", 80901, (98, [9]))
        self.assertEqual((mode, buff.id, buff.param), ("computed", 98, 5))
        self.assertIn("regular line", text)
        self.assertNotIn("phase ?", text)

    def test_auto_on_an_apex_line_is_now(self):
        self.line = 10
        mode, buff, _, _ = pb.resolve(None, f"auto@{at(9, 0).timestamp():.0f}", 8200901, (98, [9]))
        self.assertEqual((mode, buff.id, buff.param), ("computed", 98, 5))

    def test_template_keeps_the_template_on_a_regular_line(self):
        self.assertEqual(pb.resolve(None, "template", 80901, (98, [9]))[0], "template")

    def test_line_warning_names_regular_lines(self):
        b = pb.phase_buff(CONFIG, at(3, 0))
        for line in (2, 3):
            w = pb.line_warning(CONFIG, b, line)
            self.assertIn("regular line", w)
            self.assertNotIn("?", w)
