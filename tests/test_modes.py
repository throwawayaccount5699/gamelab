"""tools.modes and lineup.battle_profile (OPT-32).

Synthetic: a hand-made schema with the field names of msg.BtData. Real data (skips without the work folder): every
own Dream Realm and Dura's Trials battle of the captures, rebuilt from its capture's stage template and
login, gives the host's outcome on the server's own input.
"""
import collections
import contextlib
import datetime
import io
import json
import math
import os
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from tests import real_captures
from tools import lineup


def setUpModule():
    """The fake scorers here play in this process: no worker processes (tests/test_score_pool.py has those)."""
    os.environ["GAMELAB_WORKERS"] = "1"

U32, MSG, BOOL, I64 = 13, 11, 8, 3
ONE, MANY = 1, 3


def _classes():
    f = descriptor_pb2.FileDescriptorProto(name="t_modes.proto", package="tm", syntax="proto3")

    def msg(name, *fields):
        m = f.message_type.add(name=name)
        for i, (fname, typ, label, *ref) in enumerate(fields, 1):
            m.field.add(name=fname, number=i, type=typ, label=label, **({"type_name": ".tm." + ref[0]} if ref else {}))

    msg("Entry", ("a", U32, ONE))
    msg("Hero", ("tid", U32, ONE), ("level", U32, ONE))
    msg("BtPlayerSet", ("uid", I64, ONE), ("heroes", MSG, MANY, "Hero"), ("buffs", MSG, MANY, "Entry"),
        ("jobEquips", MSG, MANY, "Entry"), ("fairies", MSG, MANY, "Hero"))
    msg("BtSide", ("players", MSG, MANY, "BtPlayerSet"))
    msg("BtData", ("mode", U32, ONE), ("seed", U32, ONE), ("groupID", U32, ONE), ("self", MSG, ONE, "BtSide"),
        ("stdLvID", U32, ONE), ("influenceID", U32, ONE), ("attrRuleID", U32, ONE))
    pool = descriptor_pool.DescriptorPool()
    pool.Add(f)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("tm.BtData"))


class BattleProfile(unittest.TestCase):
    def test_sets_four_fields_and_changes_nothing_else(self):
        Data = _classes()
        tpl = Data(mode=1, seed=7, groupID=9, stdLvID=3, influenceID=5, attrRuleID=4)
        p = tpl.self.players.add(uid=42)
        p.heroes.add(tid=1, level=100)
        p.heroes.add(tid=2, level=90)
        p.buffs.add(a=1)
        p.buffs.add(a=2)
        p.jobEquips.add(a=8)
        before = tpl.SerializeToString()
        out = lineup.battle_profile(tpl, 14, 77)
        self.assertEqual((out.mode, out.stdLvID, out.influenceID), (14, 77, 0))
        self.assertEqual(len(out.self.players[0].buffs), 0)
        self.assertEqual((out.seed, out.groupID, out.attrRuleID), (7, 9, 4))
        self.assertEqual([(h.tid, h.level) for h in out.self.players[0].heroes], [(1, 100), (2, 90)])
        self.assertEqual([e.a for e in out.self.players[0].jobEquips], [8])
        self.assertEqual(tpl.SerializeToString(), before)  # the input is not mutated
        self.assertIsNot(out, tpl)


class RealData(unittest.TestCase):
    def test_own_mode_battles_rebuild_to_the_hosts_outcome(self):
        dirs, listed = real_captures.named("test_modes")
        if not listed or len(dirs) < listed:
            self.skipTest(real_captures.needs("test_modes"))
        from gamelab.sim import host
        try:
            if not host.available():
                self.skipTest("no decoded pack")
            host.pool()
        except Exception as e:
            self.skipTest(f"no schemas: {e}")
        from tools import modes
        with contextlib.redirect_stdout(io.StringIO()):
            total = modes.check([str(d) for d in dirs])
        for m in (14, 73):
            c = total[m]
            if not c["all"]:
                self.skipTest(f"no own mode {m} battle")
            self.assertEqual(c["host"], c["all"], (m, dict(c)))


class Mode96(unittest.TestCase):
    """SIM-17 step 3: a battle whose BtData names no rule is rebuilt with the mode's default rule. Hand-made stand-ins
    for the engine calls; only `modes.rebuild`'s own logic runs."""

    def run_rebuild(self, rule, pet_start, pets):
        from types import SimpleNamespace as NS
        from gamelab.sim import host
        from tools import modes
        seen = {}
        hero = NS(tid=7, SerializeToString=lambda: b"h")
        acc = {"user": NS(heroes=[hero], fairies=[])}
        out = NS(rounds=[object()])
        d = NS(attrRuleID=rule, groupID=5000001, mode=96, stdLvID=0, seed=3)
        cfg = mock.Mock()
        cfg.eval.return_value = lambda g, m: 19

        def use_pet(c, r):
            seen["tmpl_rule"] = r
            return bool(pet_start)

        def team_pets(heroes, r):
            seen["pets_rule"] = r
            return pets

        def play(task):
            seen["task"] = task
            return (None, None, 1, 50)

        with mock.patch.object(modes, "recorded_team", return_value=([7], {7: 3}, {}, [11, 12], None)), \
                mock.patch.object(lineup, "use_camp_pet", use_pet), \
                mock.patch.object(lineup, "template_team", lambda t, p: {"pet_start": p}), \
                mock.patch.object(lineup, "add_config_subs"), \
                mock.patch.object(lineup, "sub_units", lambda t, h: []), \
                mock.patch.object(lineup, "battle_profile", return_value=NS(SerializeToString=lambda: b"")), \
                mock.patch.object(lineup, "_init"), mock.patch.object(lineup, "_team_pets", team_pets), \
                mock.patch.object(lineup, "_play", play), \
                mock.patch.object(host, "default_ults", lambda c, g: ([], 0)):
            verdict = modes.rebuild(acc, object(), cfg, object(), out, d)
        return verdict, seen, d

    def rebuild_subs(self, recorded):
        """`modes.rebuild` over a real template of hero 7 with two subordinate units (tids 101, 102), the server's
        subordinate squares `recorded` ({(hero, tid): square}); (verdict, the slots played)."""
        from types import SimpleNamespace as NS
        from gamelab.sim import host
        from tools import modes
        seen = {}
        unit = lambda tid, slot: {"slotID": slot, "unitKey": {"subordinate": {  # noqa: E731
            "uid": 1, "tid": tid, "superior": {"player": {"uid": 1, "hid": 7}}}}}
        tpl_self = {"slotUnits": [{"slotID": 8, "unitKey": {"player": {"uid": 1, "hid": 7}}}, unit(101, 3), unit(102, 4)]}
        acc = {"user": NS(heroes=[NS(tid=7, SerializeToString=lambda: b"h")], fairies=[])}
        d = NS(attrRuleID=4, groupID=5000001, mode=96, stdLvID=0, seed=3)

        def play(task):
            seen["slots"] = task[6]
            return (None, None, 1, 50)
        with mock.patch.object(modes, "recorded_team", return_value=([7], {7: 8}, recorded, [None, None], None)), \
                mock.patch.object(lineup, "use_camp_pet", return_value=False), \
                mock.patch.object(lineup, "add_config_subs"), \
                mock.patch.object(lineup, "battle_profile", return_value=NS(SerializeToString=lambda: b"")), \
                mock.patch.object(lineup, "_init"), mock.patch.object(lineup, "_team_pets", lambda h, r: ()), \
                mock.patch.object(lineup, "_play", play), \
                mock.patch.object(host, "default_ults", lambda c, g: ([], 0)):
            verdict = modes.rebuild(acc, object(), mock.Mock(), tpl_self, NS(rounds=[object()]), d)
        return verdict[0], seen.get("slots")

    def test_every_subordinate_unit_is_needed_by_hero_and_tid(self):  # OPT-58
        self.assertEqual(self.rebuild_subs({(7, 102): 1, (7, 101): 2}), ("ok", (8, 2, 1)))  # each keeps its own square
        self.assertEqual(self.rebuild_subs({(7, 101): 2}), ("no sub unit", None))  # B not recorded
        self.assertEqual(self.rebuild_subs({(7, 999): 2, (8, 101): 1}), ("no sub unit", None))

    def test_recorded_team_keys_subordinates_by_hero_and_tid(self):  # OPT-58
        from types import SimpleNamespace as NS
        from tools import modes

        def unit(slot, body, **kw):
            return NS(slotID=slot, unitKey=NS(WhichOneof=lambda _: body, **kw))

        def sub(slot, hid, tid):
            sup = NS(HasField=lambda f: f == "player", player=NS(hid=hid))
            return unit(slot, "subordinate", subordinate=NS(superior=sup, tid=tid))
        pet_sup = NS(HasField=lambda f: f == "campPet")
        units = [unit(8, "player", player=NS(hid=7)), sub(2, 7, 101), sub(1, 7, 102), sub(5, 7, 101),
                 unit(9, "subordinate", subordinate=NS(superior=pet_sup, tid=5078))]
        out = NS(rounds=[NS(Input=NS(self=NS(slotUnits=units, fairies=[])))])
        heroes, hero_sq, sub_sq, pet_sq, art = modes.recorded_team(out)
        self.assertEqual((heroes, sub_sq, pet_sq, art), ([7], {(7, 101): 2, (7, 102): 1}, [None, 9], None))

    def stub_ed(self, groups, modes, categories):
        """A Lua runtime whose `ed` answers the client's lookups (hu_game_module1.lua 43735-43792) over
        made-up tables: groups {id: (Mode, AttrRuleID)}, modes {mode: category}, categories {category: BattleAttrRuleID}."""
        from lupa import lua54
        lua = lua54.LuaRuntime(unpack_returned_tuples=True)
        lua.execute("""
            G, M, C = ...
            ed = {}
            ed.GetBattleModeCategory = function(m) return M[m] end
            ed.getDefaultAttrRuleID = function(group, mode, cat)
                local c
                if cat then c = cat
                elseif mode then c = M[mode]
                elseif group then c = M[G[group][1]] end
                if not c then return end
                local rule = C[c]
                if group and G[group] and G[group][2] > 0 then rule = G[group][2] end
                return rule, c
            end
        """)
        tbl = lambda d: lua.table_from(d)  # noqa: E731
        lua.eval("function(g, m, c) G, M, C = g, m, c end")(
            tbl({k: lua.table_from(list(v)) for k, v in groups.items()}), tbl(modes), tbl(categories))
        return lua

    def test_default_rule_is_the_games_call_with_its_fallback(self):
        from tools import modes
        lua = self.stub_ed({10: (1, 0), 11: (2, 0), 12: (2, 7)}, {1: 100, 2: 200, 3: 300}, {100: 19, 200: 5})
        self.assertEqual(modes.default_rule(lua, 10, 1), 19)
        # BtData.mode decides the category even when the group's own mode has another: group 11 is mode 2 (rule 5)
        # in the config, but a BtData of mode 1 gets the rule of mode 1's category
        self.assertEqual(modes.default_rule(lua, 11, 1), 19)
        self.assertEqual(modes.default_rule(lua, 11, 2), 5)
        self.assertEqual(modes.default_rule(lua, 12, 1), 7)  # BattleGroup.AttrRuleID above 0 wins
        # a category with no BattleAttrRuleID (mode 3) and an unknown mode: GetAttrRuleID falls back to 1
        self.assertEqual(modes.default_rule(lua, 10, 3), 1)
        self.assertEqual(modes.default_rule(lua, 10, 9), 1)

    def test_default_rule_reads_the_real_config(self):
        from gamelab.sim import host
        from tools import modes
        try:
            if not host.available():
                self.skipTest("no decoded pack")
            lua = host.new_runtime()
            host.load(lua)
        except Exception as e:
            self.skipTest(f"no host: {e}")
        self.assertGreaterEqual(modes.default_rule(lua, 1, 96), 1)  # whatever the group, never 0

    def test_mode_96_is_listed(self):
        from tools import modes
        self.assertEqual((modes.MODES, modes.MODE_NAMES[96]), ((14, 73, 20, 96), "Union Campaign"))

    def test_no_recorded_rule_takes_the_default_and_a_pet_square(self):
        verdict, seen, d = self.run_rebuild(0, True, (900,))
        self.assertEqual(verdict, ("ok", (1, 50)))
        self.assertEqual((seen["tmpl_rule"], seen["pets_rule"], seen["task"][2]), (19, 19, 19))
        self.assertEqual(seen["task"][6], (3, 11))  # the hero's square, then the recorded camp-pet square
        self.assertEqual(d.attrRuleID, 0)  # the server's object is unchanged; `_play` plays a copy with the rule

    def test_no_recorded_rule_without_a_pet(self):
        verdict, seen, _ = self.run_rebuild(0, False, ())
        self.assertEqual(verdict, ("ok", (1, 50)))
        self.assertEqual((seen["tmpl_rule"], seen["task"][2], seen["task"][6]), (19, 19, (3,)))

    def test_play_receives_the_default_rule_and_the_server_object_is_unchanged(self):
        # `lineup._play` writes the task's rule into the BtData copy it plays; the server's own object keeps its 0
        _, seen, d = self.run_rebuild(0, True, (900,))
        self.assertEqual(seen["task"][2], 19)
        self.assertEqual(d.attrRuleID, 0)

    def test_a_recorded_rule_is_kept(self):
        _, seen, _ = self.run_rebuild(9, True, (900,))
        self.assertEqual((seen["tmpl_rule"], seen["task"][2]), (9, 9))

    def test_a_capture_without_a_template_counts_as_no_template(self):
        from types import SimpleNamespace as NS
        from gamelab.sim import host
        from tools import modes
        d = NS(mode=96, groupID=1, attrRuleID=0)
        out = NS(result=1, damage=2)
        with mock.patch.object(host, "available", return_value=True), \
                mock.patch.object(host, "pool", return_value=object()), \
                mock.patch.object(host, "new_runtime", return_value=object()), \
                mock.patch.object(host, "load"), mock.patch.object(host, "run", side_effect=RuntimeError("x")), \
                mock.patch.object(host, "lua_shape", return_value={}), \
                mock.patch.object(modes.codec, "request_key", return_value=b"k"), \
                mock.patch.object(modes.replay_battles, "battle_msg", return_value=object()), \
                mock.patch("google.protobuf.message_factory.GetMessageClass", return_value=object()), \
                mock.patch.object(modes, "own_battles", return_value=[("cap", Path("s_dn.bin"), 4, "p", d, out)]), \
                mock.patch.object(lineup, "read_account", side_effect=ValueError("no stage template")), \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            host.pool.return_value = mock.Mock()
            total = modes.check(["cap"])
        self.assertEqual((total[96]["all"], total[96]["no template"], total[96]["server"]), (1, 1, 0))
        self.assertIn("mode 96 (Union Campaign): rebuilt 0 of 1 own battles", buf.getvalue())
        self.assertIn("not rebuilt: {'no template': 1}", buf.getvalue())


def parse(*argv, out=None):
    """main() on `argv`: the exit code, or "bad" when argparse rejected the arguments (exit 2)."""
    from tools import modes
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out or io.StringIO()):
        try:
            return modes.main(list(argv))
        except SystemExit as e:
            return "bad" if e.code == 2 else e.code


class FetchArguments(unittest.TestCase):
    """Rejected before any file or socket: every case here would fail on an unreadable work folder or a refused socket."""

    def setUp(self):
        from tools import fetch_records
        p = mock.patch.object(fetch_records, "make_transport", side_effect=AssertionError("socket"))
        p2 = mock.patch.object(fetch_records, "inputs", side_effect=AssertionError("files"))
        p.start(), p2.start()
        self.addCleanup(p.stop)
        self.addCleanup(p2.stop)

    def test_rejected(self):
        ok = ("--panel", "dura", "--to", "127.0.0.1:9")
        for argv in (
            ("fetch", "run", "--to", "127.0.0.1:9"),                                   # no --panel
            ("fetch", "plan"),
            ("fetch", "run", "--panel", "arena", "--to", "127.0.0.1:9"),               # unknown panel
            ("fetch", "run", "--panel", "gem", "--to", "127.0.0.1:9"),                 # the module, not the panel's name
            ("fetch", "run", "--panel", "charms", "--to", "127.0.0.1:9", "--max-requests", "2"),
            ("fetch", "run", *ok, "--pace", "1.9"),                                    # pace below 2
            ("fetch", "run", *ok, "--pace", "nan"),
            ("fetch", "run", *ok, "--max-requests", "601"),                            # above 600
            ("fetch", "run", *ok, "--max-requests", "2"),                              # below 2 logins + 1 panel
            ("fetch", "run", "--panel", "dura", "dream-realm", "--to", "127.0.0.1:9", "--max-requests", "3"),
            ("fetch", "run", *ok, "--live"),                                           # both
            ("fetch", "run", "--panel", "dura"),                                       # neither
            ("fetch", "run", "--panel", "dura", "--to", "10.0.0.5:9"),                 # not loopback
            ("fetch", "run", "--panel", "dura", "--to", "localhost:9"),
            ("fetch", "run", "--panel", "dura", "--to", "127.0.0.1"),
        ):
            self.assertEqual(parse(*argv), "bad", argv)

    def test_a_repeated_panel_counts_once_and_plan_touches_no_network(self):
        out = io.StringIO()
        code = parse("fetch", "plan", "--panel", "dura", "--panel", "dream-realm", "dura", "--max-requests", "4",
                     out=out)
        self.assertEqual(code, 0)
        self.assertIn("requests: 4 (2 logins + 2 panels)", out.getvalue())

    def test_the_charms_panel_alone_with_another_and_given_twice(self):
        for argv, want in ((("--panel", "charms"), "panels: 1 (charms); requests: 3 (2 logins + 1 panels), budget 600"),
                           (("--panel", "charms", "dura"), "panels: 2 (charms, dura); requests: 4 (2 logins + 2 panels)"),
                           (("--panel", "charms", "--panel", "charms"), "panels: 1 (charms); requests: 3 ")):
            out = io.StringIO()
            self.assertEqual(parse("fetch", "plan", *argv, out=out), 0)
            self.assertIn(want, out.getvalue())

    def test_an_unknown_panel_is_exit_2_and_the_message_lists_charms(self):
        from tools import modes
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            modes.main(["fetch", "plan", "--panel", "charm"])
        self.assertEqual(e.exception.code, 2)
        self.assertIn("unknown panel(s): charm (choose from dream-realm, legend-trial, dura, charms)", err.getvalue())



class FetchAccount(unittest.TestCase):
    """ENV-2 step 4: `fetch run` takes the account (`--acct`), `fetch plan` and `check` need none."""

    U1, U2 = 555000111, 666000222

    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        keys = Path(tmp.name) / "keys"
        keys.mkdir()
        (keys / "acct1.uid").write_text(f"{self.U1}\n")
        (keys / "acct2.uid").write_text(f"{self.U2}\n")
        p = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": tmp.name})
        p.start()
        self.addCleanup(p.stop)
        self.calls = []

    def run_main(self, *argv, guard=None):
        from tools import modes as MOD
        from tools import snapshot
        def fake(args, rk, sk, cfg, roots, what, base, pool, out=print, *, uid=None):
            self.calls.append((args.live, uid))
            return 0
        with mock.patch.object(MOD, "fetch", fake), \
                mock.patch.object(snapshot, "open_pack", lambda: snapshot.Pack("1", None, None)), \
                mock.patch.object(MOD.fetch_records, "inputs", lambda need_keys: (b"k", b"s", {}, [])), \
                mock.patch.object(MOD.accounts, "live_guard", guard or MOD.accounts.live_guard):
            return parse(*argv)

    def test_run_needs_a_registered_acct_and_plan_and_check_do_not(self):
        base = ("fetch", "run", "--panel", "dura", "--to", "127.0.0.1:9")
        self.assertEqual(self.run_main(*base), "bad")
        self.assertEqual(self.run_main(*base, "--acct", "nobody"), "bad")
        self.assertEqual(self.run_main(*base, "--acct", "acct1", "--acct", "acct2"), "bad")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.run_main(*("fetch", "plan", "--panel", "dura")), 0)
        self.assertEqual(self.run_main(*("check", "x"), "--acct", "acct1"), "bad")

    def test_the_account_reaches_fetch_as_its_uid(self):
        self.assertEqual(self.run_main(*("fetch", "run", "--panel", "dura", "--to", "127.0.0.1:9"), "--acct", "acct2"), 0)
        self.assertEqual(self.calls, [(False, self.U2)])

    def test_a_live_run_is_guarded_and_a_refusal_is_exit_14(self):
        def refuse(name):
            from tools import modes
            raise modes.accounts.GuardError(f"another live session of {name} holds its lock")
        self.assertEqual(self.run_main(*("fetch", "run", "--panel", "dura", "--live"), "--acct", "acct1", guard=refuse), 14)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.run_main(*("fetch", "run", "--panel", "dura", "--live"), "--acct", "acct1"), 0)   # no serial, free lock: runs
        self.assertEqual(self.calls, [(True, self.U1)])


class FetchRun(unittest.TestCase):
    def test_a_state_folder_inside_the_repository_is_refused_before_a_socket(self):
        from tools import fetch_records, modes
        from tools import snapshot
        repo = Path(__file__).resolve().parent.parent
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(repo / "tmp-work")}), \
                mock.patch.object(modes.accounts, "resolve", return_value=("acct1", 1)), \
                mock.patch.object(fetch_records, "inputs", lambda need_keys: (b"", b"", {"host": {}}, [])), \
                mock.patch.object(snapshot, "open_pack", lambda: snapshot.Pack("1", None, None)), \
                mock.patch.object(fetch_records, "template", return_value={}), \
                mock.patch.object(fetch_records, "make_transport", side_effect=AssertionError("socket")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(modes.main(["fetch", "run", "--panel", "dura", "--to", "127.0.0.1:9", "--acct", "acct1"]), 1)
        self.assertIn("cannot run: ", err.getvalue())

    @unittest.skipUnless(__import__("gamelab.sim.host", fromlist=["x"]).available(), "needs WORK/igame")
    def test_a_pack_with_a_changed_or_unlisted_file_is_refused_before_a_login(self):
        from gamelab.paths import hotupdate_work_dir
        from tests.pack_state import hot_update_pack
        from tools import fetch_records, modes, packdiff
        hot = hotupdate_work_dir() / "igame"
        if not hot.is_dir():
            self.skipTest("no hot-update pack")
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "keys").mkdir()
            (Path(d) / "keys" / "acct1.uid").write_text("555000111\n", encoding="utf-8")
            (Path(d) / "igame").symlink_to(hot.resolve())
            entries = packdiff.entries_of(Path(d))
            lua = next(n for n, _ in entries if n.endswith(".luae"))
            for why, given in (("", entries), ("1 not in it", [e for e in entries if e[0] != lua]),
                               ("1 files differ", [(n, "0" * 64 if n == lua else sha) for n, sha in entries])):
                asked, out, err = [], io.StringIO(), io.StringIO()
                with self.subTest(why=why), mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}), hot_update_pack(), \
                        mock.patch.object(packdiff, "entries_of", lambda folder, given=given: given), \
                        mock.patch.object(fetch_records, "inputs", lambda need_keys: (b"", b"", {}, [])), \
                        mock.patch.object(modes, "fetch", lambda *a, **kw: asked.append(a) or 0), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = modes.main(["fetch", "run", "--panel", "charms", "--to", "127.0.0.1:9", "--acct", "acct1"])
                    self.assertEqual((code, len(asked)), (1, 0) if why else (0, 1), err.getvalue())
                    self.assertIn(why, err.getvalue())
                    if not why:   # the session folder is in the work folder of the caller, the schemas are the pack's
                        self.assertEqual(asked[0][6], Path(d).resolve() / "modes" / "state")
                        self.assertIsNotNone(asked[0][7].FindMessageTypeByName("cs.Up"))
                        self.assertRegex(out.getvalue(), r"^pack \d+(-[0-9a-f]{8})?\n")

    def test_the_pack_in_use_is_chosen_after_the_folders_of_the_main_work_folder(self):
        from tools import fetch_records, mode_smoke, modes, snapshot
        seen = []
        with mock.patch.object(modes, "work_dir", lambda sub: seen.append(sub) or Path(sub)), \
                mock.patch.object(modes.accounts, "resolve", return_value=("acct1", 1)), \
                mock.patch.object(fetch_records, "inputs", lambda need_keys: seen.append("inputs") or (b"", b"", {}, [])), \
                mock.patch.object(mode_smoke, "use_hotupdate_pack", lambda: seen.append("hot-update")), \
                mock.patch.object(snapshot, "open_pack", lambda: seen.append("opened") or snapshot.Pack("1", None, None)), \
                mock.patch.object(modes, "fetch", lambda *a, **kw: 0), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(modes.main(["fetch", "run", "--panel", "dura", "--to", "127.0.0.1:9", "--acct", "acct1"]), 0)
        self.assertEqual(seen, ["modes", "inputs", "hot-update", "opened"])

    def test_the_session_gets_the_uid_only_on_a_live_run_and_the_template_is_asked_for_it(self):
        from gamelab.client import session
        from tools import fetch_records, modes
        seen = []

        class Fake:
            def __init__(self, *a, **kw):
                seen.append(kw["expect_uid"])

            def run(self):
                from gamelab.client.session import Outcome
                return Outcome()
        asked = []
        for live in (False, True):
            args = mock.Mock(live=live, to="127.0.0.1:9", pace=2.0, max_requests=600)
            with tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(fetch_records, "template", lambda *a, uid=None: asked.append(uid) or {}), \
                    mock.patch.object(fetch_records, "first_gate", lambda *a: "203.0.113.5:443"), \
                    mock.patch.object(fetch_records, "make_transport", lambda folder, live, ids, key: folder), \
                    mock.patch.object(session, "PanelSession", Fake), \
                    contextlib.redirect_stdout(io.StringIO()):
                modes.fetch(args, b"", b"", {"host": {}}, [], ["dura"], Path(d), None, uid=77)
        self.assertEqual((asked, seen), ([77, 77], [None, 77]))

    def test_the_state_folders_leave_out_runs_against_a_local_server(self):
        from tools import modes
        with tempfile.TemporaryDirectory() as d:
            for name, peer in (("fetch-a", "203.0.113.5.443"), ("fetch-b", "127.0.0.1.9001")):
                (Path(d) / "modes" / "state" / name).mkdir(parents=True)
                (Path(d) / "modes" / "state" / name / f"000_{peer}-10.0.0.2.5000_dn.bin").write_bytes(b"")
            got = modes.default_state([Path(d) / "captures" / "streams" / "s"])
        self.assertEqual([p.name for p in got], ["fetch-a"])

    @unittest.skipUnless(__import__("gamelab.sim.host", fromlist=["x"]).available(), "needs WORK/igame")
    def test_a_request_the_lua_makes_by_itself_ends_the_run_and_is_not_sent(self):
        from gamelab.client import session
        from tests import test_client_session as tc
        from tools import fetch_records, modes
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = tc.PanelServer(clock)

        def make(folder, live, ids=None, key=None):
            t.allowed_ids, t.request_key = ids, key
            return t

        def rogue(self, login):   # straight into the client's queue; a panel, but not one that was asked for
            self.rpc.send("gem", {"openPanel": {}}, lambda d, c: None)
        args = mock.Mock(live=False, to="127.0.0.1:9", pace=2.0, max_requests=600)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(fetch_records, "template", return_value=tc.TEMPLATE), \
                mock.patch.object(fetch_records, "make_transport", make), \
                mock.patch.object(session.PanelSession, "_logged_in", rogue), \
                contextlib.redirect_stdout(io.StringIO()):
            code = modes.fetch(args, tc.KEY, tc.SIGN_KEY, tc.CFG, [], ["dura"], Path(d), None, uid=1)
        self.assertEqual((code, [i for i, _ in t.seen], len(t.sent)), (10, ["11/1", "11/12"], 2))

    @unittest.skipUnless(__import__("gamelab.sim.host", fromlist=["x"]).available(), "needs WORK/igame")
    def test_run_on_a_fake_server_sends_each_panel_once_and_removes_an_empty_folder(self):
        from tests import test_client_session as tc
        from tools import fetch_records, modes
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = tc.PanelServer(clock)
        args = mock.Mock(live=False, to="127.0.0.1:9", pace=2.0, max_requests=600)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(fetch_records, "template", return_value=tc.TEMPLATE), \
                mock.patch.object(fetch_records, "make_transport", return_value=t), \
                contextlib.redirect_stdout(io.StringIO()):
            code = modes.fetch(args, tc.KEY, tc.SIGN_KEY, tc.CFG, [], modes.panel_list(["dura", "dura", "dream-realm"]), Path(d), None,
                               uid=1)
            self.assertEqual(code, 0)
            self.assertEqual([i for i, _ in t.seen], ["11/1", "11/12", "1083/1", "1129/1"])
            self.assertEqual(list(Path(d).iterdir()), [])   # nothing recorded: removed


class FetchNamedPicks(unittest.TestCase):
    """OPT-47 F2 step 17a: the pure id pickers behind `fetch --records|--share` (made-up ids)."""
    GROUPS = [100 + i for i in range(1, 13)]   # Union Campaign stages 1..12

    def test_union_takes_the_next_stage_and_the_ones_after_it(self):
        from tools import modes
        self.assertEqual(modes.union_ahead(3, 3, self.GROUPS, 4), [104, 105, 106, 107])   # stage 3 done: stage 4 next
        self.assertEqual(modes.union_ahead(0, 0, self.GROUPS, 2), [101, 102])             # nothing passed: stage 1
        self.assertEqual(modes.union_ahead(5, 1, self.GROUPS, 2), [105, 106])             # stage 5 half done: played again

    def test_union_is_cut_at_the_last_stage_and_empty_when_all_cleared(self):
        from tools import modes
        self.assertEqual(modes.union_ahead(10, 3, self.GROUPS, 9), [111, 112])
        self.assertEqual(modes.union_ahead(12, 3, self.GROUPS, 9), [])
        self.assertEqual(modes.union_ahead(99, 0, self.GROUPS, 9), [])

    def test_dura_takes_floors_after_the_finished_one_of_every_tower_and_none_when_a_tower_is_done(self):
        from tools import modes
        floors = {1: {f: (10 + f, "true", None) for f in (1, 2, 3, 4)},
                  2: {f: (20 + f, "true", None) for f in (1, 2, 3)},
                  3: {f: (30 + f, "true", None) for f in (1, 2)}}
        self.assertEqual(modes.dura_ahead({1: 1, 2: 3, 3: 0}, floors, 2), [12, 13, 31, 32])   # tower 2 has no floor left
        self.assertEqual(modes.dura_ahead({1: 4, 2: 3, 3: 2}, floors, 9), [])
        self.assertEqual(modes.dura_ahead({}, {1: {1: (7, "true", None)}, 2: {1: (7, "true", None)}}, 9), [7])  # once

    def test_legend_takes_the_open_towers_only(self):
        from tools import modes
        towers = {1: {f: (10 + f, 0, "true") for f in (1, 2, 3)}, 2: {f: (20 + f, 0, "true") for f in (1, 2, 3)}}
        self.assertEqual(modes.legend_ahead([(1, 1, True), (2, 0, False)], towers, 9), [12, 13])
        self.assertEqual(modes.legend_ahead([(1, 3, True)], towers, 9), [])    # nothing left of the open tower
        self.assertEqual(modes.legend_ahead([(2, 0, False)], towers, 9), [])   # a reply with no open tower

    def test_legend_without_a_tower_panel_reply_stops_and_names_the_panel(self):
        from tools import modes
        with self.assertRaises(ValueError) as c:
            modes.legend_ahead(None, {1: {}}, 9)
        self.assertIn("--panel legend-trial", str(c.exception))
        with self.assertRaises(ValueError):
            modes.legend_ahead([(9, 0, True)], {1: {}}, 9)   # an open tower the config lacks

    def test_hunt_share_id_is_the_key_of_the_weeks_group_and_stops_by_name_without_one(self):
        from tools import modes
        self.assertEqual(modes.hunt_share_id({5: 700, 6: 701}, 701), 6)
        with self.assertRaises(ValueError) as c:
            modes.hunt_share_id({5: 700}, 999)
        self.assertIn("BossRaceShare", str(c.exception))
        with self.assertRaises(ValueError) as c:
            modes.hunt_share_id({5: 700, 6: 700}, 700)
        self.assertIn("BossRaceShare", str(c.exception))


class RealmShareGroup(unittest.TestCase):
    def test_a_cycle_guess_stops_and_names_the_panel_fetch(self):
        import datetime
        from tools import modes
        d0 = datetime.date(2026, 12, 1)
        cal = [(modes.day_ts(d0), 7), (modes.day_ts(d0) + modes.DAY, 8)]
        self.assertEqual(modes.realm_share_group(cal, d0), 7)
        with self.assertRaises(ValueError) as c:
            modes.realm_share_group(cal, d0 + datetime.timedelta(days=5))   # past the last entry: the cycle guess
        self.assertIn("--panel dream-realm", str(c.exception))


class FetchNamed(unittest.TestCase):
    """OPT-47 F2 step 17a: `fetch plan|run --records|--share` through main, with the ids resolved by a stand-in (no
    capture, no network); the arguments are checked before any file."""
    U1 = 555000111
    refuses = False   # whether the pack is refused

    def setUp(self):
        from tools import modes
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        keys = Path(tmp.name) / "keys"
        keys.mkdir()
        (keys / "acct1.uid").write_text(f"{self.U1}\n")
        for p in (mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": tmp.name}),
                  mock.patch.object(modes.fetch_records, "inputs", lambda need_keys: (b"k", b"s", {"host": {}}, [])),
                  mock.patch.object(modes.fetch_records.records, "_store_exists", lambda: False),
                  mock.patch.object(modes.fetch_records, "group_failures", lambda groups: {})):
            p.start()
            self.addCleanup(p.stop)
        self.runs = []
        self.items = [(6, 4242)]

    def go(self, *argv, items=None, failures=None, out=None):
        from tools import modes, snapshot
        items = self.items if items is None else items
        self.steps = []

        def fake_run(args, rk, sk, cfg, roots, groups, out=print, *, uid, pool, base):
            self.runs.append((groups, args.shares, args.per_id, uid))
            self.given = pool, base
            return 0

        def open_pack():
            self.steps.append("pack")
            if self.refuses:
                raise snapshot.PackError("pack 1 is mixed")
            return snapshot.Pack("1", "its schemas", None)
        with mock.patch.object(modes, "fetch_items", lambda *a, **k: self.steps.append("ids") or list(items)), \
                mock.patch.object(snapshot, "open_pack", open_pack), \
                mock.patch.object(modes.fetch_records, "run", fake_run), \
                mock.patch.object(modes.fetch_records, "group_failures", lambda g: failures or {}):
            return parse(*argv, out=out)

    def test_exactly_one_of_panel_records_share_and_known_names(self):
        for argv in (
            ("fetch", "plan"),
            ("fetch", "plan", "--panel", "dura", "--records", "dura", "--acct", "acct1"),
            ("fetch", "plan", "--panel", "dura", "--share", "dream-hunt", "--acct", "acct1"),
            ("fetch", "plan", "--records", "dura", "--share", "dream-hunt", "--acct", "acct1"),
            ("fetch", "plan", "--records", "arena", "--acct", "acct1"),         # unknown name
            ("fetch", "plan", "--share", "primal-lord", "--acct", "acct1"),
            ("fetch", "plan", "--records", "dura"),                             # an account is needed to read the login
        ):
            self.assertEqual(self.go(*argv), "bad", argv)
        self.assertEqual(self.runs, [])

    def test_ahead_and_per_id_are_checked(self):
        base = ("fetch", "plan", "--acct", "acct1")
        for argv in (
            (*base, "--records", "dura", "--ahead", "0"),
            (*base, "--records", "dura", "--ahead", "-3"),
            (*base, "--share", "dream-hunt", "--ahead", "3"),            # --ahead is for --records
            (*base, "--records", "dura", "--per-id", "1"),               # --per-id is for --share
            (*base, "--share", "dream-hunt", "--per-id", "21"),
            (*base, "--share", "dream-hunt", "--per-id", "-1"),
            (*base, "--share", "dream-hunt", "--max-age", "-1"),
            ("fetch", "plan", "--panel", "dura", "--ahead", "3"),             # these go with --records / --share
            ("fetch", "plan", "--panel", "dura", "--per-id", "3"),
            ("fetch", "plan", "--panel", "dura", "--max-age", "5"),
            (*base, "--share", "dream-hunt", "--max-requests", "601"),
            ("fetch", "run", "--acct", "acct1", "--share", "dream-hunt"),   # neither --live nor --to
        ):
            self.assertEqual(self.go(*argv), "bad", argv)

    def test_plan_prints_the_item_count_and_the_bound_and_sends_nothing(self):
        out = io.StringIO()
        self.assertEqual(self.go("fetch", "plan", "--share", "dream-hunt", "--per-id", "0", "--acct", "acct1", out=out), 0)
        self.assertIn("items: 1, fetched within 24 h: 0, to fetch: 1", out.getvalue())
        self.assertIn("requests: 3 (2 logins + 1 list)", out.getvalue())
        self.assertIn("request upper bound: 3 (budget 600, within)", out.getvalue())
        out = io.StringIO()
        self.go("fetch", "plan", "--records", "union-campaign", "--acct", "acct1", items=list(range(9)), out=out)
        self.assertIn("items: 9", out.getvalue())
        self.assertIn("request upper bound: 101 (budget 600, within)", out.getvalue())
        self.assertEqual(self.runs, [])

    def test_a_bound_above_max_requests_is_exit_2_and_nothing_runs(self):
        argv = ("fetch", "run", "--records", "dura", "--acct", "acct1", "--to", "127.0.0.1:9", "--max-requests", "50")
        self.assertEqual(self.go(*argv, items=list(range(9))), 2)
        self.assertEqual(self.go("fetch", "plan", "--records", "dura", "--acct", "acct1", "--max-requests", "50",
                                 items=list(range(9))), 2)
        self.assertEqual(self.runs, [])

    def test_no_items_is_exit_0_and_run_sends_nothing(self):
        for cmd in ("plan", "run"):
            out = io.StringIO()
            extra = ("--to", "127.0.0.1:9") if cmd == "run" else ()
            self.assertEqual(self.go("fetch", cmd, "--records", "union-campaign", "--acct", "acct1", *extra,
                                     items=[], out=out), 0)
            self.assertIn("items: 0", out.getvalue())
            self.assertIn("requests: 0", out.getvalue())
        self.assertEqual(self.runs, [])

    def test_a_group_the_client_has_no_records_button_for_is_exit_2(self):
        self.assertEqual(self.go("fetch", "plan", "--records", "dura", "--acct", "acct1", items=[1, 2],
                                 failures={2: "has BattleGroup.IsBtCheckEnabled false"}), 2)

    def test_a_stop_in_the_resolver_is_exit_1_naming_the_input(self):
        from tools import modes
        err = io.StringIO()
        with mock.patch.object(modes, "fetch_items", side_effect=ValueError("no tower openPanel reply: --panel legend-trial")), \
                contextlib.redirect_stderr(err):
            self.assertEqual(modes.main(["fetch", "plan", "--records", "legend-trial", "--acct", "acct1"]), 1)
        self.assertIn("--panel legend-trial", err.getvalue())

    def test_run_hands_the_items_to_the_f1_run_with_shares_and_per_id(self):
        self.assertEqual(self.go("fetch", "run", "--share", "dream-realm", "--per-id", "3", "--acct", "acct1",
                                 "--to", "127.0.0.1:9", items=[(1, 77)]), 0)
        self.assertEqual(self.runs, [([(1, 77)], [(1, 77)], 3, self.U1)])
        self.runs.clear()
        self.assertEqual(self.go("fetch", "run", "--records", "dura", "--acct", "acct1", "--to", "127.0.0.1:9",
                                 items=[5, 6]), 0)
        self.assertEqual(self.runs, [([5, 6], [], 10, self.U1)])   # records: no shares

    def test_run_verifies_the_pack_before_the_ids_and_plan_opens_none(self):
        for what in (("--records", "dura"), ("--share", "dream-hunt")):
            out, run = io.StringIO(), ("fetch", "run", *what, "--acct", "acct1", "--to", "127.0.0.1:9")
            self.assertEqual(self.go(*run, out=out), 0)
            self.assertEqual(self.steps, ["pack", "ids"])
            self.assertEqual(out.getvalue().splitlines()[0], "pack 1")
            self.assertEqual(self.given, ("its schemas", Path(os.environ["GAMELAB_WORK_DIR"]).resolve() / "records" / "sessions"))
            self.runs.clear()
            self.refuses = True
            self.assertEqual(self.go(*run), 1)
            self.assertEqual((self.steps, self.runs), (["pack"], []))
            self.assertEqual(self.go("fetch", "plan", *what, "--acct", "acct1"), 0)
            self.assertEqual(self.steps, ["ids"])
            self.refuses = False

    def test_the_sessions_folder_is_of_the_main_work_folder_when_the_pack_moves_it(self):
        from tools import mode_smoke
        main = Path(os.environ["GAMELAB_WORK_DIR"]).resolve()
        with tempfile.TemporaryDirectory() as hot, mock.patch.dict(os.environ), \
                mock.patch.object(mode_smoke, "use_hotupdate_pack", lambda: os.environ.update(GAMELAB_WORK_DIR=hot)):
            self.assertEqual(self.go("fetch", "run", "--records", "dura", "--acct", "acct1", "--to", "127.0.0.1:9"), 0)
        self.assertEqual(self.given[1], main / "records" / "sessions")

    def test_the_panel_fetch_prints_the_same_lines_as_before(self):
        out = io.StringIO()
        self.assertEqual(parse("fetch", "plan", "--panel", "dura", "--pace", "2", out=out), 0)
        self.assertEqual(out.getvalue(), "panels: 1 (dura); requests: 3 (2 logins + 1 panels), budget 600\n"
                                         "at 2 s per request: 6 s (0.1 min)\n")


class OpenPanelBytes(unittest.TestCase):
    @staticmethod
    def strip(pb):   # cs.Up without cliSeq (1) and svrSeq (2)
        from gamelab import wire
        return [(n, w, v) for n, w, v in wire.parse(pb) if n not in (1, 2)]

    @staticmethod
    def captured(root, rk):
        """(ID, cs.Up) of every request below the stream folder `root`."""
        from gamelab.server import codec
        from tools import fetch_records
        for up in sorted(p for r in root.iterdir() if r.is_dir() for p in r.glob("*_up.bin")):
            try:
                bodies = fetch_records.frames(up)
            except Exception:   # a stream of another host (TLS), not a gate stream
                continue
            for body in bodies:
                try:
                    yield codec.decode_request(body, rk)["id"], codec.open_body(body, rk)[2]
                except Exception:
                    continue

    def test_a_fetch_on_the_pack_in_use_sends_the_captured_bytes_of_every_panel(self):
        from gamelab.client.hosted import pool_from
        from gamelab.client.session import PANEL_IDS
        from gamelab.paths import hotupdate_work_dir, work_dir
        from gamelab.server import codec
        from tests import test_client_session as tc
        from tests.pack_state import hot_update_pack
        from tools import fetch_records, modes
        rk, root, hot = codec.request_key(), work_dir("captures") / "streams", hotupdate_work_dir()
        if rk is None or not root.is_dir() or not (hot / "igame" / "Pb" / "igame.pbe").is_file():
            self.skipTest("no request key, capture streams or hot-update pack")
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = tc.PanelServer(clock)
        args = mock.Mock(live=False, to="127.0.0.1:9", pace=2.0, max_requests=600)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(hot)}), hot_update_pack(), \
                mock.patch.object(fetch_records, "template", return_value=tc.TEMPLATE), \
                mock.patch.object(fetch_records, "make_transport", return_value=t), \
                contextlib.redirect_stdout(io.StringIO()):
            code = modes.fetch(args, tc.KEY, tc.SIGN_KEY, tc.CFG, [], list(PANEL_IDS), Path(d),
                               pool_from(hot / "igame" / "Pb" / "igame.pbe"), uid=1)
        self.assertEqual(code, 0)
        sent = {codec.decode_request(b, tc.KEY)["id"]: self.strip(codec.open_body(b, tc.KEY)[2]) for b in t.sent}
        self.assertEqual(set(sent), {"11/1", "11/12", *PANEL_IDS.values()})
        want = [(i, self.strip(pb)) for i, pb in self.captured(root, rk) if i in PANEL_IDS.values()]
        same = collections.Counter(i for i, pb in want if pb == sent[i])
        print(f"modes fetch on the pack in use, byte-equal: {same.total()} of {len(want)} ({dict(same)})")
        self.assertEqual(same.total(), len(want))
        self.assertTrue(want)

    def test_every_captured_open_panel_request_is_emitted_byte_equal(self):
        """The body of each panel and of each reviewed row with an empty request, through the client's own Send, equals
        every captured request of its kind (cs.Up without cliSeq / svrSeq: the request counters differ by connection)."""
        import json
        from gamelab.client import screens
        from gamelab.client.hosted import HostedRpc, hot_update_pool
        from gamelab.client.session import PANEL_IDS, PANELS
        from gamelab.client.transport import MemoryTransport
        from gamelab.server import codec
        from gamelab.sim import host
        rk, sk = codec.request_key(), codec.sign_key()
        game = host.igame_dir() / "jsone" / "Game.json"
        from gamelab.paths import work_dir
        root = work_dir("captures") / "streams"
        if rk is None or sk is None or not game.is_file() or not root.is_dir():
            self.skipTest("no keys, Game.json or capture streams")
        rows = {r.id: r for r in screens.ROWS if r.request == screens.EMPTY}
        self.assertEqual({(PANELS[p], "openPanel"): i for p, i in PANEL_IDS.items()},
                         {r.key: i for i, r in rows.items() if i in PANEL_IDS.values()})
        cfg = json.loads(game.read_text(encoding="utf-8"))
        cfg = {**cfg, "host": {**cfg["host"], "gate": ["127.0.0.1:1"], "aoi": []}}
        pool = hot_update_pool()

        def emitted(module, body):
            now, t, con, got = [0.0], MemoryTransport(), [], []
            rpc = HostedRpc(t, rk, sk, lambda: now[0], pool=pool)
            rpc.configure(cfg)
            t.register(on_connected=lambda: con.append(1))
            orig = rpc._encode
            rpc._lua.globals().PY.encode = lambda n, tbl: got.append(orig(n, tbl)) or got[-1]
            rpc.send(module, body, lambda d, c: None)
            for _ in range(60):
                now[0] += 0.25
                rpc.tick()
                if con:
                    con.clear()
                    rpc.deliver_connected()
                if t.sent:
                    break
            self.assertEqual(len(got), 1)
            return got[0], codec.decode_request(t.sent[0], rk)["id"]

        strip = self.strip
        want = {i: emitted(r.module, r.body) for i, r in rows.items()}
        total = same = 0
        seen = dict.fromkeys(rows, 0)
        for rid, payload in self.captured(root, rk):
            if rid in rows:
                total += 1
                seen[rid] += 1
                pb, sent_id = want[rid]
                same += sent_id == rid and strip(pb) == strip(payload)
        print(f"open-panel requests emitted byte-equal: {same} of {total} (by id: {seen})")
        self.assertTrue(total)
        self.assertEqual(same, total)


D = 86400
T0 = 1796601600   # 2026-12-07 00:00 UTC
CAL = [(T0 + i * D, 100 + i) for i in range(3)]


class DreamRealmPicks(unittest.TestCase):
    """The pure rules of tools.modes dream-realm (synthetic tables)."""

    def test_calendar_pick_cycle_and_errors(self):
        import datetime
        from tools import modes
        d = datetime.date
        self.assertEqual(modes.pick_group(CAL, d(2026, 12, 7)), (100, "calendar"))        # the first entry
        self.assertEqual(modes.pick_group(CAL, d(2026, 12, 8)), (101, "calendar"))
        self.assertEqual(modes.pick_group(CAL, d(2026, 12, 9)), (102, "calendar"))        # the last entry
        self.assertEqual(modes.pick_group(CAL, d(2026, 12, 10)), (100, "ASSUMED: cycle"))  # one day past it
        self.assertEqual(modes.pick_group(CAL, d(2026, 12, 12)), (102, "ASSUMED: cycle"))
        self.assertEqual(modes.pick_group(list(reversed(CAL)), d(2026, 12, 8)), (101, "calendar"))  # order does not matter
        with self.assertRaisesRegex(ValueError, "before the first"):
            modes.pick_group(CAL, d(2026, 12, 6))
        with self.assertRaisesRegex(ValueError, "no calendar"):
            modes.pick_group([], d(2026, 12, 7))
        with self.assertRaisesRegex(ValueError, "starts no entry"):
            modes.pick_group([(T0, 1), (T0 + 3 * D, 2), (T0 + 4 * D, 3)], d(2026, 12, 8))   # a gap inside

    def test_date_parse(self):
        import datetime
        from tools import modes
        self.assertEqual(modes.parse_date("2026-12-07"), datetime.date(2026, 12, 7))
        for bad in ("20261207", "2026-12-7", "2026-13-01", "2026-02-30", "", "x", "2026-12-07T00:00", None):
            with self.assertRaises(ValueError, msg=bad):
                modes.parse_date(bad)

    def test_level_rule_three_branches(self):
        from tools import modes
        rewards = [[1, 2], [3], [4, 5]]          # per level
        self.assertEqual(modes.pick_level(2, [3, 9], rewards, 3)[:2], (3, 2))        # all received, below endless: +1
        self.assertEqual(modes.pick_level(3, [4, 5], rewards, 3)[:2], (3, 3))        # all received at endless: no +1
        self.assertEqual(modes.pick_level(1, [1], rewards, 3)[:2], (1, 1))           # one open: server level
        self.assertEqual(modes.pick_level(None, [], rewards, 3)[:2], (1, None))      # no entry: level 1
        self.assertEqual(modes.pick_level(0, [], rewards, 3)[:2], (1, None))
        with self.assertRaises(ValueError):
            modes.pick_level(4, [], rewards, 3)                                       # a level the group lacks

    def test_day_count_at_midnight(self):
        from tools import modes
        o = T0 + 7 * 3600                        # the season opens at 07:00 UTC
        self.assertEqual(modes.day_number(o, o), 1)
        self.assertEqual(modes.day_number(o, T0 + D - 1), 1)       # 23:59:59 UTC of the open day
        self.assertEqual(modes.day_number(o, T0 + D), 2)           # 00:00 UTC next day
        self.assertEqual(modes.day_number(o, T0 + 10 * D), 11)

    def test_std_row_clamps_to_the_last_row_and_names_a_bad_condition(self):
        from tools import modes
        rows = {1: (10, "true"), 2: (11, "true"), 3: (12, "true")}
        self.assertEqual(modes.pick_std_level(rows, 2, 108), (11, 2))
        self.assertEqual(modes.pick_std_level(rows, 99, 108), (12, 3))   # past the table's last row
        with self.assertRaisesRegex(ValueError, "'IsOpen'"):
            modes.pick_std_level({1: (10, "IsOpen")}, 1, 108)
        with self.assertRaisesRegex(ValueError, "no rows"):
            modes.pick_std_level({}, 1, 108)
        with self.assertRaisesRegex(ValueError, "no row 2"):
            modes.pick_std_level({1: (10, "true"), 3: (12, "true")}, 2, 108)


def _panel(calendar=CAL, level=None, rewards=(), season=108, group=101):
    from types import SimpleNamespace as N
    groups = [N(bossGroup=group, level=level, recvdDamageRewardIDs=list(rewards))] if level else []
    return N(bossCalendars=[N(startTs=a, bossGroup=b) for a, b in calendar],
             dreamBoss=N(groups=groups, seasonType=season))


class CompareRecorded(unittest.TestCase):
    def test_line(self):
        from tools import modes
        self.assertIn("found >= best", modes.compare_recorded(10, [5, 10]))
        self.assertIn("found < best", modes.compare_recorded(9, [5, 10]))
        self.assertIn("recorded 10 of 2", modes.compare_recorded(9, [5, 10]))
        self.assertIn("no recorded", modes.compare_recorded(9, []))


NOLIM = {"races": frozenset(), "jobs": frozenset(), "allow": frozenset(), "count": None, "types": ()}


class DreamRealmCommand(unittest.TestCase):
    """`dream-realm --show` with the reply, the config and the login replaced: what stops it, and what it prints."""

    BOSSES = [(1000 + i, [10 * i + 1, 10 * i + 2]) for i in range(1, 4)]   # 3 levels: BossID, reward IDs
    STD = {1: (500, "true"), 2: (501, "true")}

    def run_show(self, *extra, panel="default", bosses="default", enter=T0, std=None, lim=NOLIM):
        from types import SimpleNamespace as N
        from tools import modes
        panel = _panel(level=2, rewards=(11, 12, 21, 22)) if panel == "default" else panel
        bosses = self.BOSSES if bosses == "default" else bosses
        acc = {"user": N(base=N(enterSeasonTs=enter)), "user_dir": "x/cap", "user_ms": T0 * 1000}
        reply = None if panel is None else (panel, T0 * 1000, "x/cap")
        out = io.StringIO()
        with mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch.object(modes, "newest_reply", return_value=reply), \
                mock.patch.object(modes, "default_state", return_value=[]), \
                mock.patch.object(modes, "read_dream_config", return_value=(bosses, std or self.STD)), \
                mock.patch.object(modes, "read_units", return_value={}), \
                mock.patch.object(modes, "team_limits", return_value=lim), \
                mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.object(modes.accounts, "read_account", return_value={**acc, "name": None, "uid": 5, "note": "n"}):
            code = parse("dream-realm", "cap", "--show", *extra, out=out)
        return code, out.getvalue()

    def test_the_count_limit_is_the_team_size(self):
        lim = {**NOLIM, "count": (3, "less_equal"), "types": ("HeroCnt",)}
        code, text = self.run_show("--date", "2026-12-08", lim=lim)
        self.assertEqual(code, 0)
        self.assertIn("team limits: count less equal 3; team size 3", text)
        self.assertIn("team size 5", self.run_show("--date", "2026-12-08")[1])
        code, text = self.run_show("--date", "2026-12-08", "--", "--size", "5", lim=lim)
        self.assertIn("--size 5 is outside the count limit", str(code))

    def test_accepts(self):
        # a date inside the calendar; all rewards of level 2 received below the endless level 3: +1
        code, text = self.run_show("--date", "2026-12-08")
        self.assertEqual(code, 0)
        self.assertIn("group 101", text)
        self.assertIn("level played 3", text)
        self.assertIn("BossID 1003", text)
        self.assertIn("std level 501", text)                   # day 2
        self.assertIn("group 100 (ASSUMED: cycle", self.run_show("--date", "2026-12-10")[1])   # one day past the last
        self.assertIn("std level 9 (--std-level)", self.run_show("--date", "2026-12-07", "--std-level", "9")[1])
        self.assertIn("level played 2 (--level)", self.run_show("--date", "2026-12-07", "--level", "2")[1])
        # at the endless level the server level stays; with an open reward it stays too
        p = _panel(level=3, rewards=(31, 32))
        self.assertIn("level played 3", self.run_show("--date", "2026-12-08", panel=p)[1])
        p = _panel(level=1, rewards=(11,))
        self.assertIn("level played 1", self.run_show("--date", "2026-12-08", panel=p)[1])

    def test_rejects(self):
        for what, argv, kw in (
            ("no reply", ("--date", "2026-12-07"), {"panel": None}),
            ("before the calendar", ("--date", "2026-12-01"), {}),
            ("a group the config lacks", ("--date", "2026-12-07"), {"bosses": None}),
            ("level above the rows", ("--date", "2026-12-07", "--level", "4"), {}),
            ("level 0", ("--date", "2026-12-07", "--level", "0"), {}),
            ("malformed date", ("--date", "07.12.2026"), {}),
            ("no season-enter field", ("--date", "2026-12-07"), {"enter": 0}),
        ):
            code, _ = self.run_show(*argv, **kw)
            self.assertNotIn(code, (0, None), what)
        # the same cases are accepted when the option that answers them is given
        self.assertEqual(self.run_show("--date", "2026-12-07", "--boss-group", "100", "--std-level", "5",
                                       panel=None)[0], 0)
        self.assertEqual(self.run_show("--date", "2026-12-01", "--boss-group", "100")[0], 0)
        self.assertEqual(self.run_show("--date", "2026-12-07", "--std-level", "5", enter=0)[0], 0)


class DreamRealmRecorded(unittest.TestCase):
    def test_resolved_boss_and_std_level_equal_every_recorded_battle(self):
        import datetime
        import re
        dirs, listed = real_captures.named("test_modes")
        if not listed or len(dirs) < listed:
            self.skipTest(real_captures.needs("test_modes"))
        from gamelab.server import codec
        from gamelab.sim import host
        try:
            if not host.available():
                self.skipTest("no decoded pack")
            pool = host.pool()
        except Exception as e:
            self.skipTest(f"no schemas: {e}")
        from tools import modes
        total = same = 0
        with tempfile.TemporaryDirectory() as empty:
            for d in dirs:
                battles = list(modes.own_battles([d], pool, codec.request_key(), (14,)))
                reply = modes.newest_reply([d], "dreamBoss", "openPanel", pool, codec.request_key(),
                                           usable=lambda r: len(r.bossCalendars) > 0)
                if not battles or reply is None:
                    continue
                day = datetime.datetime.fromtimestamp(reply[1] / 1000, datetime.timezone.utc).date()
                out = io.StringIO()
                with mock.patch.object(modes.accounts.registry, "require_adopted"):  # the real folder is not adopted yet
                    code = parse("dream-realm", str(d), "--account-from", "none", "--state", empty, "--date", str(day),
                                 "--show", out=out)
                self.assertEqual(code, 0, out.getvalue())
                boss = int(re.search(r"BossID (\d+)", out.getvalue()).group(1))
                std = int(re.search(r"std level (\d+)", out.getvalue()).group(1))
                for *_, data, _out in battles:
                    total += 1
                    same += (data.groupID, data.stdLvID) == (boss, std)
        if not total:
            self.skipTest("no own Dream Realm battle")
        print(f"dream-realm: resolved BossID and std level equal the recorded battle's in {same} of {total}")
        self.assertEqual(same, total)


OPEN = T0 - 29 * D      # 2026-11-08 00:00 UTC: 12-07 is day 30
# tower 3: floors 1-2 always open, 3-4 from day 12; tower 4: 1-2 always, 3-4 from day 12, 5-6 from day 30
FLOORS = {3: {1: (301, "true", None), 2: (302, "true", None), 3: (303, "x", 12), 4: (304, "x", 12)},
          4: {1: (401, "true", None), 2: (402, "true", None), 3: (403, "x", 12), 4: (404, "x", 12),
              5: (405, "x", 30), 6: (406, "x", 30)}}
PERIOD = {1: 1, 12: 2, 29: 3, 30: 4}


class DuraPicks(unittest.TestCase):
    def test_day_tower_and_cap_on_days_29_and_30(self):
        from tools import modes
        self.assertEqual(modes.day_of(OPEN, T0 - D), 29)
        self.assertEqual(modes.day_of(OPEN, T0), 30)
        self.assertEqual(modes.day_of(OPEN, OPEN), 1)                       # an open time exactly at midnight
        self.assertEqual(modes.day_of(OPEN, OPEN + D - 1), 1)
        self.assertEqual(modes.day_of(OPEN, OPEN + D), 2)
        self.assertEqual(PERIOD[29], 3)
        self.assertEqual(PERIOD[30], 4)
        self.assertEqual(modes.tower_cap(FLOORS[3], 29), 4)
        self.assertEqual(modes.tower_cap(FLOORS[4], 29), 4)
        self.assertEqual(modes.tower_cap(FLOORS[4], 30), 6)
        self.assertEqual(modes.tower_cap(FLOORS[4], 11), 2)                 # first day of a block: 12 opens 3-4
        self.assertEqual(modes.tower_cap(FLOORS[4], 12), 4)
        self.assertEqual(modes.next_unlock(FLOORS[4], 12), 30)
        self.assertIsNone(modes.next_unlock(FLOORS[4], 30))

    def test_zone_offset_moves_the_day_at_local_midnight(self):
        from tools import modes
        # offset 11: local midnight is 13:00 UTC
        a, b = T0 + 12 * 3600 + 58 * 60, T0 + 13 * 3600 + 2 * 60
        self.assertEqual((modes.day_of(OPEN, a, 0), modes.day_of(OPEN, b, 0)), (30, 30))
        self.assertEqual((modes.day_of(OPEN, a, 11), modes.day_of(OPEN, b, 11)), (30, 31))
        self.assertEqual(modes.day_of(OPEN, a, -12), 31)   # the open time is still the day before there

    def test_schedule_pick(self):
        from tools import modes
        self.assertEqual(modes.idol_schedule([900, 100], {900: (OPEN, 0), 5: (0, 0)}, T0), (900, OPEN))
        with self.assertRaises(ValueError):
            modes.idol_schedule([900], {5: (OPEN, 0)}, T0)                  # not in the login
        with self.assertRaises(ValueError):
            modes.idol_schedule([900], {900: (OPEN, OPEN + D)}, T0)         # closed

    def test_floor_range(self):
        from tools import modes
        r = FLOORS[4]
        self.assertEqual(modes.pick_range(2, 4, 6, None, None, 4, r), (3, 4, []))
        self.assertEqual(modes.pick_range(2, 4, 6, None, 6, 4, r), (3, 6, ["beyond the cap"]))
        self.assertEqual(modes.pick_range(4, 4, 6, None, None, 4, r)[:2], (5, 4))   # nothing open
        with self.assertRaises(ValueError):
            modes.pick_range(2, 4, 6, 5, 3, 4, r)
        with self.assertRaises(ValueError):
            modes.pick_range(2, 4, 6, None, 7, 4, r)                        # not in IdolTowerFloor


class DuraCommand(unittest.TestCase):
    def test_a_floor_no_team_fits_is_passed_over(self):   # OPT-70
        from tools import modes
        with tempfile.TemporaryDirectory() as tmp:
            groups = []

            def main(argv):
                group = argv[argv.index("--battle") + 1].split(":")[0]
                groups.append(group)
                if group == "302":
                    raise lineup.NoTeamFits("stage 302: none of the 1 teams fits the field; why")
                row = {"team": [1, 2, 3, 4, 5], "wins": 3, "damage": 9}
                Path(argv[argv.index("--json") + 1]).write_text(json.dumps(
                    {"inputs": {"seed_list": [1, 2, 3]}, "stages": {group: {"ranking": [row], "placed": []}}}))
                return 0
            with mock.patch.object(modes, "results_folder", return_value=Path(tmp)), \
                    mock.patch.object(modes, "floor_team", return_value=([1, 2, 3, 4, 5], None)), \
                    mock.patch.object(lineup, "main", side_effect=main):
                code, text = self.run_show("--date", "2026-12-06", show=False)
        self.assertEqual((code, groups), (0, ["302", "303", "304"]))
        self.assertIn("  floor 2: not played, stage 302: none of the 1 teams fits the field; why", text)
        self.assertIn("tower 3 floors 2-4: 2 of 2 floors have a team that wins every seed; first floor without one: none; "
                      "not played, no team fits: 1 (floor 2)\n", text)

    def test_the_summary_names_the_floors_when_no_floor_was_played(self):
        from tools import modes
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(modes, "results_folder", return_value=Path(tmp)), \
                mock.patch.object(modes, "floor_team", return_value=([1, 2, 3, 4, 5], None)), \
                mock.patch.object(lineup, "main", side_effect=lineup.NoTeamFits("why")):
            code, text = self.run_show("--date", "2026-12-06", show=False)
        self.assertEqual(code, 0)
        self.assertIn("0 of 0 floors have a team that wins every seed; first floor without one: none; "
                      "not played, no team fits: 3 (floor 2-4)\n", text)

    def run_show(self, *extra, sched=True, done=((3, 1), (4, 2)), show=True):
        from types import SimpleNamespace as N
        from tools import modes
        user = N(schedules=[N(id=900, openTs=OPEN, closeTs=0)] if sched else [],
                 idolTower=N(baseInfos=[N(id=i, maxFinishedFloor=f) for i, f in done]))
        acc = {"user": user, "user_dir": "x/cap", "user_ms": T0 * 1000}
        out = io.StringIO()
        with mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch.object(modes, "newest_reply", return_value=None), \
                mock.patch.object(modes, "default_state", return_value=[]), \
                mock.patch.object(modes, "read_idol_config", return_value=(PERIOD, FLOORS, [900])), \
                mock.patch.object(modes, "read_units", return_value={}), \
                mock.patch.object(modes, "team_limits", return_value=NOLIM), \
                mock.patch.object(modes, "group_mode", return_value=73), \
                mock.patch.object(modes, "own_pool", return_value=[]), \
                mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.object(modes.accounts, "read_account", return_value={**acc, "name": None, "uid": 5, "note": "n"}):
            code = parse("dura", "cap", *(["--show"] if show else []), *extra, out=out)
        return code, out.getvalue()

    def test_accepts(self):
        code, text = self.run_show("--date", "2026-12-06")                 # day 29: tower 3, cap 4, done 1
        self.assertEqual(code, 0)
        self.assertIn("day 29", text)
        self.assertIn("tower 3 (IdolTowerPeriod day 29), cap 4", text)
        self.assertIn("floors 2-4", text)
        text = self.run_show("--date", "2026-12-07")[1]                     # day 30: tower 4, cap 6, done 2
        self.assertIn("tower 4 (IdolTowerPeriod day 30), cap 6", text)
        self.assertIn("floors 3-6", text)
        self.assertIn("floors 3-6", self.run_show("--date", "2026-12-07", "--to-floor", "6")[1])
        self.assertIn("(beyond the cap)", self.run_show("--date", "2026-12-06", "--tower", "4", "--to-floor", "6")[1])
        # from above the cap: 0 floors open, exit 0
        code, text = self.run_show("--date", "2026-12-06", "--tower", "4", "--from-floor", "5")
        self.assertEqual(code, 0)
        self.assertIn("0 floors open: tower 4 is at its cap until day 30", text)
        # an open time exactly at midnight, on the open day itself
        self.assertIn("day 1", self.run_show("--date", "2026-11-08", "--tower", "3")[1])

    def test_rejects(self):
        for what, argv, kw in (
            ("no schedule in the login", ("--date", "2026-12-07"), {"sched": False}),
            ("a day with no period row", ("--date", "2026-12-05"), {}),
            ("from above to", ("--date", "2026-12-07", "--from-floor", "5", "--to-floor", "4"), {}),
            ("a floor not in the table", ("--date", "2026-12-07", "--to-floor", "9"), {}),
            ("a tower not in the table", ("--date", "2026-12-07", "--tower", "9"), {}),
            ("offset 15", ("--date", "2026-12-07", "--utc-offset", "15"), {}),
            ("offset -13", ("--date", "2026-12-07", "--utc-offset=-13"), {}),
        ):
            code, _ = self.run_show(*argv, **kw)
            self.assertNotIn(code, (0, None), what)
        self.assertEqual(self.run_show("--date", "2026-12-07", "--utc-offset", "14")[0], 0)
        self.assertEqual(self.run_show("--date", "2026-12-07", "--utc-offset=-12")[0], 0)


def store_records(case, *rows):
    """A history store of its own for the test `case`, with a stored record per row (battle group, heroes, teams=1)."""
    from tests.test_records import hero_units, put_record
    from tools import records
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    p = mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(Path(tmp.name).resolve() / "history")})
    p.start()
    case.addCleanup(p.stop)
    with records.open_store(Path(os.environ["GAMELAB_HISTORY_DIR"])) as st:
        for i, (group, heroes, *teams) in enumerate(rows):
            put_record(st.db, f"secret-record-{i}", group, hero_units(*heroes), *teams)
        st.db.commit()


class DuraCarry(unittest.TestCase):
    """OPT-73: `--carry` and `--searches` of `dura`: tower 3 on day 29, floors 2 to 4 open. `tools.lineup` is a fake that writes the
    file a real run writes."""

    TEAM, LOW, FULL = [1, 2, 3, 4, 5], [2, 3, 4, 5, 6], "1,2,3,4,5,6"
    DATE = "2026-12-06"
    GO = ("--carry", "--searches", "9")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.wins = {}              # (floor, pool) -> wins of 3; anything else loses
        self.limits, self.mode75 = {}, set()
        self.code = 0

    def doc(self, group, team, wins, state="now", pack="p", login=T0 * 1000, **inputs):
        return {"inputs": {"seed_list": [1, 2, 3], "pack_hash": pack, "size": 5,
                           "account": {"uid": 5, "state": state, "login_ms": login}, **inputs},
                "stages": {str(group): {"ranking": [{"team": team, "wins": wins, "damage": 9}], "placed": []}}}

    def name(self, floor, date=DATE):
        return f"dura-{date}-t3-f{floor}.json"

    def save(self, floor, team, wins=3, date="2026-12-01", group=None, **kw):
        (self.folder / self.name(floor, date)).write_text(json.dumps(self.doc(group or 300 + floor, team, wins, **kw)))

    def lineup_main(self, argv):
        self.calls.append(argv)
        if "--plan" in argv:
            return 0
        group, pool = int(argv[argv.index("--battle") + 1].split(":")[0]), argv[argv.index("--pool") + 1]
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps(
            self.doc(group, [int(x) for x in pool.split(",")][:5], self.wins.get((group - 300, pool), 0), pool=pool)))
        return self.code

    def play(self, *argv):
        from types import SimpleNamespace as N
        from tools import modes
        user = N(schedules=[N(id=900, openTs=OPEN, closeTs=0)], idolTower=N(baseInfos=[N(id=3, maxFinishedFloor=1)]),
                 heroes=[N(tid=h) for h in range(1, 7)])
        acc = {"user": user, "user_dir": "x/cap", "user_ms": T0 * 1000, "name": None, "uid": 5, "note": "n"}
        out, self.calls = io.StringIO(), []
        fakes = {
            "newest_reply": lambda *a, **k: None, "default_state": lambda *a: [], "report_hires": lambda *a: None,
            "read_idol_config": lambda lua: (PERIOD, FLOORS, [900]), "read_units": lambda lua: {h: (1, 1) for h in range(1, 7)},
            "team_limits": lambda lua, g: self.limits.get(g - 300, NOLIM),
            "group_mode": lambda lua, g: 75 if g - 300 in self.mode75 else 73,
            "own_pool": lambda *a, keep: [h for h in range(1, 7) if keep(h)],
            "own_pools": lambda *a, keep: [[h for h in range(1, 7) if keep(h)][:n] for n in a[4]], "results_folder": lambda args: self.folder}
        with mock.patch.multiple("gamelab.sim.host", available=lambda: True, pool=lambda: None, new_runtime=mock.DEFAULT,
                                 load=mock.DEFAULT), \
                mock.patch.multiple(modes, **fakes), mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.multiple(modes.accounts, read_account=lambda *a, **k: acc, leave_out_expired_hires=lambda *a, **k: set()), \
                mock.patch.multiple(lineup, play_account=lambda *a: (None, {}), account_state=lambda data: "now",
                                    pack_hash=lambda: "p", main=lambda argv: self.lineup_main(argv)):
            code = parse("dura", "cap", "--date", self.DATE, *argv, out=out)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.suffix != ".json"], [])   # no carry file is left
        return code, out.getvalue()

    def played(self):
        return [(int(a[a.index("--battle") + 1][:3]) - 300, a[a.index("--pool") + 1]) for a in self.calls]

    def team(self, heroes):
        return ",".join(map(str, heroes))

    def test_without_carry_the_argv_and_the_output_are_as_before(self):
        self.save(2, self.TEAM, date=self.DATE)   # a saved floor is played again, as before
        self.limits, self.mode75 = {3: {**NOLIM, "allow": frozenset({1, 2})}}, {4}
        self.wins = {(2, self.FULL): 3, (4, self.FULL): 2}
        code, text = self.play("--account-from", "none", "--", "--top", "4")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [
            ["cap", "--battle", f"30{f}:0", "--battle-kind", "dura", "--score", "win", "--pool", self.FULL, "--json",
             str(self.folder / self.name(f)), "--account-from", "none", "--uid", "5", "--top", "4"] for f in (2, 4)])
        self.assertEqual(text.split("login of cap, ")[1].split(" UTC)\n", 1)[1], """\
  floors 2-4
  floor 3: not enough allowed heroes: 2 of 5 (LIMITS)
UNVERIFIED: mode 75 has no reference battle
Dura's Trials 2026-12-06: tower 3 floors 2-4: 1 of 2 floors have a team that wins every seed; first floor without one: 4
  floor 2: 3 of 3 wins, damage 0.0B: [1, 2, 3, 4, 5]
  floor 4: 2 of 3 wins, damage 0.0B: [1, 2, 3, 4, 5]
""".replace("LIMITS", __import__("tools.modes", fromlist=["x"]).limits_text(self.limits[3])))

    def test_saved_carried_and_searched(self):
        self.save(2, self.LOW, date=self.DATE)
        self.wins = {(3, self.team(self.LOW)): 3, (4, self.FULL): 3}
        code, text = self.play(*self.GO)
        self.assertEqual((code, self.played()), (0, [(3, self.team(self.LOW)), (4, self.team(self.LOW)), (4, self.FULL)]))
        self.assertIn("--place", self.calls[0])
        self.assertIn("floor 2: saved, 3 of 3 wins", text)
        self.assertIn("Dura's Trials 2026-12-06: tower 3 floors 2-4: 3 of 3 floors have a team that wins every seed (1 saved before, "
                      "1 carried, 1 searched); floors left open: none\n", text)

    def test_the_order_of_a_search_reaches_the_search_and_not_the_carried_team(self):
        early = ("--search-order", "speed", "--search-budget=200", "--search-further", "on")
        self.save(2, self.LOW, date=self.DATE)
        self.wins = {(3, self.FULL): 3, (4, self.FULL): 3}
        self.assertEqual(self.play(*self.GO, "--", *early)[0], 0)
        self.assertEqual({a[a.index("--pool") + 1] == self.FULL for a in self.calls}, {True, False})
        for argv in self.calls:
            search = argv[argv.index("--pool") + 1] == self.FULL
            self.assertEqual([x for x in argv if x in early], list(early) if search else [])
        self.play("--", *early)
        self.assertTrue(self.calls and all(a[-5:] == list(early) for a in self.calls))

    def test_rejected_options(self):
        for argv in (("--searches", "1"), ("--carry", "--searches", "-1"), ("--carry", "--", "--pool", "1,2,3,4,5"),
                     ("--carry", "--", "--pool=1"), ("--carry", "--", "--score", "damage"), ("--carry", "--", "--see", "3")):
            with self.subTest(argv=argv):
                self.assertEqual(self.play(*argv)[0], "bad")
                self.assertEqual(self.calls, [])

    def test_a_carried_team_outside_the_floors_limits_is_passed_over(self):
        self.save(2, self.TEAM, date=self.DATE)
        self.save(1, self.LOW)
        self.limits = {3: {**NOLIM, "allow": frozenset(self.LOW)}}
        self.play("--carry", "--to-floor", "3")
        self.assertEqual(self.played(), [(3, self.team(self.LOW))])

    def test_a_floor_whose_count_limit_refuses_the_team_or_with_too_few_heroes_is_skipped(self):
        self.save(2, self.TEAM, date=self.DATE)
        for lim, why in (({"count": (4, "less_equal")}, "team size 5 is outside the count limit"),
                         ({"allow": frozenset({1, 2})}, "not enough allowed heroes: 2 of 5")):
            with self.subTest(why=why):
                self.limits = {3: {**NOLIM, **lim}}
                code, text = self.play("--carry")
                self.assertEqual((code, self.played()), (0, [(4, self.team(self.TEAM))]))
                self.assertIn(f"  floor 3: {why}", text)
                self.assertIn("floors left open: 3-4\n", text)
        self.wins = {(4, self.team(self.TEAM)): 3}
        self.assertIn("2 of 3 floors have a team that wins every seed (1 saved before, 1 carried, 0 searched); floors left open: 3\n",
                      self.play("--carry")[1])

    def test_mode_75_is_unverified_also_when_the_floor_is_saved(self):
        self.save(2, self.TEAM, date=self.DATE)
        self.mode75 = {2, 3}
        self.assertEqual(self.play("--carry")[1].count("UNVERIFIED: mode 75 has no reference battle"), 2)

    def test_a_floor_without_a_winner_does_not_end_the_run(self):
        self.wins = {(4, self.FULL): 3}
        code, text = self.play(*self.GO)
        self.assertEqual(code, 0)
        self.assertIn("blocker: floor 2, closest try 0 of 3\n", text)
        self.assertIn("blocker: floor 3, closest try 0 of 3\n", text)
        self.assertIn("1 of 3 floors have a team that wins every seed (0 saved before, 0 carried, 1 searched); floors left open: 2-3\n", text)
        code, text = self.play(*self.GO)   # today's failed searches are not repeated
        self.assertNotIn(self.FULL, [p for _, p in self.played()])
        self.assertIn("(searched before: " + self.name(2), text)

    def test_a_lost_search_with_host_errors_is_made_again(self):
        doc = self.doc(302, self.TEAM, 0, pool=self.FULL)
        for errors, again in ((5, True), (0, False)):
            doc["stages"]["302"]["phase1"] = {"battles": 6, "host_errors": errors}
            (self.folder / self.name(2)).write_text(json.dumps(doc))
            with self.subTest(errors=errors):
                text = self.play(*self.GO, "--to-floor", "2")[1]
                self.assertEqual((self.FULL in [p for _, p in self.played()], "searched before" in text), (again, not again))

    def test_with_no_search_left_the_next_floor_is_tried(self):
        self.save(1, self.TEAM)
        self.wins = {(4, self.team(self.TEAM)): 3}
        code, text = self.play("--carry")
        self.assertEqual((code, self.played()), (0, [(f, self.team(self.TEAM)) for f in (2, 3, 4)]))
        self.assertIn("\nfloor 2 needs a search\n", text)
        self.assertIn("\nfloor 3 needs a search\n", text)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [self.name(1, "2026-12-01"), self.name(4)])

    def test_a_pool_that_does_not_fit_is_left_open_and_the_next_floor_is_tried(self):
        real = self.lineup_main

        def main(argv):
            if not self.calls:
                self.calls.append(argv)
                raise lineup.NoTeamFits("why")
            return real(argv)
        self.wins = {(3, self.FULL): 3, (4, self.team(self.TEAM)): 3}
        with mock.patch.object(self, "lineup_main", side_effect=main):
            code, text = self.play("--carry", "--searches", "1")   # no battle, so the search is not used up
        self.assertEqual((code, len(self.calls)), (0, 3))
        self.assertIn("blocker: floor 2, why\n", text)
        self.assertIn("floors left open: 2\n", text)

    def test_an_exit_code_of_lineup_ends_the_run(self):
        self.save(1, self.TEAM)
        self.code = 3
        self.assertEqual((self.play(*self.GO)[0], len(self.calls)), (3, 1))   # `play` checks that no carry file is left

    def test_a_winner_of_another_group_login_state_or_pack_is_not_saved(self):
        for kw in ({"group": 999}, {"login": 1}, {"state": "old"}, {"pack": "old"}):
            with self.subTest(**kw):
                self.save(2, self.TEAM, date=self.DATE, **kw)
                text = self.play("--carry", "--to-floor", "2")[1]
                self.assertNotIn("floor 2: saved", text)
                self.assertEqual(self.played(), [(2, self.team(self.TEAM))])

    def test_a_legend_trial_file_is_no_source(self):
        (self.folder / "legend-trial-2026-12-01-t3-f1.json").write_text(json.dumps(self.doc(1, self.TEAM, 3)))
        self.assertEqual((self.play("--carry")[0], self.calls), (0, []))

    def test_records_need_carry(self):
        self.assertEqual((self.play("--records")[0], self.calls), ("bad", []))
        self.assertEqual((self.play("--records", "--carry", "--report")[0], self.calls), ("bad", []))

    def test_record_heroes_join_the_search_and_are_played_first(self):
        store_records(self, (302, [2, 3, 4, 5, 6]), (303, [1, 2, 3, 5, 6]), (304, [1, 2, 3, 4, 5]))
        self.limits = {3: {**NOLIM, "allow": frozenset({1, 2, 3, 4, 5})}}   # hero 6 is a record's, but not allowed on floor 3
        cut, team = "2,3,4,5,6", "1,2,3,4,5"
        self.wins = {(2, cut): 3, (3, team): 3}
        code, text = self.play(*self.GO, "--records", "--extra", "4")
        self.assertEqual((code, self.played()), (0, [(2, cut), (3, team), (4, team), (4, team)]))
        self.assertIn("  record formations: 3 groups, 3 formations, newest fetch none\n", text)
        self.assertIn("  floor 2: 1 stored records, 5 of their 5 heroes owned and allowed: 1 teams\n", text)
        self.assertIn("  floor 3: 1 stored records, 4 of their 5 heroes owned and allowed: too few for a team\n", text)
        self.assertIn("  floor 4: 1 stored records, 5 of their 5 heroes owned and allowed: the whole pool of the search, not played twice\n", text)
        self.assertIn("  floor 4: no winner with 5 of 6 owned heroes tried\n", text)
        self.assertIn("(0 saved before, 0 carried, 1 record heroes, 1 searched); floors left open: 4\n", text)
        ladder = {f: json.loads((self.folder / self.name(f)).read_text())["inputs"]["ladder"] for f in (2, 3, 4)}
        self.assertEqual(ladder[4], {"step": "search", "pool": 5, "of": 6, "record_heroes": 1})
        self.assertEqual(ladder[3], {"step": "search", "pool": 5, "of": 5, "record_heroes": 1})
        self.assertEqual({k: v for k, v in ladder[2].items() if k != "forms"},
                         {"step": "records", "pool": 6, "of": 6, "heroes": 5, "formations": 1})

    def test_records_that_make_a_too_small_pool_large_enough(self):
        store_records(self, (302, [2, 3, 4, 5, 6]))
        code, text = self.play("--carry", "--records", "--extra", "2", "--to-floor", "3")
        self.assertEqual((code, self.played()), (0, [(2, "2,3,4,5,6")]))
        self.assertIn("\nfloor 2 needs a search\n", text)
        self.assertIn("  floor 3: not enough allowed heroes: 2 of 5", text)

    def test_plan_prints_one_search_and_plays_nothing(self):
        code, text = self.play(*self.GO, "--", "--plan")
        self.assertEqual((code, self.played(), list(self.folder.iterdir())), (0, [(2, self.FULL)], []))
        self.assertIn("at most 2 teams a floor, 6 battles a floor, 18 for 3 floors; full searches left: 9", text)


LEG_ACTIVE = "ed.ConditionX.EpActiveDays()>=1"
LEG_23 = "ed.ConditionX.IsSeasonPhase(2) or ed.ConditionX.IsSeasonPhase(3)"
LEG_3 = "ed.ConditionX.IsSeasonPhase(3)"
# type 1: floors 1-2 open, 3 from phase 2, 4 from phase 3; type 3: floor 1 EpActiveDays, 2 from phase 3
LEG_FLOORS = {1: {1: (9101001, 9, "true"), 2: (9101002, 0, "true"), 3: (9101003, 5, LEG_23), 4: (9101004, 0, LEG_3)},
              3: {1: (9104001, 0, LEG_ACTIVE), 2: (9104002, 0, LEG_3)}}
LEG_RACES = {9101001: [1], 9101002: [1], 9101003: [1], 9101004: [1], 9104001: [3], 9104002: [3]}
LEG_UNITS = {10: 1, 11: 2, 12: 3, 13: 1, 14: 4}
LEG_PHASES = [{"phase": 1, "open": 0, "close": T0 - 3 * D, "lines": []},
              {"phase": 2, "open": T0 - 3 * D + 1, "close": T0 - D - 1, "lines": []},
              {"phase": 3, "open": T0 - D, "close": 0, "lines": []}]


class LegendTrial(unittest.TestCase):
    def test_floor_to_group_and_rule(self):
        self.assertEqual(LEG_FLOORS[1][1][:2], (9101001, 9))     # read from the table, not computed

    def test_unlock_shapes_by_phase(self):
        from tools import modes
        for cond, want in (("true", (True, True, True)), (LEG_ACTIVE, (True, True, True)),
                           (LEG_23, (False, True, True)), (LEG_3, (False, False, True))):
            self.assertEqual(tuple(modes.unlocked(cond, ph, 5) for ph in (1, 2, 3)), want, cond)
        self.assertEqual([modes.legend_cap(LEG_FLOORS[1], ph, 5) for ph in (1, 2, 3)], [2, 3, 4])
        self.assertEqual([modes.legend_cap(LEG_FLOORS[3], ph, 5) for ph in (1, 2, 3)], [1, 1, 2])

    def test_unknown_shape_is_rejected_and_named(self):
        from tools import modes
        for bad in ("ed.ConditionX.Level()>=5", "false", "ed.ConditionX.IsSeasonPhase(2) and 1", ""):
            with self.assertRaises(ValueError) as cm:
                modes.unlocked(bad, 3)
            self.assertIn(repr(bad), str(cm.exception))

    def test_race_filter_from_a_prlimit_chain(self):
        from tools import modes
        self.assertEqual(modes.race_pool([10, 11, 12, 13, 14, 99], LEG_UNITS, LEG_RACES[9101001]), [10, 13])
        self.assertEqual(modes.race_pool([10, 11], LEG_UNITS, [1, 2]), [10, 11])
        self.assertEqual(modes.race_pool([10, 99], LEG_UNITS, []), [10, 99])          # no limit: everyone

    def test_open_towers_from_a_panel_reply(self):
        from tools import modes
        entries = [(1, 140, True), (2, 140, False), (3, 12, True)]
        self.assertEqual(modes.legend_open(entries), [(1, 140), (3, 12)])
        self.assertEqual(modes.legend_open(entries, 2), [(2, 140)])                   # --tower overrides
        self.assertEqual(modes.legend_open(entries, 4), [(4, 0)])                     # no entry: nothing finished

    def run_show(self, *extra, phase_date="2026-12-07"):
        from types import SimpleNamespace as N
        from tools import modes, phase_buff
        e = lambda t, lv, o: N(tower=N(typ=t, level=lv), isOpen=o)
        reply = (N(towerEntries=[e(1, 2, True), e(3, 0, False)]), T0 * 1000, "x/panel")
        out = io.StringIO()
        with mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch.object(modes, "newest_reply", return_value=reply), \
                mock.patch.object(modes, "default_state", return_value=[]), \
                mock.patch.object(modes, "read_legend_config", return_value=(108, LEG_FLOORS, LEG_RACES, LEG_UNITS)), \
                mock.patch.object(phase_buff, "load_config", return_value={"phases": LEG_PHASES}), \
                mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.object(modes.accounts, "read_account", return_value={"user": None, "name": None, "uid": 5, "note": "n"}):
            code = parse("legend-trial", "cap", "--show", "--date", phase_date, *extra, out=out)
        return code, out.getvalue()

    def test_show_prints_open_tower_race_and_floors(self):
        code, text = self.run_show()
        self.assertEqual(code, 0)
        self.assertIn("phase 3", text)
        self.assertIn("tower 1 (Human): finished floor 2, cap 4", text)
        self.assertIn("floors 3-4", text)
        self.assertNotIn("tower 3", text)                                              # closed in the reply
        self.assertIn("floors 3-3", self.run_show(phase_date="2026-12-05")[1])         # phase 2: cap 3
        self.assertIn("tower 3 (Orc)", self.run_show("--tower", "3")[1])

    def test_from_floor_above_cap_prints_zero_floors_open(self):
        code, text = self.run_show("--tower", "3", "--from-floor", "2", phase_date="2026-12-05")   # phase 2: cap 1
        self.assertEqual(code, 0)
        self.assertIn("0 floors open", text)

    def test_rejects(self):
        for argv in (("--from-floor", "4", "--to-floor", "3"), ("--to-floor", "9"), ("--tower", "0"),
                     ("--date", "2026-02-30")):
            self.assertNotIn(self.run_show(*argv)[0], (0, None), argv)


class LegendPool(unittest.TestCase):
    """The pool of a floor: the owned roster cut to its races first, then ranked."""

    # tid -> (race, gs): 6 Human, 3 Orc, 5 Elf
    ROSTER = {**{t: (1, 100 - t) for t in range(1, 7)}, **{t: (3, 50 - t) for t in range(20, 23)},
              **{t: (2, 70 - t) for t in range(30, 35)}}

    def acc(self):
        from collections import Counter
        from types import SimpleNamespace as N
        return {"user": N(heroes=[N(tid=t, gs=g) for t, (_, g) in self.ROSTER.items()]), "uid": 5,
                "deployed": Counter({3: 2}), "user_dir": "x/cap", "user_ms": T0 * 1000}

    def keep(self, allowed):
        from tools import modes
        units = {t: r for t, (r, _) in self.ROSTER.items()}
        return lambda h: bool(modes.race_pool([h], units, allowed))

    def test_filtered_pool_per_race(self):
        from tools import modes
        with mock.patch.object(modes, "own_battles", return_value=[]):
            got = {r: modes.own_pool([], self.acc(), None, b"", 20, (20,), keep=self.keep([r])) for r in (1, 2, 3)}
            unfiltered = modes.own_pool([], self.acc(), None, b"", 0, (20,))
        self.assertEqual(got[1], [3, 1, 2, 4, 5, 6])           # stage-record hero 3 first, then by strength
        self.assertEqual(got[2], [30, 31, 32, 33, 34])
        self.assertEqual(got[3], [20, 21, 22])
        self.assertEqual(unfiltered, [3])                      # extra 0: only the stage-record hero, whatever its race

    def play(self, *extra, spy=None):
        from types import SimpleNamespace as N
        from tools import modes, phase_buff
        e = lambda t, lv, o: N(tower=N(typ=t, level=lv), isOpen=o)
        reply = (N(towerEntries=[e(1, 0, True), e(3, 0, True)]), T0 * 1000, "x/panel")
        out, calls = io.StringIO(), []
        units = {t: r for t, (r, _) in self.ROSTER.items()}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch.object(modes, "newest_reply", return_value=reply), \
                mock.patch.object(modes, "default_state", return_value=[]), \
                mock.patch.object(modes, "own_battles", return_value=[]), \
                mock.patch.object(modes, "own_pool", spy or modes.own_pool), \
                mock.patch.object(modes, "work_dir", return_value=Path(tmp)), \
                mock.patch.object(modes, "read_legend_config", return_value=(108, LEG_FLOORS, LEG_RACES, units)), \
                mock.patch.object(phase_buff, "load_config", return_value={"phases": LEG_PHASES}), \
                mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.object(modes.accounts, "read_account", return_value={**self.acc(), "name": None, "note": "n"}), \
                mock.patch.object(modes.lineup, "main", side_effect=lambda a: calls.append(a) or 0):
            code = parse("legend-trial", "cap", "--date", "2026-12-07", *extra, "--", "--plan", out=out)
        return code, out.getvalue(), calls

    def test_a_smaller_pool_is_the_beginning_of_the_whole_order(self):   # OPT-73
        from tools import modes
        own = [("d", None, 0, "p", None, "out")]
        with mock.patch.object(modes, "own_battles", return_value=own) as read, \
                mock.patch.object(modes, "recorded_team", return_value=([33, 5, 99], 0)):
            order, *pools = modes.own_pools([], self.acc(), None, b"", (None, 0, 1, 4, 20), (20,))
            self.assertEqual(read.call_count, 1)
            self.assertEqual(modes.own_pool([], self.acc(), None, b"", 4, (20,)), pools[2])
        self.assertEqual((sorted(order), order[:4]), (sorted(self.ROSTER), [5, 33, 3, 1]))
        for pool in pools:
            self.assertEqual(pool, order[:len(pool)])

    def test_extra_default_is_20_and_an_explicit_value_is_used_as_given(self):
        from tools import modes
        got = []
        real = modes.own_pool
        spy = lambda *a, **k: got.append(a[4]) or real(*a, **k)  # noqa: E731
        self.play(spy=spy)
        self.play("--extra", "0", spy=spy)
        self.play("--extra", "7", spy=spy)
        self.assertEqual((modes.LEGEND_EXTRA, set(got)), (20, {20, 0, 7}))   # default 20, explicit 0, explicit 7
        self.assertEqual((got[0], got[-1]), (20, 7))

    def test_a_race_with_too_few_heroes_is_reported_and_the_command_continues(self):
        code, text, calls = self.play()
        self.assertEqual(code, 0)
        # tower 1 (Human, 6 heroes): floors 1-4 played; tower 3 (Orc, 3 heroes): both floors reported, no crash
        self.assertEqual(len(calls), 4)
        self.assertEqual({a[a.index("--pool") + 1] for a in calls}, {"3,1,2,4,5,6"})
        self.assertIn("floor 1: not enough heroes of Orc: 3", text)
        self.assertIn("floor 2: not enough heroes of Orc: 3", text)

    def test_size_option_is_read_from_the_lineup_options(self):
        from tools import modes
        self.assertEqual(modes.size_of(["--plan"]), 5)
        self.assertEqual(modes.size_of(["--size", "4"]), 4)
        self.assertEqual(modes.size_of(["--size=3"]), 3)


class LegendRecords:
    """OPT-73: `--records` of the floor ladder. Hero 3 is the stage record's, so the order is 3, 1, 2, 4, 5, 6."""

    REC = ("--tower", "1", "--carry", "--records")
    G2 = 9101002

    def ladder(self, floor):
        return json.loads((self.folder / self.name(floor)).read_text())["inputs"].get("ladder")

    def floor2(self, *more):
        return self.play(*self.REC, "--from-floor", "2", "--to-floor", "2", *more)

    def test_records_go_with_carry_and_not_with_report(self):
        for argv in (("--records",), ("--records", "--report"), ("--records", "--carry", "--report")):
            with self.subTest(argv=argv):
                self.assertEqual((self.play("--tower", "1", *argv)[0], self.calls), ("bad", []))

    def test_without_records_no_formation_is_read(self):
        from tools import lineup_seeds
        with mock.patch.object(lineup_seeds, "load_formations", side_effect=AssertionError("read")):
            text = self.play("--tower", "1", "--carry", "--searches", "1")[1]
        self.assertEqual(self.played(), [self.FULL])
        self.assertIn("(0 saved before, 0 carried, 0 searched); stopped at floor: 1\n", text)
        for word in ("record", "no winner with"):
            self.assertNotIn(word, text)
        self.assertEqual(self.ladder(1), {"step": "search", "pool": 6, "of": 6, "record_heroes": 0})

    def test_a_carried_file_says_so(self):
        self.save(1, self.TEAM)
        self.wins = {(2, self.team(self.TEAM)): 3}
        self.play("--tower", "1", "--carry", "--from-floor", "2", "--to-floor", "2", "--extra", "4")
        self.assertEqual(self.ladder(2), {"step": "carry", "pool": 5, "of": 6})

    def test_the_record_heroes_win(self):
        store_records(self, (self.G2, [6, 5, 4, 3, 2]), (self.G2, [2, 3, 4, 5, 77]), (self.G2, [1, 2, 3, 4, 5], 2), (55, self.TEAM))
        self.wins = {(2, "3,2,4,5,6"): 3}
        code, text = self.floor2("--extra", "3", "--", "--place", "3", "--fit", "9")
        self.assertEqual((code, self.played()), (0, ["3,2,4,5,6"]))   # in the order of the search, not of the record
        self.assertEqual(self.calls[0][-2:], ["--place", "0"])
        self.assertNotIn("--fit", self.calls[0])
        got = self.ladder(2)
        self.assertRegex(got.pop("forms"), "^[0-9a-f]{16}$")
        self.assertEqual(got, {"step": "records", "pool": 6, "of": 6, "heroes": 5, "formations": 2})
        self.assertEqual(json.loads((self.folder / self.name(2)).read_text())["inputs"]["pool"], "3,2,4,5,6")
        self.assertIn("1 of 1 floors have a team that wins every seed (0 saved before, 0 carried, 1 record heroes, 0 searched); "
                      "stopped at floor: none\n", text)
        self.assertNotIn("secret-record", text + (self.folder / self.name(2)).read_text())
        text = self.floor2("--extra", "3")[1]                          # a restart
        self.assertEqual(self.calls, [])
        self.assertIn("floor 2: saved, 3 of 3 wins", text)

    def test_the_record_heroes_fail(self):
        store_records(self, (self.G2, [2, 3, 4, 5, 6]))
        for more, played, step in (((), ["3,2,4,5,6"], None), (("--searches", "1"), ["3,2,4,5,6", self.FULL], "search")):
            with self.subTest(more=more):
                code, text = self.floor2("--extra", "4", *more)
                self.assertEqual((code, self.played(), bool(self.saved())), (0, played, step is not None))
                self.assertIn("the best team of the record heroes wins 0 of 3\n", text)
                self.assertEqual("\nfloor 2 needs a search\n" in text, step is None)
                self.assertEqual("  floor 2: no winner with 6 of 6 owned heroes tried\n" in text, step is not None)
        self.assertEqual(self.ladder(2), {"step": "search", "pool": 6, "of": 6, "record_heroes": 1})

    def test_an_owned_hero_no_record_uses_stays_out_and_extra_is_kept(self):
        store_records(self, (self.G2, [1, 2, 3, 4, 6]))
        text = self.floor2("--extra", "3", "--searches", "1")[1]       # default 3,1,2,4; 6 is added, 5 is in neither
        self.assertEqual(self.played(), ["3,1,2,4,6"])                 # the cut is the whole pool: one search
        self.assertIn("not played twice\n", text)
        self.assertIn("no winner with 5 of 6 owned heroes tried\n", text)

    def test_a_hero_of_another_race_or_with_an_ended_hire_is_in_neither(self):
        store_records(self, (self.G2, [1, 2, 3, 4, 20]), (self.G2, [1, 2, 3, 5, 6]))
        self.hired = {6}
        text = self.floor2("--extra", "4", "--searches", "1")[1]
        self.assertEqual(self.played(), ["3,1,2,4,5"])
        self.assertIn("2 stored records, 5 of their 7 heroes owned and allowed", text)

    def test_a_floor_without_a_record(self):
        store_records(self, (9101001, [2, 3, 4, 5, 6]))
        self.wins = {(1, "3,2,4,5,6"): 3, (2, "3,1,2,4,5"): 2}
        text = self.play(*self.REC, "--to-floor", "2", "--extra", "4", "--searches", "1")[1]
        self.assertEqual(self.played(), ["3,2,4,5,6", "3,2,4,5,6", "3,1,2,4,5"])   # floor 1's cut, carried up, floor 2's default pool
        self.assertIn("  floor 2: no stored record, the default pool of 5\n", text)

    def test_a_cut_smaller_than_a_team(self):
        store_records(self, (self.G2, [1, 2, 77, 78, 79]))
        text = self.floor2("--searches", "1")[1]
        self.assertEqual(self.played(), [self.FULL])
        self.assertIn("  floor 2: 1 stored records, 2 of their 5 heroes owned and allowed: too few for a team\n", text)

    def test_an_earlier_search_blocks_only_a_pool_it_held(self):
        store_records(self, (self.G2, [2, 3, 4, 5, 6]))
        self.save(2, self.TEAM, wins=0, date=self.DATE, pool="3,1,2,4,5")
        self.floor2("--extra", "4", "--searches", "1")                 # hero 6 is new
        self.assertEqual(self.played(), ["3,2,4,5,6", self.FULL])
        text = self.floor2("--extra", "4", "--searches", "1")[1]
        self.assertEqual(self.calls, [])
        self.assertIn("(searched before: ", text)
        self.assertIn("  floor 2: no winner with 6 of 6 owned heroes tried\n", text)

    def test_a_wider_extra_searches_a_lost_floor_again(self):
        store_records(self, (self.G2, [1, 2, 3, 4, 77]))
        text = self.floor2("--extra", "4", "--searches", "1")[1]
        self.assertIn("no winner with 5 of 6 owned heroes tried\n", text)
        self.floor2("--extra", "5", "--searches", "1")
        self.assertEqual(self.played(), [self.FULL])

    def test_a_lost_search_with_host_errors_says_so(self):
        store_records(self, (self.G2, [1, 2, 3, 4, 77]))
        real = self.doc
        with mock.patch.object(self, "doc", side_effect=lambda *a, **k: (lambda d: next(iter(d["stages"].values())).update(
                phase1={"battles": 6, "host_errors": 4}) or d)(real(*a, **k))):
            self.assertIn("no winner with 6 of 6 owned heroes tried; 4 battles ended with a host error", self.floor2("--searches", "1")[1])

    def test_no_formation_of_these_floors(self):
        store_records(self, (55, self.TEAM))
        self.wins = {(f, self.FULL): 3 for f in (1, 2)}
        code, text = self.play(*self.REC, "--to-floor", "2", "--searches", "2")
        self.assertEqual((code, self.played()[0]), (0, self.FULL))
        self.assertIn("  record formations: 0 groups, 0 formations, newest fetch none\n", text)
        self.assertNotIn("stored record", text)
        self.assertIn("2 of 2 floors have a team", text)

    def test_formations_that_cannot_be_used_end_the_run_before_a_battle(self):
        self.save(1, self.TEAM)
        store_records(self)
        for text in (None, "{"):                                       # the PC's folder without the file, and with a broken one
            with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_SPOOL_ONLY": "1"}):
                if text:
                    from tools import record_file
                    broken = record_file.path_of(Path(os.environ["GAMELAB_HISTORY_DIR"]))
                    broken.parent.mkdir(parents=True, exist_ok=True)
                    broken.write_text(text)
                code, _ = self.play(*self.REC, "--searches", "1")
            with self.subTest(text=text):
                self.assertIn("scripts/pc.py inputs --push", str(code))
                self.assertEqual(self.calls, [])

    def test_a_history_folder_inside_the_repository_ends_the_run(self):
        from gamelab.paths import REPO_ROOT
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(REPO_ROOT / "tmp-history")}):
            code, _ = self.play(*self.REC)
        self.assertEqual((str(code)[:7], self.calls), ("modes: ", []))

    def test_an_exit_code_in_the_record_step_leaves_no_file(self):
        store_records(self, (self.G2, [2, 3, 4, 5, 6]))
        real = self.lineup_main
        with mock.patch.object(self, "lineup_main", side_effect=lambda argv: real(argv) or 7):
            self.assertEqual(self.floor2("--extra", "4", "--searches", "1")[0], 7)   # `play` checks that no .records file is left
        self.assertEqual((len(self.calls), self.saved()), (1, []))

    def test_record_heroes_that_fit_no_field(self):
        store_records(self, (self.G2, [2, 3, 4, 5, 6]))
        real = self.lineup_main

        def main(argv):
            if not self.calls:
                self.calls.append(argv)
                raise lineup.NoTeamFits("why")
            return real(argv)
        with mock.patch.object(self, "lineup_main", side_effect=main):
            text = self.floor2("--extra", "4", "--searches", "1")[1]
        self.assertEqual(self.played(), ["3,2,4,5,6", self.FULL])
        self.assertIn("  floor 2: the record heroes are not played, why\n", text)

    def test_plan_names_the_largest_cut(self):
        store_records(self, (9101001, [1, 2, 3, 4, 77]), (self.G2, [1, 2, 3, 4, 5]), (self.G2, [1, 2, 3, 4, 6]), (9101003, [2, 3, 4, 5, 6]))
        code, text = self.play(*self.REC, "--extra", "4", "--", "--plan", "--phase1-seeds", "2", "--top", "4")
        # floor 1's cut is too small and floor 2's is its whole pool; floor 3's is one team, so 2 + 3 battles
        self.assertEqual((code, self.played(), self.saved()), (0, [self.FULL], []))
        self.assertIn("9101003:5", self.calls[0])
        self.assertIn("  record heroes: at most 3 battles a floor (floor 3); one full search of floor 3:\n", text)


class LegendCarry(LegendRecords, unittest.TestCase):
    """OPT-63: `--carry`, `--searches` and `--report`. `tools.lineup` is a fake that writes the file a real run writes."""

    TEAM, LOW, FULL = [1, 2, 3, 4, 5], [2, 3, 4, 5, 6], "3,1,2,4,5,6"   # FULL: LegendPool's Human pool of a search
    DATE = "2026-12-07"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "modes"
        self.folder.mkdir()
        self.wins = {}        # (floor, pool) -> wins of 3; anything else loses
        self.progress = [(1, 0, True), (3, 0, False)]
        self.hired = set()

    def doc(self, group, team, wins, state="now", pack="p", login=T0 * 1000, **inputs):
        return {"inputs": {"seed_list": [1, 2, 3], "pack_hash": pack, "size": 5, "account": {"uid": 5, "state": state, "login_ms": login},
                           **inputs},
                "stages": {str(group): {"ranking": [{"team": team, "wins": wins, "damage": 9}], "placed": []}}}

    def name(self, floor, date=DATE, tower=1):
        return f"legend-trial-{date}-t{tower}-f{floor}.json"

    def save(self, floor, team, wins=3, date="2026-12-01", tower=1, **kw):
        group = LEG_FLOORS[tower][floor][0] if floor in LEG_FLOORS[tower] else 9109999
        (self.folder / self.name(floor, date, tower)).write_text(json.dumps(self.doc(group, team, wins, **kw)))

    def lineup_main(self, argv):
        self.calls.append(argv)
        if "--plan" in argv:
            return 0
        get = lambda o: argv[len(argv) - 1 - argv[::-1].index(o) + 1]  # noqa: E731
        group, team = int(get("--battle").split(":")[0]), get("--pool")
        floor = next(f for rows in LEG_FLOORS.values() for f, r in rows.items() if r[0] == group)
        heroes = [int(x) for x in team.split(",")]
        Path(get("--json")).write_text(json.dumps(self.doc(group, heroes[:5], self.wins.get((floor, team), 0), pool=team)))
        return 0

    def play(self, *argv, acct=LegendPool.acc):
        from tools import modes, phase_buff
        e = lambda t, lv, o: SimpleNamespace(tower=SimpleNamespace(typ=t, level=lv), isOpen=o)  # noqa: E731
        reply = (SimpleNamespace(towerEntries=[e(*x) for x in self.progress]), T0 * 1000, "x/panel")
        out, self.calls = io.StringIO(), []
        units = {t: r for t, (r, _) in LegendPool.ROSTER.items()}
        acc = {**acct(LegendPool()), "name": None, "note": "n"}

        def expire(acc, when, cfg=None):
            acc["user"].heroes = [h for h in acc["user"].heroes if h.tid not in self.hired]
            return self.hired
        with mock.patch("gamelab.sim.host.available", return_value=True), mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch.object(modes, "newest_reply", return_value=reply), \
                mock.patch.object(modes, "default_state", return_value=[]), \
                mock.patch.object(modes, "own_battles", return_value=[]), \
                mock.patch.object(modes, "results_folder", return_value=self.folder), \
                mock.patch.object(modes, "read_legend_config", return_value=(108, LEG_FLOORS, LEG_RACES, units)), \
                mock.patch.object(phase_buff, "load_config", return_value={"phases": LEG_PHASES}), \
                mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.object(modes.accounts, "read_account", return_value=acc), \
                mock.patch.object(modes.accounts, "leave_out_expired_hires", side_effect=expire), \
                mock.patch.object(modes, "report_hires"), \
                mock.patch.object(lineup, "play_account", return_value=(None, {})), \
                mock.patch.object(lineup, "account_state", return_value="now"), \
                mock.patch.object(lineup, "pack_hash", return_value="p"), \
                mock.patch.object(lineup, "main", side_effect=self.lineup_main):
            code = parse("legend-trial", "cap", "--date", self.DATE, *argv, out=out)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.suffix != ".json"], [])   # no carry file is left
        return code, out.getvalue()

    def played(self):
        return [a[a.index("--pool") + 1] for a in self.calls]

    def team(self, heroes):
        return ",".join(map(str, heroes))

    def saved(self):
        return sorted(p.name for p in self.folder.glob(f"legend-trial-{self.DATE}-*"))

    def test_without_carry_the_argv_and_the_output_are_as_before(self):
        self.save(1, self.TEAM, date=self.DATE)
        self.wins = {(1, self.FULL): 3, (2, self.FULL): 2}
        code, text = self.play("--tower", "1", "--from-floor", "1", "--to-floor", "2", "--account-from", "none", "--", "--top", "4")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [
            ["cap", "--battle", f"{g}:{r}", "--battle-kind", "legend-trial", "--score", "win", "--pool", self.FULL, "--json",
             str(self.folder / self.name(f)), "--account-from", "none", "--uid", "5", "--top", "4"]
            for f, g, r in ((1, 9101001, 9), (2, 9101002, 0))])
        self.assertEqual(text, """\
unlock conditions: read 6 of 6; season 108 day 20795
Legend Trial 2026-12-07: season 108 phase 3; progress from tower openPanel reply in panel, PLACE UTC
  tower 1 (Human): finished floor 0, cap 4
  floors 1-2
Legend Trial 2026-12-07: tower 1 (Human) floors 1-2: 1 of 2 floors have a team that wins every seed; first floor without one: 2
  floor 1: 3 of 3 wins, damage 0.0B: [3, 1, 2, 4, 5]
  floor 2: 2 of 3 wins, damage 0.0B: [3, 1, 2, 4, 5]
""".replace("PLACE", datetime.datetime.fromtimestamp(T0, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")))

    def test_a_first_floor_without_a_saved_file_needs_a_search(self):
        code, text = self.play("--tower", "1", "--carry")
        self.assertEqual((code, self.calls), (0, []))
        self.assertIn("\nfloor 1 needs a search\n", text)

    def test_the_team_of_the_floor_below_is_carried_up(self):
        self.save(1, self.TEAM)
        t = self.team(self.TEAM)
        self.wins = {(f, t): 3 for f in (2, 3, 4)}
        code, text = self.play("--tower", "1", "--from-floor", "2", "--carry", "--", "--place", "3", "--fit", "9")
        self.assertEqual((code, self.played()), (0, [t] * 3))
        self.assertEqual(self.calls[0][-2:], ["--place", "0"])
        self.assertNotIn("--fit", self.calls[0])
        self.assertEqual(self.calls[0].count("--place"), 1)
        self.assertEqual(self.saved(), [self.name(f) for f in (2, 3, 4)])
        self.assertIn("at most 2 teams a floor, 6 battles a floor, 18 for 3 floors", text)
        self.assertIn("3 of 3 floors have a team that wins every seed (0 saved before, 3 carried, 0 searched)", text)

    def test_the_own_older_file_comes_first_and_wins(self):
        self.save(1, self.LOW)
        self.save(2, self.TEAM)
        self.wins = {(2, self.team(self.TEAM)): 3}
        self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")
        self.assertEqual(self.played(), [self.team(self.TEAM)])
        self.assertEqual(self.saved(), [self.name(2)])

    def test_the_own_file_fails_and_the_lower_one_wins(self):
        self.save(1, self.LOW)
        self.save(2, self.TEAM)
        self.wins = {(2, self.team(self.LOW)): 3, (2, self.team(self.TEAM)): 2}
        self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")
        self.assertEqual(self.played(), [self.team(self.TEAM), self.team(self.LOW)])
        self.assertEqual(json.loads((self.folder / self.name(2)).read_text())["stages"]["9101002"]["ranking"][0]["team"], self.LOW)

    def test_both_carries_fail(self):
        self.save(1, self.LOW)
        self.save(2, self.TEAM)
        code, text = self.play("--tower", "1", "--from-floor", "2", "--carry", "--searches", "0")
        self.assertEqual((code, len(self.calls), self.saved()), (0, 2, []))
        self.assertIn("\nfloor 2 needs a search\n", text)

    def test_both_files_name_the_same_team_and_it_is_played_once(self):
        self.save(1, self.TEAM)
        self.save(2, self.TEAM)
        self.play("--tower", "1", "--from-floor", "2", "--carry")
        self.assertEqual(self.played(), [self.team(self.TEAM)])

    def test_the_same_heroes_in_another_order_are_another_try(self):
        self.save(1, self.TEAM[::-1])
        self.save(2, self.TEAM)
        self.wins = {(2, self.team(self.TEAM[::-1])): 3}
        _, text = self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")
        self.assertEqual(self.played(), [self.team(self.TEAM), self.team(self.TEAM[::-1])])
        self.assertIn("at most 2 teams a floor, 6 battles a floor", text)

    def test_a_team_that_lost_today_is_not_carried_onto_its_own_floor(self):
        self.save(2, self.TEAM, wins=1, date=self.DATE)
        self.save(1, self.TEAM)   # a lower floor's file names it too
        self.play("--tower", "1", "--from-floor", "2", "--carry")
        self.assertEqual(self.calls, [])

    def test_a_file_of_another_login_with_the_same_state_is_not_saved(self):
        self.save(2, self.TEAM, date=self.DATE, login=1)   # the state hash leaves the heroes' gear out
        self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")
        self.assertEqual(self.played(), [self.team(self.TEAM)])

    def test_a_winner_on_fewer_seeds_than_the_run_is_not_saved(self):
        self.save(2, self.TEAM, date=self.DATE)
        self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry", "--", "--seeds", "10")
        self.assertEqual(self.played(), [self.team(self.TEAM)])
        self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry", "--", "--seeds", "3")
        self.assertEqual(self.calls, [])

    def test_report_counts_no_winner_on_fewer_seeds_than_the_default(self):
        self.save(1, self.TEAM, wins=1, seed_list=[1])
        text = self.play("--tower", "1", "--report")[1]
        self.assertIn("seed: 0 of 4 (3 seeds or more)", text)

    def test_a_winner_with_an_expired_hire_or_a_hero_not_owned_does_not_count(self):
        for heroes, hired in (([1, 2, 3, 4, 77], set()), (self.TEAM, {1})):
            with self.subTest(hired=hired):
                self.hired = hired
                self.save(2, heroes, date=self.DATE)
                text = self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--report")[1]
                self.assertIn("seed: 0 of 1", text)
                text = self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")[1]
                self.assertIn("floor 2 needs a search", text)

    def test_another_owned_winner_of_the_same_file_still_counts(self):
        doc = self.doc(9101002, [1, 2, 3, 4, 77], 3)
        doc["stages"]["9101002"]["ranking"].append({"team": self.LOW, "wins": 3, "damage": 1})
        (self.folder / self.name(2)).write_text(json.dumps(doc))
        self.assertIn("seed: 1 of 1", self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--report")[1])
        self.assertIn(f"floor 2: saved, 3 of 3 wins: {self.LOW}",
                      self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")[1])

    def test_a_search_that_failed_today_is_not_played_again(self):
        go = lambda *more: self.play("--tower", "1", "--carry", "--searches", "1", *more)  # noqa: E731
        self.wins = {(1, self.FULL): 2}
        go()
        self.assertEqual(self.played(), [self.FULL])
        known = f"blocker: floor 1, closest try 2 of 3 (searched before: {self.name(1)})"
        for more in ((), ("--", "--plan")):
            with self.subTest(more=more):
                code, text = go(*more)
                self.assertEqual((code, self.calls), (0, []))
                self.assertIn(known, text)
        self.assertIn(known, self.play("--tower", "1", "--carry")[1])   # no search allowed: still the blocker
        go("--", "--seeds", "4")                                        # other seeds: searched again
        self.assertEqual(self.played(), [self.FULL])

    def test_a_failed_search_of_another_login_date_size_or_smaller_pool_is_searched_again(self):
        for date, kw in ((self.DATE, {"login": 1}), ("2026-12-06", {}), (self.DATE, {"pool": "3,1,2,4,5"}),
                         (self.DATE, {"size": 4})):
            with self.subTest(date=date, **kw):
                for p in self.folder.iterdir():
                    p.unlink()
                self.save(1, [3, 1, 2, 4, 5], wins=1, date=date, **{"pool": self.FULL, **kw})
                self.play("--tower", "1", "--carry", "--searches", "1")
                self.assertEqual(self.played()[-1], self.FULL)

    def test_a_lost_search_with_host_errors_is_made_again(self):
        doc = self.doc(9101001, [3, 1, 2, 4, 5], 1, pool=self.FULL)
        for errors, again in ((5, True), (0, False)):
            doc["stages"]["9101001"]["phase1"] = {"battles": 6, "host_errors": errors}
            (self.folder / self.name(1)).write_text(json.dumps(doc))
            with self.subTest(errors=errors):
                text = self.play("--tower", "1", "--carry", "--searches", "1")[1]
                self.assertEqual((self.FULL in self.played(), "searched before" in text), (again, not again))

    def test_the_order_of_a_search_reaches_the_search_and_not_the_carried_team(self):
        early = ("--search-order", "speed", "--search-budget=200", "--search-further", "on")
        self.save(1, self.TEAM)
        go = ("--tower", "1", "--from-floor", "2", "--to-floor", "2")
        self.play(*go, "--carry", "--searches", "1", "--", *early)
        self.assertEqual(self.played(), [self.team(self.TEAM), self.FULL])
        carried, search = self.calls
        self.assertEqual(carried[-2:], ["--place", "0"])
        self.assertFalse([x for x in carried if x.startswith("--search")])
        self.assertEqual(search[-5:], list(early))
        self.play(*go, "--", *early)
        self.assertEqual([a[-5:] for a in self.calls], [list(early)])

    def test_what_if_and_json_are_refused_before_any_battle(self):
        for argv in (("--what-if", "1:x"), ("--what-if=1:x",), ("--what", "1:x"), ("--json", "x"), ("--js", "x"), ("--js=x",)):
            with self.subTest(argv=argv):
                self.assertEqual(self.play("--tower", "1", "--carry", "--searches", "1", "--", *argv)[0], "bad")
                self.assertEqual(self.calls, [])

    def test_every_option_that_changes_what_is_played_is_refused_by_name(self):
        for argv in (("--score", "damage"), ("--score=damage",), ("--sco", "damage"), ("--std-level", "3"), ("--battle-field", "2"),
                     ("--ults", "auto"), ("--account", "login"), ("--account-from", "none"), ("--uid", "6"), ("--acct", "x"),
                     ("--team", "1,2,3,4,5"), ("--flip",), ("--size", "4"), ("--extra", "3"), ("--artifacts", "none"),
                     ("--stage", "1"), ("--see", "3"), ("--pl",), ("-h",), ("--",), ("stray",),
                     ("--seeds", "3", "stray"), ("--seeds=3", "stray"), ("--top", "4", "--score", "damage")):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with mock.patch.object(contextlib, "redirect_stderr", lambda _: contextlib.redirect_stdout(io.StringIO())), \
                        mock.patch("sys.stderr", err):
                    code, _ = self.play("--tower", "1", "--carry", "--searches", "1", "--", *argv)
                self.assertEqual((code, self.calls), ("bad", []))
                named = argv[-1] if argv[-1] == "stray" else argv[-2] if len(argv) == 4 else argv[0].split("=")[0]
                self.assertIn(f"error: {named} after -- does not go with --carry", err.getvalue())

    def test_every_size_option_and_plan_are_accepted(self):
        from tools import modes
        for o in modes.SIZE_OPTIONS:
            self.assertIsNone(modes.not_size([o, "3", f"{o}=3", "--plan"]), o)
        self.assertIsNone(modes.not_size([]))

    def test_the_size_options_are_those_of_the_second_machine(self):
        from scripts import pc
        from tools import modes
        self.assertEqual(modes.SIZE_OPTIONS, pc.SIZE_OPTIONS)

    def test_a_file_of_another_score_is_no_winner_and_no_source(self):
        self.save(1, self.TEAM, score="damage")
        self.save(2, self.TEAM, score="damage", date=self.DATE)
        go = ("--tower", "1", "--from-floor", "2", "--to-floor", "2")
        self.assertIn("seed: 0 of 1", self.play(*go, "--report")[1])
        code, text = self.play(*go, "--carry")
        self.assertEqual((code, self.calls), (0, []))
        self.assertIn("floor 2 needs a search", text)

    def test_the_help_says_that_a_lost_files_team_is_carried(self):
        out = io.StringIO()
        parse("legend-trial", "--help", out=out)
        self.assertIn("also when that file has no winner", " ".join(out.getvalue().split()))

    def test_a_source_with_a_hero_not_owned_or_an_expired_hire_is_passed_over(self):
        self.save(1, self.LOW)
        for heroes, hired in (([1, 2, 3, 4, 77], set()), (self.TEAM, {1})):
            with self.subTest(hired=hired):
                self.hired = hired
                self.save(2, heroes)
                self.save(3, heroes)         # the floor's own file is checked the same way
                self.play("--tower", "1", "--from-floor", "3", "--to-floor", "3", "--carry")
                self.assertEqual(self.played(), [self.team(self.LOW)])

    def test_a_source_of_another_size_or_race_is_passed_over(self):
        from tools import modes
        files = [{"file": "x", "date": "d", "tower": 1, "floor": f, "result": (t, 3, 3)} for f, t in
                 ((1, self.TEAM), (2, [1, 2, 3, 4]), (3, [1, 2, 3, 4, 30]))]
        got = modes.carry_source(files, 1, 5, [1, 2, 3, 4, 5, 6])
        self.assertEqual([e["floor"] for e in got], [1])
        self.assertEqual(modes.carry_source(files, 2, 5, range(99)), [])   # another tower's teams are not its own

    def test_a_file_of_another_state_or_pack_is_not_saved_but_is_a_source(self):
        from tools import modes
        def state(wins, seeds=3, **kw):
            doc = self.doc(1, self.TEAM, wins, **kw)
            return modes.floor_state({"doc": doc, "result": modes.floor_result(doc)}, (T0 * 1000, "now", "p"), seeds)
        for kw in ({"state": "old"}, {"pack": "old"}, {"login": 1}):
            with self.subTest(**kw):
                self.assertEqual(state(3, **kw), "other")
                self.save(2, self.TEAM, date=self.DATE, **kw)
                self.wins = {(2, self.team(self.TEAM)): 3}
                _, text = self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")
                self.assertEqual(self.played(), [self.team(self.TEAM)])
                _, text = self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")   # now it is today's
                self.assertEqual(self.calls, [])
                self.assertIn("floor 2: saved, 3 of 3 wins", text)
        self.assertEqual(modes.floor_state(None, (1, "now", "p"), 3), "none")
        self.assertEqual((state(2), state(3), state(3, 4)), ("lost", "won", "few"))
        stamp = {"engine": "luajit x"}   # SIM-23: a file without the stamp is of the stock engine
        for saved, now, want in (({}, {}, "won"), ({**stamp, "confirmed": {}}, stamp, "won"), (stamp, stamp, "other"), (stamp, {}, "other"), ({}, stamp, "other"),
                                 ({"engine": "luajit y"}, stamp, "other")):
            with self.subTest(saved=saved, now=now), mock.patch("gamelab.luajit.stamp", return_value=now):
                doc = self.doc(1, self.TEAM, 3)
                doc["inputs"].update(saved)
                got = modes.floor_state({"doc": doc, "result": modes.floor_result(doc)}, (T0 * 1000, "now", "p"), 3)
                self.assertEqual(got, want)

    def test_an_unreadable_file_is_named_and_treated_as_absent(self):
        for text in ('{"inputs": {"seed', "[]", '{"stages": {}}', '{"stages": {"9101002": null}, "inputs": {}}'):
            with self.subTest(text=text):
                (self.folder / self.name(2)).write_text(text)
                code, out = self.play("--tower", "1", "--from-floor", "2", "--carry")
                self.assertEqual((code, self.calls), (0, []))
                self.assertIn(f"unreadable, treated as absent: {self.name(2)}", out)
                self.assertIn("floor 2 needs a search", out)
                self.assertIn("0 of 3", self.play("--tower", "1", "--from-floor", "2", "--report")[1])

    def test_searches_are_spent_and_the_third_failing_floor_stops_the_tower(self):
        self.wins = {(1, self.FULL): 3, (2, self.FULL): 3}   # searched teams win their floor and fail the next as a carry
        code, text = self.play("--tower", "1", "--carry", "--searches", "2")
        self.assertEqual(code, 0)
        self.assertEqual(self.played(), [self.FULL, "3,1,2,4,5", self.FULL, "3,1,2,4,5"])
        self.assertIn("\nfloor 3 needs a search\n", text)
        self.assertIn("2 of 4 floors have a team that wins every seed (0 saved before, 0 carried, 2 searched)", text)

    def test_a_search_without_a_winner_is_the_blocker(self):
        self.wins = {(1, self.FULL): 2}
        code, text = self.play("--tower", "1", "--carry", "--searches", "5")
        self.assertEqual((code, len(self.calls), self.saved()), (0, 1, [self.name(1)]))
        self.assertIn("\nblocker: floor 1, closest try 2 of 3\n", text)

    def test_a_floor_with_too_few_heroes_keeps_its_message(self):
        code, text = self.play("--tower", "3", "--carry", "--searches", "1")
        self.assertEqual((code, self.calls), (0, []))
        self.assertIn("  floor 1: not enough heroes of Orc: 3\n", text)
        self.assertIn("  floor 2: not enough heroes of Orc: 3\n", text)

    def test_rejected_options(self):
        for argv in (("--searches", "1"), ("--carry", "--searches", "-1"), ("--report", "--carry"),
                     ("--report", "--", "--top", "3"), ("--carry", "--", "--pool", "1,2,3,4,5"), ("--carry", "--", "--pool=1"),
                     ("--carry", "--", "--poo", "1,2,3,4,5")):
            with self.subTest(argv=argv):
                self.assertEqual(self.play(*argv)[0], "bad")
                self.assertEqual(self.calls, [])

    def test_plan_prints_one_search_and_plays_nothing(self):
        self.save(1, self.TEAM, date=self.DATE)   # saved today: the plan is of the first floor left
        self.save(2, self.TEAM)
        code, text = self.play("--tower", "1", "--carry", "--searches", "2", "--", "--plan")
        self.assertEqual((code, len(self.calls)), (0, 1))
        self.assertIn("--plan", self.calls[0])
        self.assertEqual(self.calls[0][self.calls[0].index("--battle") + 1], "9101002:0")
        self.assertEqual(self.played(), [self.FULL])
        self.assertIn("at most 2 teams a floor, 6 battles a floor, 24 for 4 floors; full searches left: 2", text)
        self.assertEqual(self.saved(), [self.name(1)])

    def test_an_exit_code_of_lineup_ends_the_run_and_leaves_no_carry_file(self):
        self.save(1, self.TEAM)
        with mock.patch.object(self, "lineup_main", side_effect=lambda a: Path(a[a.index("--json") + 1]).write_text("{") and 3):
            self.assertEqual(self.play("--tower", "1", "--carry")[0], 3)

    def no_fit(self, *pools):
        """`lineup_main` for which no team of `pools` fits the field (the run ends before it writes a file)."""
        real = self.lineup_main

        def main(argv):
            if argv[argv.index("--pool") + 1] in pools:
                self.calls.append(argv)
                raise lineup.NoTeamFits("stage 9: none of the 1 teams fits the field; why")
            return real(argv)
        return mock.patch.object(self, "lineup_main", side_effect=main)

    def test_a_carried_team_that_does_not_fit_goes_on_to_the_next_step(self):   # OPT-70
        go = ("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")
        self.save(1, self.LOW)
        self.save(2, self.TEAM)
        self.wins = {(2, self.team(self.LOW)): 3, (2, self.FULL): 3}
        with self.no_fit(self.team(self.TEAM)):          # the next carried team
            code, text = self.play(*go)
        self.assertEqual((code, self.played()), (0, [self.team(self.TEAM), self.team(self.LOW)]))
        self.assertIn("floor 2: the carried team is not played, stage 9: none of the 1 teams fits the field; why", text)
        self.assertIn("1 of 1 floors have a team that wins every seed (0 saved before, 1 carried, 0 searched)", text)
        (self.folder / self.name(2)).unlink()
        with self.no_fit(self.team(self.TEAM), self.team(self.LOW)):   # no carried team is left: the search
            code, text = self.play(*go, "--searches", "1")
        self.assertEqual((code, self.played()), (0, [self.team(self.TEAM), self.team(self.LOW), self.FULL]))
        self.assertIn("(0 saved before, 0 carried, 1 searched)", text)

    def test_a_carried_team_on_the_crystals_square_is_a_loss_and_the_run_goes_on(self):   # OPT-76
        self.save(1, self.LOW)
        self.save(2, self.TEAM)
        self.wins = {(2, self.team(self.LOW)): 3}
        real = self.lineup_main

        def main(argv):
            if argv[argv.index("--pool") + 1] == self.team(self.TEAM):
                raise lineup.CrystalSquare("square 5 of the crystal is also a square of the team")
            return real(argv)
        with mock.patch.object(self, "lineup_main", side_effect=main):
            code, text = self.play("--tower", "1", "--from-floor", "2", "--to-floor", "2", "--carry")
        self.assertEqual((code, self.played()), (0, [self.team(self.LOW)]))
        self.assertIn("floor 2: the carried team counts as lost, square 5 of the crystal", text)
        self.assertIn("(0 saved before, 1 carried, 0 searched)", text)

    def test_a_search_in_which_no_team_fits_is_the_towers_blocker(self):
        with self.no_fit(self.FULL):
            code, text = self.play("--tower", "1", "--carry", "--searches", "1")
        self.assertEqual((code, self.played(), self.saved()), (0, [self.FULL], []))
        self.assertIn("blocker: floor 1, stage 9: none of the 1 teams fits the field; why", text)
        self.assertIn("stopped at floor: 1", text)

    def test_without_carry_a_floor_no_team_fits_is_passed_over(self):
        with mock.patch.object(self, "lineup_main", side_effect=self.first_floor_does_not_fit(self.lineup_main)):
            code, text = self.play("--tower", "1", "--from-floor", "1", "--to-floor", "2")
        self.assertEqual((code, len(self.calls), self.saved()), (0, 2, [self.name(2)]))
        self.assertIn("  floor 1: not played, stage 9: none", text)
        self.assertIn("0 of 1 floors have a team that wins every seed; first floor without one: 2; "
                      "not played, no team fits: 1 (floor 1)\n", text)

    def first_floor_does_not_fit(self, real):
        def main(argv):
            if not self.calls:
                self.calls.append(argv)
                raise lineup.NoTeamFits("stage 9: none of the 1 teams fits the field; why")
            return real(argv)
        return main

    def test_report_counts_floors_of_every_tower_and_plays_nothing(self):
        self.progress = [(1, 1, True), (3, 2, False)]
        self.save(1, self.TEAM)                                  # finished: not an open floor
        self.save(2, self.TEAM, login=1)                         # an older login
        self.save(2, self.TEAM, wins=1, date="2026-12-02")       # a later loss does not take the winner away
        self.save(3, self.TEAM, wins=1)
        self.save(3, self.TEAM, wins=2, date="2026-12-02")
        self.save(4, self.TEAM)
        code, text = self.play("--report")
        self.assertEqual((code, self.calls), (0, []))
        self.assertEqual(text.splitlines()[-3:], [
            "  tower 1 (Human): floors 2-4: 2 of 3 with a saved team that wins every seed, 1 of them of the newest login; first "
            "without one: floor 3, closest try 2 of 3 (legend-trial-2026-12-02-t1-f3.json)",
            "  tower 3 (Orc): 0 floors open",
            "open floors with a saved team that wins every seed: 2 of 3 (3 seeds or more)"])

    def test_report_without_a_file(self):
        code, text = self.play("--report")
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines()[-1], "open floors with a saved team that wins every seed: 0 of 6 (3 seeds or more)")
        self.assertIn("first without one: floor 1, no saved try", text)

    def test_report_leaves_out_another_season_account_and_what_if(self):
        self.save(1, self.TEAM, what_if=[{"spec": "x"}])
        (self.folder / self.name(2)).write_text(json.dumps(self.doc(9109999, self.TEAM, 3)))   # another battle group
        other = self.doc(9101003, self.TEAM, 3)
        other["inputs"]["account"]["uid"] = 6
        (self.folder / self.name(3)).write_text(json.dumps(other))
        self.assertIn("seed: 0 of 4", self.play("--tower", "1", "--report")[1])


class LegendConfigTypes(unittest.TestCase):
    def test_only_limit_hero_races_is_read(self):
        from gamelab.sim import host
        from tools import modes
        try:
            if not host.available():
                self.skipTest("no decoded pack")
            lua = host.new_runtime()
            host.load(lua)
        except Exception as e:
            self.skipTest(f"no pack: {e}")
        modes.read_legend_config(lua)     # the real config: every limit of the season's floors is LimitHeroRaces
        lua.execute("""
          local real = ed.lookupBattleConfig
          ed.lookupBattleConfig = function(t, c, id)
            if t == 'BattlePrLimit' and c == 'FormationType' then return enum.FormationPrLimit.LimitHeroJobs end
            return real(t, c, id)
          end""")
        with self.assertRaises(ValueError) as cm:
            modes.read_legend_config(lua)
        self.assertIn("LimitHeroJobs", str(cm.exception))


class TeamLimits(unittest.TestCase):
    """OPT-47 step 4: `team_limits`, `allowed`, `size_ok` over a hand-written config (made-up ids, no game data)."""
    ENUM = {"LimitHeroRaces": 2, "LimitHeroJobs": 3, "AllowHeroIDs": 11, "HeroCnt": 12, "NotHeroJobs": 6}
    # group -> field ids; field -> PrLimitArray; limit row -> (FormationType, RaceParam, JobParam, UnitParam, Compare)
    GROUPS = {1: [10, 11], 2: [20], 3: [30], 4: [40], 5: [50], 6: [60], 7: [70], 8: [80]}
    FIELDS = {10: [], 11: [100], 20: [101], 30: [101, 102], 40: [103], 50: [104, 105], 60: [106], 70: [107], 80: [108]}
    ROWS = {100: ("LimitHeroJobs", [], [3], [], ""), 101: ("LimitHeroJobs", [], [3], [], ""),
            102: ("AllowHeroIDs", [], [], [91], ""), 103: ("LimitHeroRaces", [4], [], [], ""),
            104: ("LimitHeroRaces", [1], [], [], ""), 105: ("LimitHeroRaces", [2], [], [], ""),
            106: ("NotHeroJobs", [], [3], [], ""), 107: ("HeroCnt", [], [], [4], "less_equal"),
            108: ("AllowHeroIDs", [], [], [91], "")}
    UNITS = {90: (1, 3), 91: (2, 5), 92: (1, 4), 93: (4, 3)}  # hero -> (race, job)

    def lua(self, groups=None, fields=None, rows=None):
        from lupa import lua54
        lua = lua54.LuaRuntime(unpack_returned_tuples=True)
        lua.execute("enum = {FormationPrLimit = {}}")
        for k, v in self.ENUM.items():
            lua.eval("function(k, v) enum.FormationPrLimit[k] = v; enum.FormationPrLimit['FormationPrLimit_' .. k] = v end")(k, v)
        tbl = lambda xs: lua.table_from(list(xs))  # noqa: E731
        groups, fields, rows = groups or self.GROUPS, fields or self.FIELDS, rows or self.ROWS
        lua.execute("T = {}")
        setup = lua.eval("function(name, key, val) T[name] = T[name] or {}; T[name][key] = val end")
        for g, fs in groups.items():
            setup("FieldIDs", g, tbl(fs))
        for f, ps in fields.items():
            setup("PrLimitArray", f, tbl(ps))
        for pid, (ft, race, job, unit, cmp) in rows.items():
            setup("FormationType", pid, self.ENUM[ft])
            setup("RaceParam", pid, tbl(race))
            setup("JobParam", pid, tbl(job))
            setup("UnitParam", pid, tbl(unit))
            setup("Compare", pid, cmp)
        lua.execute("""ed = {lookupBattleConfig = function(t, c, id) return (T[c] or {})[id] end}""")
        return lua

    def limits(self, group, field=1):
        from tools import modes
        return modes.team_limits(self.lua(), group, field)

    def test_no_limit(self):
        lim = self.limits(1, 1)
        self.assertEqual((lim["races"], lim["jobs"], lim["allow"], lim["count"], lim["types"]),
                         (frozenset(), frozenset(), frozenset(), None, ()))
        from tools import modes
        self.assertTrue(all(modes.allowed(h, lim, self.UNITS) for h in self.UNITS))

    def test_job_only(self):
        from tools import modes
        lim = self.limits(2)
        self.assertEqual((lim["jobs"], lim["races"]), (frozenset({3}), frozenset()))
        self.assertEqual([modes.allowed(h, lim, self.UNITS) for h in (90, 91, 92, 93)], [True, False, False, True])

    def test_job_plus_allowed_ids_lets_a_hero_of_another_job_in(self):
        from tools import modes
        lim = self.limits(3, 1)
        self.assertEqual((lim["jobs"], lim["allow"]), (frozenset({3}), frozenset({91})))
        self.assertTrue(modes.allowed(91, lim, self.UNITS))   # job 5, on the list
        self.assertFalse(modes.allowed(92, lim, self.UNITS))  # job 4, not on it
        self.assertTrue(modes.allowed(90, lim, self.UNITS))   # job 3

    def test_allow_list_alone_limits_the_team_to_the_list(self):
        from tools import modes
        lim = modes.team_limits(self.lua(), 8, 1)
        self.assertEqual([modes.allowed(h, lim, self.UNITS) for h in (91, 90)], [True, False])

    def test_race_only(self):
        from tools import modes
        lim = self.limits(4)
        self.assertEqual(lim["races"], frozenset({4}))
        self.assertEqual([modes.allowed(h, lim, self.UNITS) for h in (90, 93)], [False, True])

    def test_two_rows_of_one_type_are_a_union(self):
        from tools import modes
        lim = self.limits(5)
        self.assertEqual(lim["races"], frozenset({1, 2}))
        self.assertTrue(all(modes.allowed(h, lim, self.UNITS) for h in (90, 91, 92)))
        self.assertFalse(modes.allowed(93, lim, self.UNITS))

    def test_count_is_a_maximum_with_its_compare(self):
        from tools import modes
        lim = self.limits(7)
        self.assertEqual(lim["count"], (4, "less_equal"))
        self.assertEqual([modes.size_ok(n, lim) for n in (3, 4, 5)], [True, True, False])
        self.assertTrue(modes.size_ok(9, self.limits(1, 1)))

    def test_every_compare_reads_as_the_clients_compare(self):
        from tools import modes
        rows = {**self.ROWS, 107: ("HeroCnt", [], [], [4], "")}
        cases = {"": (3, 4, 5), "less_equal": (3, 4, 5), "less": (3, 4, 5), "equal": (3, 4, 5),
                 "greater": (3, 4, 5), "greater_equal": (3, 4, 5)}
        want = {"": [True, True, False], "less_equal": [True, True, False], "less": [True, False, False],
                "equal": [False, True, False], "greater": [False, False, True],
                "greater_equal": [False, True, True]}
        for cmp, ns in cases.items():
            lim = modes.team_limits(self.lua(rows={**rows, 107: ("HeroCnt", [], [], [4], cmp)}), 7)
            self.assertEqual(lim["count"], (4, cmp or "less_equal"), cmp)
            self.assertEqual([modes.size_ok(n, lim) for n in ns], want[cmp], cmp)
        zero = modes.team_limits(self.lua(rows={**rows, 107: ("HeroCnt", [], [], [0], "less")}), 7)
        self.assertTrue(modes.size_ok(9, zero))   # a limit of 0 never refuses (CheckFormationSpecialHeroCount)

    def test_an_unknown_compare_names_the_value_and_the_group(self):
        from tools import modes
        with self.assertRaises(ValueError) as cm:
            modes.team_limits(self.lua(rows={**self.ROWS, 107: ("HeroCnt", [], [], [4], "approx")}), 7)
        self.assertIn("'approx'", str(cm.exception))
        self.assertIn("BattleGroup 7", str(cm.exception))

    def test_an_unknown_type_is_named(self):
        with self.assertRaises(ValueError) as cm:
            self.limits(6)
        self.assertIn("NotHeroJobs", str(cm.exception))

    def test_a_group_not_in_the_config_and_a_field_beyond_it(self):
        with self.assertRaises(ValueError) as cm:
            self.limits(99)
        self.assertIn("not in the config", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            self.limits(2, 2)
        self.assertIn("no field 2", str(cm.exception))

    def test_limits_command_counts_teams_inside_and_outside(self):
        from types import SimpleNamespace as NS
        from gamelab.sim import host
        from tools import modes

        def battle(group, mode, heroes):
            units = [NS(unitKey=NS(WhichOneof=lambda _: "player", player=NS(hid=h))) for h in heroes]
            out = NS(rounds=[NS(Input=NS(self=NS(slotUnits=units)))])
            return ("d", "s", 1, "p", NS(mode=mode, groupID=group), out)

        lua = self.lua()
        found = [battle(2, 20, [90, 93]), battle(2, 20, [90, 92]), battle(7, 14, [90] * 5), battle(7, 14, [90] * 3),
                 battle(99, 73, [90])]
        buf = io.StringIO()
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool"), \
                mock.patch.object(host, "new_runtime", return_value=lua), mock.patch.object(host, "load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b"k"), \
                mock.patch.object(modes, "read_units", return_value=self.UNITS), \
                mock.patch.object(modes, "limit_battles", return_value=found), contextlib.redirect_stdout(buf):
            rows = modes.limits_check(["x"])
        self.assertEqual(rows, {(20, 2): [1, 2], (14, 7): [1, 2], (73, 99): [0, 1]})
        text = buf.getvalue()
        self.assertIn("recorded teams inside the group's limits: 2 of 5", text)
        self.assertIn("not inside: 1 x BattleGroup 99 is not in the config", text)
        self.assertIn("not inside: 2 x a team outside the limits", text)

    def test_the_real_config_reads_every_group_of_the_wanted_modes(self):
        from gamelab.sim import host
        from tools import modes
        try:
            if not host.available():
                self.skipTest("no decoded pack")
            lua = host.new_runtime()
            host.load(lua)
        except Exception as e:
            self.skipTest(f"no pack: {e}")
        units = modes.read_units(lua)
        self.assertGreater(len(units), 100)
        # groups of modes 73 and 75 (IdolTowerFloor), 20 (TowerFloor, newest season) and 14 (DreamBoss BossIDs)
        _, floors, _ = modes.read_idol_config(lua)
        groups = {v[0] for rows in floors.values() for v in rows.values()}
        groups |= {v[0] for rows in modes.read_legend_config(lua)[1].values() for v in rows.values()}
        groups |= {int(x) for x in lua.eval("""function()
          pcall(function() ed.ConfigMgr:LoadConfigFile('DreamBoss') end)
          local ids = {}
          for g, rows in pairs(ed.getDataTable('DreamBoss')) do for lv, r in pairs(rows) do ids[#ids + 1] = r.BossID end end
          return ids
        end""")().values()}
        self.assertGreater(len(groups), 300)
        seen = set()
        for g in sorted(groups):
            lim = modes.team_limits(lua, g)   # raises ValueError on an unknown type or Compare value
            seen.update(lim["types"])
        self.assertTrue(seen <= set(modes.LIMIT_TYPES), seen)
        self.assertIn("LimitHeroJobs", seen)


class AdapterLimits(unittest.TestCase):
    """OPT-47 step 5: the adapters cut and check their pools with the formation limits (made-up ids)."""
    UNITS = {1: (1, 3), 2: (1, 3), 3: (1, 3), 4: (1, 3), 5: (1, 3), 6: (1, 3), 7: (2, 4)}  # hero -> (race, job)
    JOB3 = {"races": frozenset(), "jobs": frozenset({3}), "allow": frozenset(), "count": None, "types": ("LimitHeroJobs",)}

    def test_the_pool_is_exactly_the_size(self):
        from tools import modes
        heroes, why = modes.floor_team(self.JOB3, self.UNITS, [1, 2, 3, 4, 5], 5)
        self.assertEqual((heroes, why), ([1, 2, 3, 4, 5], None))

    def test_the_pool_is_one_short(self):
        from tools import modes
        heroes, why = modes.floor_team(self.JOB3, self.UNITS, [1, 2, 3, 4], 5)
        self.assertEqual((heroes, why), (None, "not enough allowed heroes: 4 of 5"))

    def test_an_allowed_hero_that_is_not_owned_is_not_in_the_pool(self):
        from types import SimpleNamespace as NS
        from tools import modes
        acc = {"user": NS(heroes=[NS(tid=h, gs=100 - h) for h in (1, 2, 3, 4, 7)]), "deployed": {}, "uid": 1}
        with mock.patch.object(modes, "own_battles", return_value=[]), \
                mock.patch.object(modes.lineup, "hero_pool", side_effect=lambda dep, roster, extra: list(roster)):
            pool = modes.own_pool([], acc, None, None, 0, (73,), keep=lambda h: modes.allowed(h, self.JOB3, self.UNITS))
        self.assertEqual(sorted(pool), [1, 2, 3, 4])   # hero 5 is allowed but not owned; hero 7 is owned, job 4
        self.assertEqual(modes.floor_team(self.JOB3, self.UNITS, pool, 5)[1], "not enough allowed heroes: 4 of 5")

    def test_a_user_pool_outside_the_limit_is_refused_naming_the_hero(self):
        from tools import modes
        with self.assertRaises(ValueError) as cm:
            modes.floor_team(self.JOB3, self.UNITS, [1, 2, 3, 4, 5], 5, user=[1, 2, 3, 4, 7], where="floor 2")
        self.assertIn("hero 7", str(cm.exception))
        self.assertIn("floor 2", str(cm.exception))
        self.assertEqual(modes.floor_team(self.JOB3, self.UNITS, [], 5, user=[1, 2, 3, 4, 5])[0], [1, 2, 3, 4, 5])

    def test_the_count_limit_refuses_a_larger_team(self):
        from tools import modes
        lim = {**self.JOB3, "count": (4, "less_equal")}
        heroes, why = modes.floor_team(lim, self.UNITS, [1, 2, 3, 4, 5], 5)
        self.assertIsNone(heroes)
        self.assertIn("count limit", why)
        self.assertEqual(modes.floor_team(lim, self.UNITS, [1, 2, 3, 4, 5], 4)[0], [1, 2, 3, 4, 5])

    def test_user_pool_is_read_from_the_lineup_options(self):
        from tools import modes
        self.assertEqual(modes.user_pool(["--pool", "1,2"]), [1, 2])
        self.assertEqual(modes.user_pool(["--pool=3"]), [3])
        self.assertIsNone(modes.user_pool(["--plan"]))

    def run_dura(self, *extra, mode=75, lim=None, units=None, pool=(1, 2, 3, 4, 5, 6)):
        from types import SimpleNamespace as N
        from tools import modes
        user = N(schedules=[N(id=900, openTs=OPEN, closeTs=0)], idolTower=N(baseInfos=[N(id=3, maxFinishedFloor=1)]))
        acc = {"user": user, "user_dir": "x/cap", "user_ms": T0 * 1000}
        out, calls = io.StringIO(), []
        self.own_pool = mock.Mock(return_value=list(pool))
        with mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch.object(modes, "newest_reply", return_value=None), \
                mock.patch.object(modes, "default_state", return_value=[]), \
                mock.patch.object(modes, "read_idol_config", return_value=(PERIOD, FLOORS, [900])), \
                mock.patch.object(modes, "read_units", return_value=units or self.UNITS), \
                mock.patch.object(modes, "team_limits", return_value=lim or self.JOB3), \
                mock.patch.object(modes, "group_mode", return_value=mode), \
                mock.patch.object(modes, "own_pool", self.own_pool), \
                mock.patch.object(modes, "base_of", return_value=None), \
                mock.patch.object(modes, "work_dir", return_value=Path("/nonexistent")), \
                mock.patch.object(modes.lineup, "main", side_effect=lambda argv: calls.append(argv) or 0), \
                mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.object(modes.accounts, "read_account",
                                  return_value={**acc, "name": None, "uid": 5, "note": "n"}):
            code = parse("dura", "cap", "--date", "2026-12-06", *extra, out=out)
        return code, out.getvalue(), calls

    def test_dura_show_lists_only_the_allowed_heroes(self):
        _, text, calls = self.run_dura("--show", pool=(1, 2, 3))
        self.assertIn("jobs [3]; 3 allowed owned heroes: [1, 2, 3]", text)
        self.assertEqual(calls, [])

    def test_dura_skips_a_floor_with_too_few_heroes_and_marks_mode_75(self):
        code, text, calls = self.run_dura("--", "--plan", pool=(1, 2, 3, 4))
        self.assertEqual(code, 0)
        self.assertEqual(text.count("UNVERIFIED: mode 75 has no reference battle"), 3)  # floors 2-4, each once
        self.assertIn("floor 2: not enough allowed heroes: 4 of 5 (jobs [3])", text)
        self.assertEqual(calls, [])

    def test_dura_plays_the_floors_it_can_and_prints_nothing_unverified_for_mode_73(self):
        code, text, calls = self.run_dura("--", "--plan", mode=73, pool=(1, 2, 3, 4, 5))
        self.assertEqual((code, len(calls)), (0, 3))
        self.assertNotIn("UNVERIFIED", text)
        self.assertEqual(calls[0][calls[0].index("--pool") + 1], "1,2,3,4,5")

    def test_dura_extra_default_is_20_and_an_explicit_value_is_used_as_given(self):
        from tools import modes
        self.assertEqual(modes.DURA_EXTRA, 20)
        for extra, want in ((None, 20), ("0", 0), ("7", 7)):
            self.run_dura("--show", *(("--extra", extra) if extra else ()))
            self.assertEqual(self.own_pool.call_args[0][4], want, extra)
        self.assertEqual(parse("dura", "cap", "--extra", "-1"), "bad")

    def test_a_malformed_pool_is_a_clear_exit_not_a_traceback(self):
        from tools import modes
        with self.assertRaises(ValueError) as cm:
            modes.user_pool(["--pool", "1,12x,3"])
        self.assertIn("'12x'", str(cm.exception))
        code, text, calls = self.run_dura("--", "--pool", "1,12x", mode=73)
        self.assertIn("'12x' is not a hero id", str(code))
        self.assertEqual(calls, [])

    def test_show_prints_unverified_for_mode_75_and_checks_a_user_pool(self):
        _, text, calls = self.run_dura("--show", mode=75)
        self.assertEqual(text.count("UNVERIFIED: mode 75 has no reference battle"), 1)
        _, text, _ = self.run_dura("--show", mode=73)
        self.assertNotIn("UNVERIFIED", text)
        code, text, _ = self.run_dura("--show", "--", "--pool", "1,2,3,4,7", mode=73)
        self.assertIn("hero 7", str(code))

    def test_limits_that_alternate_over_a_range_are_labelled_and_checked_on_every_floor(self):
        from tools import modes
        other = {**self.JOB3, "jobs": frozenset({4})}
        by_group = {302: self.JOB3, 303: other, 304: self.JOB3}   # floors 2, 3, 4: A, B, A
        units = {**self.UNITS, 8: (1, 4)}

        def run(*extra):
            from types import SimpleNamespace as N
            user = N(schedules=[N(id=900, openTs=OPEN, closeTs=0)],
                     idolTower=N(baseInfos=[N(id=3, maxFinishedFloor=1)]))
            acc = {"user": user, "user_dir": "x/cap", "user_ms": T0 * 1000}
            out, calls = io.StringIO(), []
            self.own_pool = mock.Mock(return_value=[1, 2, 3, 4, 5])
            with mock.patch("gamelab.sim.host.available", return_value=True), \
                    mock.patch("gamelab.sim.host.pool", return_value=None), \
                    mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                    mock.patch.object(modes.codec, "request_key", return_value=b""), \
                    mock.patch.object(modes, "newest_reply", return_value=None), \
                    mock.patch.object(modes, "default_state", return_value=[]), \
                    mock.patch.object(modes, "read_idol_config", return_value=(PERIOD, FLOORS, [900])), \
                    mock.patch.object(modes, "read_units", return_value=units), \
                    mock.patch.object(modes, "team_limits", side_effect=lambda lua, g: by_group[g]), \
                    mock.patch.object(modes, "group_mode", return_value=73), \
                    mock.patch.object(modes, "own_pool", self.own_pool), \
                    mock.patch.object(modes, "base_of", return_value=None), \
                    mock.patch.object(modes, "work_dir", return_value=Path("/nonexistent")), \
                    mock.patch.object(modes.lineup, "main", side_effect=lambda argv: calls.append(argv) or 0), \
                    mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.object(modes.accounts, "read_account",
                                  return_value={**acc, "name": None, "uid": 5, "note": "n"}):
                code = parse("dura", "cap", "--date", "2026-12-06", *extra, out=out)
            return code, out.getvalue(), calls

        _, text, _ = run("--show")
        self.assertIn("floors 2, 4 (2): jobs [3]", text)
        self.assertIn("floors 3 (1): jobs [4]", text)
        # hero 8 has job 4: fine on floor 3, refused on floors 2 and 4; refused before any search
        code, _, calls = run("--", "--plan", "--pool", "1,2,3,4,8")
        self.assertIn("hero 8", str(code))
        self.assertIn("floor 2", str(code))
        self.assertEqual(calls, [])

    def test_floor_ranges(self):
        from tools import modes
        self.assertEqual(modes.floor_ranges([1, 3]), "1, 3")
        self.assertEqual(modes.floor_ranges([7, 2, 3, 4, 1]), "1-4, 7")

    def test_dura_refuses_a_user_pool_outside_the_floors_limit(self):
        code, text, calls = self.run_dura("--", "--plan", "--pool", "1,2,3,4,7", mode=73)
        self.assertIn("hero 7", str(code))
        self.assertEqual(calls, [])


def parse_sp(*argv):
    from tools import stage_pngs
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        try:
            return stage_pngs.main(["1", *argv])
        except SystemExit as e:
            return "bad" if e.code == 2 else e.code


class UnionTower:
    """A Dn_User stand-in: `HasField("magicTalentTower")` is true when a progress is given."""

    def __init__(self, progress=None):
        self.magicTalentTower = SimpleNamespace(stageID=(progress or (0, 0))[0], waveID=(progress or (0, 0))[1])
        self._has = progress is not None

    def HasField(self, name):
        return name == "magicTalentTower" and self._has


class UnionCampaign(unittest.TestCase):
    """OPT-47 step 6: `pick_stage` is the client's `_resolveProgress`; the command plays the stage it picks."""
    LAST, WAVES = 5, 3
    GROUPS = [2100, 2200, 2300, 2400, 2500]  # made up

    def pick(self, stage, wave):
        from tools import modes
        return modes.pick_stage(stage, wave, self.WAVES, self.LAST)

    def test_no_progress_is_stage_1_with_nothing_finished(self):
        self.assertEqual(self.pick(0, 0), (1, 0, False))
        self.assertEqual(self.pick(0, 2), (1, 0, False))   # waves of stage 0 mean nothing

    def test_a_stage_with_one_or_two_waves_passed_is_played_again(self):
        self.assertEqual(self.pick(3, 1), (3, 1, False))
        self.assertEqual(self.pick(3, 2), (3, 2, False))

    def test_all_waves_passed_opens_the_next_stage(self):
        self.assertEqual(self.pick(3, 3), (4, 0, False))
        self.assertEqual(self.pick(1, 0), (1, 0, False))   # stage 1 with wave 0: stage 0 passed, so stage 1
        self.assertEqual(self.pick(3, 0), (3, 0, False))   # stage 3 with wave 0: stage 2 passed, so stage 3

    def test_out_of_range_input_is_clamped_as_the_client_does(self):
        self.assertEqual(self.pick(-4, 9), (1, 0, False))
        self.assertEqual(self.pick(2, 9), (3, 0, False))   # a wave past the count is every wave
        self.assertEqual(self.pick(99, 0), (5, 3, True))   # a stage past the last is the last, cleared
        self.assertEqual(self.pick(5, 2), (5, 2, False))

    def test_the_last_stage_finished_is_all_cleared(self):
        self.assertEqual(self.pick(5, 3), (5, 3, True))

    def test_no_stage_count_gives_nothing(self):
        from tools import modes
        self.assertEqual(modes.pick_stage(2, 1, 3, 0), (0, 0, False))

    def test_the_newest_of_login_and_panel_wins(self):
        from tools import modes
        login, panel = (100, 1, (3, 3), "login"), (200, 2, (4, 1), "openPanel reply")
        self.assertEqual(modes.union_progress([login, panel]), ((4, 1), "openPanel reply"))
        self.assertEqual(modes.union_progress([(300, 3, (5, 1), "login"), panel]), ((5, 1), "login"))
        self.assertEqual(modes.union_progress([login, panel], before=(150, 0))[0], (3, 3))   # only what came before
        self.assertEqual(modes.union_progress([login, panel], before=(100, 1))[1], "no login or panel")

    def test_equal_server_time_goes_to_the_reply_handled_later(self):
        from tools import modes
        login, panel = (100, 1, (3, 3), "login"), (100, 2, (4, 1), "openPanel reply")
        self.assertEqual(modes.union_progress([panel, login])[0], (4, 1))     # the panel after the login wins
        self.assertEqual(modes.union_progress([login, (100, 3, (5, 2), "openPanel reply"), panel])[0], (5, 2))
        # a panel read before a login of the same time loses to it
        self.assertEqual(modes.union_progress([(100, 1, (4, 1), "openPanel reply"), (100, 2, (3, 3), "login")])[0], (3, 3))

    def test_an_auto_battle_reply_moves_the_progress(self):
        """openPanel 13/2, then an autoBattle win replying 13/3 and no later panel: stage 14 (the client's
        `ApplyBattleResult` takes the reply's stage and wave through the same normalise and resolve)."""
        from tools import modes
        events = [(100, 1, (13, 2), "openPanel reply"), (200, 2, (13, 3), "autoBattle reply")]
        (sid, wid), src = modes.union_progress(events)
        self.assertEqual((src, modes.pick_stage(sid, wid, 3, 50)), ("autoBattle reply", (14, 0, False)))
        self.assertEqual(modes.pick_stage(*modes.union_progress(events[:1])[0], 3, 50), (13, 2, False))

    def test_a_login_without_the_field_is_the_start(self):
        from tools import modes
        self.assertEqual(modes.union_progress([(100, 1, None, "login")]),
                         ((0, 0), "login with no magicTalentTower field"))
        self.assertEqual(modes.union_progress([])[0], (0, 0))

    def run_cmd(self, *extra, login=None, panel=None, login_ms=T0 * 1000, panel_ms=T0 * 1000 + 5):
        from tools import modes
        acc = {"user": UnionTower(login), "user_dir": "x/cap", "user_ms": login_ms, "name": None, "uid": 5,
               "note": "n"}
        events = [] if panel is None else [(panel_ms, 1, panel, "openPanel reply")]
        out, calls = io.StringIO(), []
        with mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch.object(modes, "union_events", return_value=(events, [])), \
                mock.patch.object(modes, "default_state", return_value=[]), \
                mock.patch.object(modes, "read_union_config", return_value=(self.LAST, 777, self.GROUPS)), \
                mock.patch.object(modes, "default_rule", return_value=19), \
                mock.patch.object(modes, "base_of", return_value=None), \
                mock.patch.object(modes, "work_dir", return_value=Path("/nonexistent")), \
                mock.patch.object(modes.lineup, "main", side_effect=lambda argv: calls.append(argv) or 0), \
                mock.patch.object(modes.accounts.registry, "load", return_value={}), \
                mock.patch.object(modes.accounts, "read_account", return_value=acc):
            code = parse("union-campaign", "cap", *extra, out=out)
        return code, out.getvalue(), calls

    def test_show_prints_the_choice_and_plays_nothing(self):
        code, text, calls = self.run_cmd("--show", login=(2, 3))
        self.assertEqual((code, calls), (0, []))
        self.assertIn("stage 3 of 5, group 2300", text)
        self.assertIn("std level 777, attribute rule 19", text)

    def test_a_stage_with_waves_passed_is_played_from_its_start(self):
        for wave in (1, 2):
            _, text, _ = self.run_cmd("--show", login=(2, wave))
            self.assertIn(f"stage 2 of 5, group 2200 (progress 2/{wave} from the login; {wave} waves finished", text)

    def test_the_last_stage_finished_exits_0_with_all_cleared(self):
        code, text, calls = self.run_cmd(login=(5, 3))
        self.assertEqual((code, calls), (0, []))
        self.assertIn("all cleared", text)

    def test_no_login_field_and_no_panel_plays_stage_1(self):
        _, text, _ = self.run_cmd("--show")
        self.assertIn("stage 1 of 5, group 2100 (progress 0/0 from the login with no magicTalentTower field", text)

    def test_a_panel_newer_than_the_login_wins(self):
        _, text, _ = self.run_cmd("--show", login=(1, 3), panel=(3, 1))
        self.assertIn("stage 3 of 5, group 2300 (progress 3/1 from the openPanel reply", text)
        _, text, _ = self.run_cmd("--show", login=(1, 3), panel=(3, 1), panel_ms=T0 * 1000 - 1)  # an older panel
        self.assertIn("stage 2 of 5, group 2200 (progress 1/3 from the login", text)

    def test_plan_goes_through_lineup_with_the_default_rule_and_the_std_level(self):
        code, _, calls = self.run_cmd("--", "--plan", login=(1, 3))
        self.assertEqual((code, len(calls)), (0, 1))
        a = calls[0]
        self.assertEqual(a[a.index("--battle") + 1], "2200:19")   # the mode's default rule, never 0
        self.assertEqual(a[a.index("--battle-kind") + 1], "union-campaign")
        self.assertEqual((a[a.index("--score") + 1], a[a.index("--std-level") + 1], a[a.index("--uid") + 1]),
                         ("win", "777", "5"))
        self.assertIn("--plan", a)

    def test_stage_and_std_level_can_be_given(self):
        _, text, calls = self.run_cmd("--stage", "4", "--std-level", "9", "--show", login=(1, 3))
        self.assertIn("stage 4 of 5, group 2400", text)
        self.assertIn("std level 9", text)
        self.assertIn("stages 1..5", str(self.run_cmd("--stage", "6", login=(1, 3))[0]))
        self.assertEqual(parse("union-campaign", "cap", "--stage", "0"), "bad")

    def test_union_events_reads_the_streams_of_the_accounts_folders(self):
        """Folders a (U1), b (U2), u (U1 by the new evidence, two streams), w (none): the streams read are those of
        `account_dirs`, and the line for the folders left out counts w only."""
        from tools import modes
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            for d, n in (("a", 1), ("b", 1), ("u", 2), ("w", 1)):
                (root / d).mkdir()
                for i in range(n):
                    (root / d / f"{i}_dn.bin").write_bytes(b"")
            uids = {"a": [1], "b": [2], "u": [1], "w": []}
            dirs = {d: str(root / d) for d in uids}

            def run(names):
                read, out = [], io.StringIO()
                with mock.patch.object(modes.accounts, "folder_uids", side_effect=lambda d, p, k: uids[Path(d).name]), \
                        mock.patch.object(modes.lineup, "_messages",
                                          side_effect=lambda dn, p, k, t: read.append(dn) or []), \
                        contextlib.redirect_stdout(out):
                    modes.union_events([dirs[n] for n in names], None, b"", 1)
                return [f"{Path(x).parent.name}/{Path(x).name}" for x in read], out.getvalue()
            got, text = run("auw")
            self.assertEqual(got, ["a/0_dn.bin", "u/0_dn.bin", "u/1_dn.bin", "w/0_dn.bin"])
            got, text = run("abuw")
            self.assertEqual(got, ["a/0_dn.bin", "u/0_dn.bin", "u/1_dn.bin"])
            self.assertEqual(text.count("\n"), 1)
            self.assertTrue(text.startswith("1 folders with no account evidence left out"), text)
            self.assertEqual(run("ub")[0], ["u/0_dn.bin", "u/1_dn.bin"])

    def test_real_config_has_a_group_per_stage(self):
        from gamelab.sim import host
        from tools import modes
        try:
            if not host.available():
                self.skipTest("no decoded pack")
            lua = host.new_runtime()
            host.load(lua)
        except Exception as e:
            self.skipTest(f"no game config: {e}")
        last, std, groups = modes.read_union_config(lua)
        self.assertEqual(len(groups), last)
        self.assertTrue(last >= 1 and std >= 1 and len(set(groups)) == len(groups))
        rule = modes.default_rule(lua, groups[0], 96)
        self.assertGreater(rule, 0)


class Review(unittest.TestCase):
    def test_json_after_dashes_is_rejected(self):
        for cmd in ("dream-realm", "dura", "legend-trial"):
            for opt in (["--json", "x.json"], ["--json=x.json"]):
                self.assertEqual(parse(cmd, "cap", "--", *opt), "bad", (cmd, opt))

    def test_quiet_closes_its_descriptor(self):
        from tools import modes
        with modes.quiet():
            pass
        before = len(os.listdir("/dev/fd"))
        for _ in range(50):
            with modes.quiet():
                pass
        self.assertEqual(len(os.listdir("/dev/fd")), before)

    def test_stage_pngs_rejects_score_damage(self):
        self.assertEqual(parse_sp("--score", "damage"), "bad")

    def test_panel_replies_and_battles_of_one_account(self):
        from types import SimpleNamespace as N
        from tools import modes
        logins = {"a": [(0, 0, "a", N(uid=1))], "b": [(0, 0, "b", N(uid=2))], "c": [], "m": [(0, 0, "m", N(uid=1)),
                                                                                           (1, 1, "m", N(uid=2))]}
        evidence = lambda d, pool, key: [u.uid for *_, u in logins[d]]
        with mock.patch.object(modes.accounts, "folder_uids", side_effect=evidence):
            # two accounts among the folders: c (no evidence) is left out and counted; a mixed folder is not mine
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(modes.account_dirs(["a", "b", "c", "m"], None, b"", 1), ["a"])
            self.assertIn("1 folders with no account evidence left out", out.getvalue())
            self.assertEqual(modes.account_dirs(["a", "b", "c"], None, b"", 2), ["b"])
            # one account among the folders: the folder with no evidence is kept
            self.assertEqual(modes.account_dirs(["a", "c"], None, b"", 1), ["a", "c"])
            self.assertEqual(modes.account_dirs(["a", "b"], None, b"", None), ["a", "b"])
        mk = lambda uid: N(mode=14, self=N(players=[N(uid=uid)]))
        found = [(0, "p", mk(1), "o1"), (1, "p", mk(2), "o2")]
        with mock.patch.object(modes.replay_battles, "battles_in", return_value=found), \
                mock.patch.object(Path, "glob", return_value=[Path("x_dn.bin")]):
            self.assertEqual([b[-1] for b in modes.own_battles(["d"], None, b"", (14,), 1)], ["o1"])
            self.assertEqual([b[-1] for b in modes.own_battles(["d"], None, b"", (14,), 2)], ["o2"])
            self.assertEqual(len(list(modes.own_battles(["d"], None, b"", (14,)))), 2)


class AccountChoice(unittest.TestCase):
    """ENV-2 step 7: the play commands and `check` on hand-made accounts."""

    def test_two_accounts_and_no_choice_exit_2(self):
        from tools import modes
        err = modes.accounts.registry.AccountError("2 accounts found (acct1, acct2): choose one with --acct NAME")
        for cmd in ("dream-realm", "dura", "legend-trial"):
            with mock.patch("gamelab.sim.host.available", return_value=True), \
                    mock.patch("gamelab.sim.host.pool", return_value=None), \
                    mock.patch.object(modes.codec, "request_key", return_value=b""), \
                    mock.patch.object(modes, "default_state", return_value=[]), \
                    mock.patch.object(modes.accounts, "read_account", side_effect=err), \
                    mock.patch.object(modes.lineup, "main") as search:
                self.assertEqual(parse(cmd, "cap", "--date", "2026-12-08"), "bad", cmd)  # exit 2
                search.assert_not_called()

    def test_acct_and_uid_are_exclusive(self):
        self.assertEqual(parse("dura", "cap", "--acct", "acct1", "--uid", "5"), "bad")

    def test_a_flat_layout_with_a_registry_is_refused_naming_adopt(self):  # review fix 1
        import tempfile
        from tools import modes
        acc = {"name": "acct1", "uid": 11, "note": "account acct1"}
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "modes").mkdir()
            (Path(t) / "modes" / "dura-1.json").write_text("{}")
            args = SimpleNamespace(captures=[str(Path(t) / "captures" / "streams" / "x")])
            with mock.patch.object(modes.accounts.registry, "load", return_value={"acct1": 11}):
                with self.assertRaises(modes.accounts.registry.AccountError) as c:
                    modes.settle(args, acc)
            self.assertIn("tools.accounts adopt", str(c.exception))
            (Path(t) / "modes" / "dura-1.json").unlink()
            with mock.patch.object(modes.accounts.registry, "load", return_value={"acct1": 11}):
                modes.settle(args, acc)  # moved: goes on
            self.assertEqual(args.area, "acct1")

    def test_unregistered_account_is_refused_with_a_registry(self):
        from tools import modes
        acc = {"name": None, "uid": 99, "note": "an unregistered account"}
        with mock.patch.object(modes.accounts.registry, "load", return_value={"acct1": 5}):
            with self.assertRaises(modes.accounts.registry.AccountError) as cm:
                modes.settle(SimpleNamespace(), acc)
        self.assertNotIn("99", str(cm.exception))
        with mock.patch.object(modes.accounts.registry, "load", return_value={}):
            args = SimpleNamespace()
            self.assertIs(modes.settle(args, acc), acc)
            self.assertEqual((args.uid, args.area), (99, None))

    def test_results_folder_is_per_account_and_flat_without_one(self):
        from tools import modes
        a = SimpleNamespace(captures=["/w/captures/streams/x"], area="acct2")
        self.assertEqual(modes.results_folder(a), Path("/w/modes/acct2"))
        a.area = None
        self.assertEqual(modes.results_folder(a), Path("/w/modes"))

    def test_check_counts_a_mixed_folder_as_no_template(self):
        from tools import modes
        battle = (0, "s", 1, Path("p"), SimpleNamespace(mode=14, groupID=1), SimpleNamespace(result=1, damage=2))
        err = modes.accounts.registry.AccountError("2 accounts found")
        with mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=mock.MagicMock()), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch("google.protobuf.message_factory.GetMessageClass"), \
                mock.patch.object(modes, "own_battles", return_value=[battle]), \
                mock.patch.object(modes.accounts, "read_account", side_effect=err), \
                contextlib.redirect_stdout(io.StringIO()):
            total = modes.check(["mixed"])
        self.assertEqual(total[14]["no template"], 1)

    def test_legend_trial_passes_the_uid_and_writes_to_the_account_folder(self):
        t = LegendPool("test_a_race_with_too_few_heroes_is_reported_and_the_command_continues")
        t.setUp()
        code, _, calls = t.play()
        self.assertEqual(code, 0)
        self.assertTrue(calls and all("--uid" in c and c[c.index("--uid") + 1] == "5" for c in calls))


class Rounds(unittest.TestCase):
    """OPT-47 step 9b: `modes rounds` plays each recorded round of the own Dream Hunt battles alone and counts those equal
    to the recorded damage. Hand-made stand-ins for the engine and the capture readers."""

    def battle(self, uid, group=90001, n=2, frame=1, damage=100):
        from types import SimpleNamespace as NS
        d = NS(mode=94, groupID=group, attrRuleID=0, stdLvID=9001, seed=3, self=NS(players=[NS(uid=uid)]))
        out = NS(rounds=[NS(damage=damage) for _ in range(n)])
        return ("cap", Path("s_dn.bin"), frame, "p", d, out)

    def run_rounds(self, battles, read=None, played=None, dirs=("cap-a", "cap-b")):
        """(printed text, the result of modes.rounds, the read_account calls, the order of calls)"""
        from gamelab.sim import host
        from tools import modes
        reads, order = [], []
        acct = {"data": object()}

        def read_account(ds, pool, key, uid=None, account_from=None, **kw):
            reads.append((tuple(ds), uid, account_from))
            if read is not None:
                return read(uid)
            return acct

        def need(what, fail):
            order.append(("pack", what))

        def new_runtime():
            order.append("runtime")
            return mock.Mock()

        def play_rounds(state, cfg, out, d):
            return played(state, d, out) if played else ("ok", [], len(out.rounds))

        with mock.patch.object(host, "available", return_value=True), \
                mock.patch.object(host, "pool", return_value=object()), \
                mock.patch.object(host, "new_runtime", new_runtime), mock.patch.object(host, "load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b"k"), \
                mock.patch.object(lineup, "need_hotupdate_pack", need), \
                mock.patch.object(modes, "own_battles", lambda ds, *a: battles if ds == [dirs[0]] else []), \
                mock.patch.object(modes.accounts, "read_account", read_account), \
                mock.patch.object(modes, "round_state", lambda a: ("state", a)), \
                mock.patch.object(modes, "play_rounds", play_rounds), \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            res = modes.rounds(list(dirs))
        return buf.getvalue(), res, reads, order

    def test_the_hot_update_pack_is_checked_before_a_runtime_loads(self):
        _, _, _, order = self.run_rounds([])
        self.assertEqual(order, [("pack", "rounds"), "runtime"])

    def test_no_mode_94_battle(self):
        text, res, reads, _ = self.run_rounds([])
        self.assertEqual(text.strip(), "mode 94 (Dream Hunt): rounds equal to the recorded round's damage: 0 of 0, "
                                       "in 0 of 0 battles")
        self.assertEqual((res[:4], reads), ((0, 0, 0, 0), []))

    def test_counts_and_the_differing_rounds_are_listed(self):
        played = lambda st, d, out: ("ok", [2], 1) if d.groupID == 1 else ("ok", [], len(out.rounds))  # noqa: E731
        text, res, _, _ = self.run_rounds([self.battle(7, group=1, frame=4), self.battle(7, frame=9, n=3)], played=played)
        lines = text.splitlines()
        self.assertEqual(lines[0], "  cap #4 mode 94 group 1: rounds equal 1 of 2 (differ: 2)")
        self.assertEqual(lines[1], "  cap #9 mode 94 group 90001: rounds equal 3 of 3")
        self.assertEqual(lines[2], "mode 94 (Dream Hunt): rounds equal to the recorded round's damage: 4 of 5, "
                                   "in 2 of 2 battles")
        self.assertEqual(res, (4, 5, 2, 2, {}))

    def test_two_accounts_each_battle_reads_its_own_uid_from_all_folders_once(self):
        _, _, reads, _ = self.run_rounds([self.battle(7), self.battle(8), self.battle(7)])
        self.assertEqual(reads, [(("cap-a", "cap-b"), 7, "none"), (("cap-a", "cap-b"), 8, "none")])

    def test_no_login_and_no_template_are_verdicts_and_not_counted_in_n(self):
        from tools import modes

        def read(uid):
            if uid == 7:
                raise modes.accounts.registry.AccountError("no login for it")
            if uid == 8:
                return {"data": None}
            raise ValueError("no stage template")
        text, res, _, _ = self.run_rounds([self.battle(7), self.battle(8), self.battle(9), self.battle(7)], read=read)
        self.assertIn("group 90001: no login", text)
        self.assertEqual(text.count("group 90001: no template"), 2)
        self.assertEqual(res, (0, 0, 0, 4, {"no login": 2, "no template": 2}))
        self.assertTrue(text.splitlines()[-1].endswith(
            "0 of 0, in 0 of 4 battles; not rebuilt: {'no login': 2, 'no template': 2}"))

    def test_a_play_verdict_is_reported_and_leaves_the_counts(self):
        played = lambda st, d, out: ("no sub unit", [], 0)  # noqa: E731
        text, res, _, _ = self.run_rounds([self.battle(7)], played=played)
        self.assertIn("  cap #1 mode 94 group 90001: no sub unit", text)
        self.assertEqual(res, (0, 0, 0, 1, {"no sub unit": 1}))

    def test_a_folder_argument_is_required_and_the_help_names_the_day(self):
        from tools import modes
        self.assertEqual(parse("rounds"), "bad")
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                modes.main(["rounds", "-h"])
        self.assertIn("day the battles were played", " ".join(buf.getvalue().split()))

    def test_main_runs_rounds_with_ap_error_as_the_failure(self):
        from tools import modes
        with mock.patch.object(modes, "rounds") as r:
            self.assertEqual(modes.main(["rounds", "a", "b"]), 0)
        self.assertEqual(r.call_args[0][0], ["a", "b"])

    # -- play_rounds ---------------------------------------------------------------------------------------------

    def play(self, rounds, roster=None, owned=None, damages=(100, 100), subs=None, plays=None):
        """(verdict, differ, equal, seen) of `modes.play_rounds` with a hero 7 and `rounds`: a list of (artifact id,
        {sub key: square}) per round; `plays` lists what `_play` returns or raises per round."""
        from types import SimpleNamespace as NS
        from gamelab.sim import host
        from tools import modes
        seen = {"init": [], "task": [], "tmpl": []}
        out = NS(rounds=[NS(damage=x) for x in damages])
        d = NS(attrRuleID=2, groupID=5, mode=94, stdLvID=9001, seed=3)
        teams = iter(rounds)

        def recorded(o, k=0):
            seen.setdefault("k", []).append(k)
            art, sub_sq = rounds[k]
            return [7], {7: 3 + k}, sub_sq, [None, None], art

        def template(t, p):
            tm = {"pet_start": False}
            seen["tmpl"].append(tm)
            return tm

        def play(task):
            seen["task"].append(task)
            r = plays[len(seen["task"]) - 1]
            if isinstance(r, Exception):
                raise r
            return (None, None, 1, r)
        with mock.patch.object(modes, "recorded_team", recorded), \
                mock.patch.object(lineup, "use_camp_pet", return_value=False), \
                mock.patch.object(lineup, "template_team", template), \
                mock.patch.object(lineup, "add_config_subs"), \
                mock.patch.object(lineup, "sub_units", lambda t, h: subs or []), \
                mock.patch.object(lineup, "battle_profile", return_value=NS(SerializeToString=lambda: b"")), \
                mock.patch.object(lineup, "_init", lambda *a: seen["init"].append(a)), \
                mock.patch.object(lineup, "_play", play), \
                mock.patch.object(host, "default_ults", lambda c, g: ([], 0)):
            res = modes.play_rounds(("data0", {}, roster if roster is not None else {7: b"h"},
                                     owned if owned is not None else {9: 4}), mock.Mock(), out, d)
        return res + (seen,)

    def test_each_round_is_played_alone_with_its_own_field_squares_and_artifact(self):
        verdict, differ, equal, seen = self.play([(9, {}), (0, {})], plays=[100, 100])
        self.assertEqual((verdict, differ, equal, seen["k"]), ("ok", [], 2, [0, 1]))
        self.assertEqual([t[3:] for t in seen["task"]], [((7,), 3, (9, 4), (3,)), ((7,), 3, (0, 0), (4,))])
        self.assertEqual(["field" in t for t in seen["tmpl"]], [False, True])  # round 1 carries no field key
        self.assertEqual(seen["tmpl"][1]["field"], 2)

    def test_no_fairies_entry_keeps_the_templates_artifact_and_fairy_id_0_clears_it(self):
        _, _, _, seen = self.play([(None, {}), (0, {})], plays=[100, 100])
        self.assertEqual([t[5] for t in seen["task"]], [None, (0, 0)])

    def test_a_round_that_differs_or_fails_in_the_host_is_listed(self):
        verdict, differ, equal, _ = self.play([(0, {}), (0, {}), (0, {})], damages=(100, 100, 100),
                                              plays=[100, 99, RuntimeError("lua")])
        self.assertEqual((verdict, differ, equal), ("ok", [2, 3], 1))

    def test_no_roster_hero_and_no_artifact_level_and_no_sub_unit(self):
        self.assertEqual(self.play([(0, {})], roster={}, damages=(1,))[:3], ("no roster hero", [], 0))
        self.assertEqual(self.play([(9, {})], owned={}, damages=(1,))[:3], ("no artifact level", [], 0))
        sub = [(7, {"unitKey": {"subordinate": {"tid": 101}}})]
        self.assertEqual(self.play([(0, {})], subs=sub, damages=(1,))[:3], ("no sub unit", [], 0))
        self.assertEqual(self.play([(0, {(7, 101): 2})], subs=sub, damages=(1,), plays=[1])[:3], ("ok", [], 1))
        v = self.play([(0, {})], roster={}, damages=(1,))[3]
        self.assertEqual(v["task"], [])  # a battle that cannot be built plays nothing

    def test_recorded_team_reads_round_k(self):
        from types import SimpleNamespace as NS
        from tools import modes

        def team(hid, fairy):
            u = NS(slotID=2, unitKey=NS(WhichOneof=lambda _: "player", player=NS(hid=hid)))
            return NS(Input=NS(self=NS(slotUnits=[u], fairies=[NS(fairyID=fairy)] if fairy else [])))
        out = NS(rounds=[team(7, 0), team(8, 9)])
        self.assertEqual(modes.recorded_team(out)[0::4], ([7], None))
        self.assertEqual(modes.recorded_team(out, 1)[0::4], ([8], 9))


class DreamHunt(unittest.TestCase):
    """OPT-47 D step 12: the week rule, on made-up schedules and weeks (no game data)."""
    O = 1_000_000_000          # open time
    W = 7 * 86400
    ROWS = {50: (3, 5, 117), 51: (4, 0, 0)}     # id: (ParamID, ActiveDays, DebriefDays)
    WEEKS = {3: {w: (700 + w, 800 + w, 0) for w in range(1, 7)}, 4: {1: (710, 810, 0), 2: (711, 811, 9)}}

    def week(self, when, **kw):
        from tools import modes
        a = dict(open_ts=self.O, close_ts=self.O + 200 * 86400, mod_active=0, mod_debrief=0, active_days=5,
                 debrief_days=40, n_weeks=6)
        a.update(kw)
        return modes.hunt_week(a["open_ts"], a["close_ts"], a["mod_active"], a["mod_debrief"], a["active_days"],
                               a["debrief_days"], a["n_weeks"], when)

    def test_week_boundaries(self):
        start = self.O + 5 * 86400
        self.assertEqual(self.week(start), 1)                      # exactly at start
        self.assertEqual(self.week(start + self.W - 1), 1)         # one second before the boundary
        self.assertEqual(self.week(start + self.W), 2)             # on it
        self.assertEqual(self.week(start + 3 * self.W + 5), 4)

    def test_not_started_names_the_start(self):
        from tools import modes
        with self.assertRaises(ValueError) as c:
            self.week(self.O + 5 * 86400 - 1)
        self.assertIn("not started", str(c.exception))
        self.assertIn(modes.date_text(self.O + 5 * 86400), str(c.exception))

    def test_modified_active_replaces_open_plus_days(self):
        m = self.O + 20 * 86400
        self.assertEqual(self.week(m, mod_active=m), 1)
        with self.assertRaises(ValueError):
            self.week(m - 1, mod_active=m)

    def test_no_active_days_starts_at_open(self):
        self.assertEqual(self.week(self.O, active_days=0), 1)
        self.assertEqual(self.week(self.O + self.W, active_days=0), 2)

    def test_debrief_gives_the_last_week(self):
        deb = self.O + 40 * 86400
        self.assertEqual(self.week(deb - 1, n_weeks=9), 5)
        self.assertEqual(self.week(deb, n_weeks=9), 9)
        self.assertEqual(self.week(deb + 99 * 86400, n_weeks=9), 9)
        m = self.O + 12 * 86400                                    # modifiedDebriefTs replaces the days
        self.assertEqual(self.week(m, mod_debrief=m, n_weeks=9), 9)

    def test_no_debrief_with_days_zero_and_no_close(self):
        t = self.O + 5 * 86400 + 30 * self.W
        with self.assertRaises(ValueError):
            self.week(t, debrief_days=0, close_ts=0)               # no debrief: week 31 is beyond the rows
        self.assertEqual(self.week(t, debrief_days=0, close_ts=0, n_weeks=40), 31)

    def test_debrief_falls_back_to_the_close_time(self):
        self.assertEqual(self.week(self.O + 50 * 86400, debrief_days=0, close_ts=self.O + 50 * 86400, n_weeks=9), 9)

    def test_beyond_the_rows_names_span_and_week(self):
        from tools import modes
        with self.assertRaises(ValueError) as c:
            modes.hunt_week(self.O, 0, 0, 0, 0, 0, 2, self.O + 2 * self.W, span=4)
        self.assertIn("span 4", str(c.exception))
        self.assertIn("week 3", str(c.exception))

    def entry(self, i, o=None, c=0, ma=0, md=0, span=0):
        return {i: ((self.O if o is None else o), c, ma, md, span)}

    def battle(self, entries, when):
        from tools import modes
        return modes.hunt_battle(self.ROWS, self.WEEKS, entries, when)

    def test_battle_resolves_group_and_std(self):
        when = self.O + 5 * 86400 + 2 * self.W
        self.assertEqual(self.battle(self.entry(50), when), (50, 3, 3, 703, 803))

    def test_login_without_an_entry(self):
        with self.assertRaises(ValueError) as c:
            self.battle({999: (self.O, 0, 0, 0, 0)}, self.O + 9 * 86400)
        self.assertIn("login", str(c.exception))

    def test_entry_without_a_config_row_is_ignored(self):
        e = {**self.entry(50), 999: (self.O, 0, 0, 0, 0)}
        self.assertEqual(self.battle(e, self.O + 5 * 86400)[0], 50)

    def test_none_open(self):
        with self.assertRaises(ValueError) as c:
            self.battle(self.entry(50, c=self.O + 100), self.O + 1000)
        self.assertIn("open", str(c.exception))
        with self.assertRaises(ValueError):
            self.battle(self.entry(50), self.O - 1)                # before the open time

    def test_close_time_zero_is_no_end(self):
        self.assertEqual(self.battle(self.entry(50, c=0), self.O + 5 * 86400)[0], 50)

    def test_two_open_are_listed_not_picked(self):
        e = {**self.entry(50), **self.entry(51)}
        with self.assertRaises(ValueError) as c:
            self.battle(e, self.O + 5 * 86400)
        self.assertIn("[50, 51]", str(c.exception))

    def test_span_id_that_differs_from_the_row(self):
        self.assertEqual(self.battle(self.entry(50, span=3), self.O + 5 * 86400)[1], 3)
        with self.assertRaises(ValueError) as c:
            self.battle(self.entry(50, span=9), self.O + 5 * 86400)
        self.assertIn("spanID 9", str(c.exception))

    def test_system_buff_is_refused_by_name(self):
        with self.assertRaises(ValueError) as c:
            self.battle(self.entry(51), self.O + self.W)           # span 4 week 2
        self.assertIn("SystemBuffID 9", str(c.exception))
        self.assertEqual(self.battle(self.entry(51), self.O)[3], 710)

    def test_week_with_no_row_in_the_span(self):
        rows = {50: (3, 0, 0)}
        weeks = {3: {1: (1, 2, 0), 3: (3, 4, 0)}}                  # week 2 missing, last week 3
        from tools import modes
        with self.assertRaises(ValueError) as c:
            modes.hunt_battle(rows, weeks, self.entry(50), self.O + self.W)
        self.assertIn("span 3 has no week 2", str(c.exception))

    # --- the command ---

    def run_cmd(self, *extra, entries=None, date="2026-12-18"):
        return run_hunt(["--date", date, *extra], entries=entries)

    def test_show_prints_week_group_std_and_rule(self):
        code, text, _ = self.run_cmd("--show")
        self.assertEqual(code, 0)
        weeks_in = (T0 + 11 * D - (T0 - 100 * D)) // self.W + 1
        self.assertIn(f"span 3, week {weeks_in}", text)
        self.assertIn(f"group {700 + weeks_in}, std level {800 + weeks_in}, attribute rule 19", text)

    def test_resolution_error_exits_with_its_message(self):
        code, _, err = self.run_cmd("--show", entries={51: (0, 0, 0, 0, 0)})
        self.assertNotEqual(code, 0)

    def test_arguments_refused(self):
        self.assertEqual(parse("dream-hunt", "cap", "--acct", "a", "--uid", "5"), "bad")
        self.assertEqual(parse("dream-hunt", "cap", "--show", "--", "--extra", "3"), "bad")
        self.assertEqual(parse("dream-hunt", "cap", "--date", "2026-13-40"), "bad")
        self.assertEqual(parse("dream-hunt", "cap", "--date", "tomorrow"), "bad")
        self.assertEqual(parse("dream-hunt", "cap", "--show", "--back-test"), "bad")


class FakeHuntHost:
    """Stands in for the host module: `run` returns a hand-written `ext`, one entry per call from `plan`."""

    def __init__(self):
        self.plan, self.runs = [], []

    def run(self, lua, msg, ults=None):
        self.runs.append(msg)
        r = self.plan.pop(0) if self.plan else {"point": 100, "isKilled": False, "costMs": 90000}
        if r is None:
            raise RuntimeError("host failure")
        return {"result": 1, "damage": 7, "ext": {"bossRace": {"entries": [r]}} if r != "none" else {}}

    def new_runtime(self):
        return object()

    def load(self, lua):
        pass


class HuntScorerTests(unittest.TestCase):
    """OPT-47 D step 13a: the scorer, on a fake `lineup._init` / `_play` and a fake host (made-up ids)."""
    TPL = {"self": {}, "pet_start": None, "hero_slots": [], "subs": {}}

    def setUp(self):
        from tools import modes
        self.modes, self.host, self.played, self.inits = modes, FakeHuntHost(), [], []
        W = lineup._W
        keep = dict(W)
        self.addCleanup(lambda: (W.clear(), W.update(keep)))

        def fake_init(work, data, team, roster, ults="backstage", log=None, score="win"):
            self.inits.append(team)
            W.update(host=self.host, lua=object(), team=team, roster=roster)

        def fake_play(task):
            self.played.append((W["team"], task))
            out = W["host"].run(W["lua"], {})  # a host error raises as in the real `_play`, which catches it
            return task[0], task[3], task[4], out["result"], out["damage"]

        def safe_play(task):
            try:
                return fake_fn(task)
            except RuntimeError:
                return task[0], task[3], task[4], None, 0
        fake_fn = fake_play
        for target, new in (("_init", fake_init), ("_play", safe_play)):
            p = mock.patch.object(lineup, target, new)
            p.start()
            self.addCleanup(p.stop)
        for target, new in (("use_camp_pet", lambda c, r: r == 99), ("battle_profile", lambda d, m, s: SimpleNamespace(
                SerializeToString=lambda: b"")), ("add_config_subs", lambda t, c, h: []),
                ("clear_npc_squares", lambda t, q: [])):
            p = mock.patch.object(lineup, target, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("gamelab.sim.host.default_ults", return_value=("auto", 94))
        p.start()
        self.addCleanup(p.stop)
        self.fields = {1: {"free": (1, 2, 3), "npc": (), "npc_squares": (), "limits": None},
                       2: {"free": (1, 2, 3), "npc": (7,), "npc_squares": (13,), "limits": None},
                       3: {"free": (1, 2, 3), "npc": (), "npc_squares": (), "limits": None}}
        p = mock.patch.object(modes, "hunt_fields", return_value=self.fields)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(lineup, "template_team", side_effect=lambda t, pets: dict(self.TPL, subs={}))
        p.start()
        self.addCleanup(p.stop)

    def scorer(self, rule=1, seeds=(11,)):
        state = (object(), {}, {1: b"a", 2: b"b", 3: b"c"}, {50: 3, 51: 4})
        return self.modes.HuntScorer(state, object(), 700, 800, rule, [1, 2, 3], seeds)

    def test_camp_pet_rule_stops_before_any_battle(self):
        with self.assertRaises(ValueError) as c:
            self.scorer(rule=99)
        self.assertIn("camp pet", str(c.exception))
        self.assertEqual((self.inits, self.played), ([], []))

    def test_one_init_template_per_field_and_artifact_tuples(self):
        sc = self.scorer()
        self.host.plan = [{"point": 10000, "isKilled": True, "costMs": 5}] * 4
        for field, art in ((3, 50), (1, 0), (2, 51), (3, 50)):  # out of order, field 3 twice
            self.assertEqual(sc.play(field, ((1, 2), (1, 2), art), 11), (10000, True, 5))
        self.assertEqual(len(self.inits), 1)
        self.assertEqual([t["field"] if "field" in t else 1 for t, _ in self.played], [3, 1, 2, 3])
        self.assertEqual([task[5] for _, task in self.played], [(50, 3), (0, 0), (51, 4), (50, 3)])
        self.assertEqual(self.played[0][1][:5], (800, 700, 1, (1, 2), 11))
        self.assertEqual((sc.battles, sc.failures), (4, 0))

    def test_same_team_and_seed_twice_gives_the_same_entry(self):
        sc = self.scorer()
        e = {"point": 4321, "isKilled": False, "costMs": 90000}
        self.host.plan = [e, dict(e)]
        t = ((1, 2), (1, 2), 0)
        self.assertEqual(sc.play(1, t, 5), sc.play(1, t, 5))

    def test_host_failure_gives_none_and_the_next_battle_plays(self):
        sc = self.scorer(seeds=(1, 2))
        self.host.plan = [{"point": 1, "isKilled": True, "costMs": 1}, None]
        self.assertIsNone(sc.score(1, ((1,), (1,), 0)))
        self.host.plan = [{"point": 10000, "isKilled": True, "costMs": 4}] * 2
        self.assertEqual(sc.score(1, ((1,), (1,), 0)), ((1, 4, 10000, 4),) * 2)
        self.assertEqual((sc.battles, sc.failures), (4, 1))

    def test_missing_boss_race_entry_gives_none(self):
        sc = self.scorer()
        self.host.plan = ["none"]
        self.assertIsNone(sc.play(1, ((1,), (1,), 0), 1))
        self.assertEqual(sc.failures, 1)

    def test_one_entry_per_seed_in_seed_order_and_both_reach_branches(self):
        sc = self.scorer(seeds=(1, 2))
        self.host.plan = [{"point": 10000, "isKilled": True, "costMs": 40000},
                          {"point": 6000, "isKilled": False, "costMs": 90000}]
        a, b = sc.score(1, ((1,), (1,), 0))
        self.assertEqual((a[:3], b[:3]), ((1, 40000, 10000), (0, 90000, 6000)))
        self.assertTrue(all(isinstance(x, int) for x in a[:3] + b[:3]))
        self.assertEqual(a[3], 40000)                               # killed: the time
        self.assertAlmostEqual(b[3], 90000 * 1.4)                   # else the time plus 0.4 of it

    def test_value_error_of_play_propagates(self):
        sc = self.scorer()
        with mock.patch.object(lineup, "_play", side_effect=ValueError("stacked squares")):
            with self.assertRaises(ValueError):
                sc.play(1, ((1,), (1,), 0), 1)

    def test_artifact_not_owned_is_refused_by_name(self):
        with self.assertRaises(ValueError) as c:
            self.scorer().play(1, ((1,), (1,), 77), 1)
        self.assertIn("77", str(c.exception))

    # --- hunt_start ---

    def out(self, rounds):
        return SimpleNamespace(rounds=[object()] * len(rounds)), rounds

    def start(self, rounds, subs=None, roster=(1, 2, 3), owned=(50, 51)):
        out, rs = self.out(rounds)
        tm = {f: {"subs": subs or {}} for f in (1, 2, 3)}
        with mock.patch.object(self.modes, "recorded_team", side_effect=lambda o, k: rs[k]):
            return self.modes.hunt_start(out, tm, self.fields, set(roster), set(owned))

    @staticmethod
    def sub(tid):
        return {"unitKey": {"subordinate": {"tid": tid}}}

    def test_start_orders_hero_then_subordinate_squares(self):
        rec = [([1, 2], {1: 4, 2: 5}, {(1, 5016): 9}, [None, None], 50),
               ([3], {3: 6}, {}, [None, None], None)]
        teams, notes = self.start(rec, subs={1: [self.sub(5016)]})
        self.assertEqual(teams, {1: ((1, 2), (4, 5, 9), 50), 2: ((3,), (6,), 0)})
        self.assertEqual(notes, [])

    def test_start_repairs_npc_square_and_missing_subordinate_square(self):
        rec = [([1], {1: 3}, {}, [None, None], 50), ([2], {2: 13}, {}, [None, None], 51)]
        teams, notes = self.start(rec, subs={1: [self.sub(5016)]})
        self.assertEqual(teams[1], ((1,), (3, 1), 50))
        self.assertEqual(teams[2], ((2,), (1,), 51))
        self.assertEqual([f for f, _ in notes], [1, 2])
        self.assertIn("no recorded square", notes[0][1])
        self.assertIn("NPC square", notes[1][1])

    def test_start_refusals_by_name(self):
        base = [([1], {1: 1}, {}, [None, None], 50)]
        with self.assertRaisesRegex(ValueError, "no roster hero: hero 1"):
            self.start(base, roster=(2,))
        with self.assertRaisesRegex(ValueError, "no artifact level: artifact 50"):
            self.start(base, owned=())
        with self.assertRaisesRegex(ValueError, "NPC hero: hero 7"):
            self.start([base[0], ([7], {7: 1}, {}, [None, None], 50)], roster=(1, 7))

    # --- fields and templates ---

    def test_fields_free_squares_and_npcs(self):
        from tools import modes
        cfg = SimpleNamespace(eval=lambda src: (lambda g: 2))
        real = HuntScorerTests._real_fields
        cells = {1: {1: (0, 0), 2: (0, 1), 3: (0, 2)}, 2: {1: (0, 0), 2: (0, 1), 3: (0, 2)}}
        npcs = {1: (), 2: ((9, 7, 2),)}
        with mock.patch.object(lineup, "group_cells", side_effect=lambda c, g, k: cells[k]), \
                mock.patch.object(lineup, "field_npcs", side_effect=lambda c, g, k: npcs[k]), \
                mock.patch.object(modes, "team_limits", side_effect=lambda c, g, k: ("lim", k)):
            got = real(cfg, 700)
        self.assertEqual(got[1], {"free": (1, 2, 3), "npc": (), "npc_squares": (), "limits": ("lim", 1)})
        self.assertEqual(got[2]["free"], (1, 3))
        self.assertEqual((got[2]["npc"], got[2]["npc_squares"]), ((7,), (2,)))

    def test_templates_set_field_above_one(self):
        got = HuntScorerTests._real_templates(object(), {}, 1, 700, [1, 2])
        self.assertEqual([("field" in t) and t["field"] for t in got.values()], [False, 2, 3])

    # --- the back-test's verdicts ---

    def test_back_test_counts_no_login_and_no_template(self):
        from tools import modes
        accts = {5: "ok", 6: "no template", 7: None}
        msg = SimpleNamespace(DESCRIPTOR=SimpleNamespace(full_name="cs.Dn"), svrMs=2_000_000)

        def battle(uid):
            return ("x", SimpleNamespace(mode=94, groupID=700, stdLvID=800, self=SimpleNamespace(
                players=[SimpleNamespace(uid=uid)])), object())

        def read(dirs, pool, key, uid, account_from):
            if accts[uid] is None:
                raise modes.accounts.registry.AccountError("none")
            return {"user": SimpleNamespace(schedules=[]), "data": None if accts[uid] == "no template" else 1}
        lines = []
        with tempfile.TemporaryDirectory() as td:
            Path(td, "a_dn.bin").write_bytes(b"")
            with mock.patch.object(lineup, "_messages", return_value=[msg]), \
                    mock.patch.object(modes.replay_battles, "find_battles",
                                      return_value=[battle(5), battle(6), battle(7)]), \
                    mock.patch.object(modes.accounts, "read_account", side_effect=read), \
                    mock.patch.object(modes, "read_hunt_config", return_value=({}, {})), \
                    mock.patch.object(modes, "hunt_entries", return_value={}), \
                    mock.patch.object(modes, "hunt_battle", return_value=(1, 1, 1, 700, 800)), \
                    mock.patch.object(modes, "round_state", return_value=("state",)), \
                    mock.patch.object(modes, "hunt_play_battle", return_value=(
                        "ok", [True] * 5, [], True)):
                modes.hunt_back_test([td], None, None, object(), out=lines.append)
        self.assertIn("scorer: fields equal to the recorded entry (point, kill, time): 5 of 5, in 1 of 3 battles; "
                      "not rebuilt: {'no template': 1, 'no login': 1}", lines)
        self.assertIn("record: battles whose totals equal the server's record (kills, time, points): 1 of 1", lines)


class FakeSearchScorer:
    """`HuntScorer` stand-in for the command's tests (made-up ids): a team's power is the sum of its hero ids (plus 10
    with an artifact); it kills at power 12 or more and takes 90000 minus 1000 a power. Class attributes steer it:
    `none_heroes` (a team holding one of them scores None), `interrupt_after` (KeyboardInterrupt on that battle)."""
    made, none_heroes, interrupt_after = [], (), None

    def __init__(self, state, cfg, group, std, rule, heroes, seeds):
        self.state, self.group, self.seeds, self.heroes = state, group, tuple(seeds), heroes
        self.roster, self.owned = state[2], state[3]
        self.std, self.rule, self.profile, self.ults = std, rule, b"", "backstage"
        self.templates = {f: {"subs": {}, "hero_slots": [1, 2, 3, 4, 5], "field": f} for f in (1, 2, 3)}
        self.battles = self.failures = 0
        FakeSearchScorer.made.append(self)

    def play(self, field, team, seed):
        if FakeSearchScorer.interrupt_after is not None and self.battles >= FakeSearchScorer.interrupt_after:
            raise KeyboardInterrupt
        self.battles += 1
        if any(h in FakeSearchScorer.none_heroes for h in team[0]):
            self.failures += 1
            return None
        power = sum(team[0]) + (10 if team[2] else 0)
        return min(10000, power * 800), power >= 12, 90000 - power * 1000 + seed % 7

    def score(self, field, team):
        out = []
        for seed in self.seeds:
            x = self.play(field, team, seed)
            if x is None:
                return None
            out.append((int(x[1]), x[2], x[0], x[2] * (1 if x[1] else 2)))
        return tuple(out)


HUNT_LIMITS = {"allow": frozenset(), "races": frozenset(), "jobs": frozenset(), "count": (5, "less_equal"), "types": []}
HUNT_ROUNDS = [([1, 2], {1: 1, 2: 2}, {}, [None, None], 50), ([3, 4], {3: 1, 4: 2}, {}, [None, None], 51),
               ([5, 6], {5: 1, 6: 2}, {}, [None, None], 0)]


def run_hunt(argv, entries=None, rounds=None, battle=True, registry=None, owned=None, limits=None,
             extra_patches=(), roster=None):
    """main(["dream-hunt", "cap", *argv]) with the game and the account made up: (exit code, stdout, stderr). Three
    fields (field 2 has an NPC, hero 7, on square 13), heroes 1-12 (power 100 times the id), artifacts 50-52."""
    from types import SimpleNamespace as N
    from tools import modes
    sch = [N(id=i, openTs=e[0], closeTs=e[1], modifiedActiveTs=e[2], modifiedDebriefTs=e[3], spanID=e[4])
           for i, e in (entries if entries is not None else {50: (T0 - 100 * D, 0, 0, 0, 0)}).items()]
    acc = {"user": N(schedules=sch, heroes=[N(tid=h, gs=100 * h) for h in range(1, 13)]), "user_dir": "x/cap",
           "user_ms": 0, "name": None, "uid": 5, "note": "n", "data": 1}
    fields = {f: {"free": tuple(range(1, 9)), "npc": (7,) if f == 2 else (), "npc_squares": (13,) if f == 2 else (),
                  "limits": limits or HUNT_LIMITS} for f in (1, 2, 3)}
    rs = rounds or HUNT_ROUNDS
    bt = (T0 * 1000, N(seed=123), N(rounds=list(range(len(rs)))), None) if battle else None
    FakeSearchScorer.made, FakeSearchScorer.none_heroes, FakeSearchScorer.interrupt_after = [], (), None
    out, err = io.StringIO(), io.StringIO()
    patches = [mock.patch("gamelab.sim.host.available", return_value=True),
               mock.patch("gamelab.sim.host.pool", return_value=None),
               mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"),
               mock.patch.object(modes.lineup, "need_hotupdate_pack"),
               mock.patch.object(modes.codec, "request_key", return_value=b""),
               mock.patch.object(modes, "read_hunt_config", return_value=(
                   {50: (3, 0, 0)}, {3: {w: (700 + w, 800 + w, 0) for w in range(1, 30)}})),
               mock.patch.object(modes, "default_rule", return_value=19),
               mock.patch.object(modes, "base_of", return_value=None),
               mock.patch.object(modes, "default_state", return_value=[]),
               mock.patch.object(modes.accounts.registry, "load", return_value=registry or {}),
               mock.patch.object(modes.accounts, "read_account", return_value=acc),
               mock.patch.object(modes, "round_state", return_value=(
                   _classes()(), {}, {h: (roster or {}).get(h, b"") for h in range(1, 13)}, owned or {50: 1, 51: 1, 52: 1})),
               mock.patch.object(modes, "hunt_fields", return_value=fields),
               mock.patch.object(modes, "read_units", return_value={}),
               mock.patch.object(modes, "briefed_heroes", return_value=set(range(1, 13))),
               mock.patch.object(modes, "HuntScorer", FakeSearchScorer),
               mock.patch.object(modes, "hunt_newest_battle", return_value=bt),
               mock.patch.object(modes, "recorded_team", side_effect=lambda o, k: rs[k]),
               contextlib.redirect_stderr(err), contextlib.redirect_stdout(out), *extra_patches]
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        try:
            code = modes.main(["dream-hunt", "cap", *argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class HuntCommand(unittest.TestCase):
    """OPT-47 D step 13c: the command, on the fake scorer and made-up ids (no game data, no battle)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.out = str(Path(self.td.name) / "r.json")
        from tools import modes
        self.real_briefed = modes.briefed_heroes

    def run_to(self, *argv, **kw):
        return run_hunt(["--date", "2026-12-18", "--seeds", "2", "--out", self.out, *argv], **kw)

    def result(self, path=None):
        import json
        return json.loads(Path(path or self.out).read_text(encoding="utf-8"))

    def battles(self):
        return sum(sc.battles for sc in FakeSearchScorer.made)

    def test_no_budget_plays_the_start_only(self):
        code, text, _ = self.run_to()
        self.assertEqual(code, 0)
        self.assertEqual(self.battles(), 3 * 2)                      # the start: 3 fields x 2 seeds
        doc = self.result()
        self.assertEqual((doc["stop"], doc["battles"], doc["budget"], len(doc["accepted"])), ("budget", 0, 0, 0))
        self.assertEqual(doc["teams"], doc["start"]["teams"])
        self.assertIn("dream-hunt: best of 10 = attempt 1 of 2 by rank: start (", text)
        self.assertIn("stopped: budget; accepted 0; host failures 0", text)
        self.assertIn("  attempts start: ", text)
        self.assertIn("  attempts best : ", text)
        self.assertEqual((doc["attempts"], doc["best_of_index"]), (10, 0))
        self.assertEqual(doc["start"]["best_of"], doc["best_of"])
        self.assertEqual(doc["spare"], [52])                          # the owned artifact no team holds
        self.assertEqual(doc["bench"][:3], [12, 11, 10])              # by gs descending
        for f in (1, 2, 3):
            self.assertIn(f"field {f} start: kills", text)
            self.assertIn(f"field {f} best : kills", text)

    def test_bench_is_cut_to_n(self):
        code, _, _ = self.run_to("--bench", "2")
        self.assertEqual(self.result()["bench"], [12, 11])

    def test_arguments_refused_with_exit_2(self):
        for bad in (["--budget", "-1"], ["--seeds", "0"], ["--seed", "5", "--seeds", "2"],
                    ["--seed", "5", "--seed", "5"], ["--attempts", "0"], ["--attempts", "-3"], ["--attempts", "x"],
                    ["--bench", "-1"], ["--moves", "swap,jump"], ["--moves", ""],
                    ["--moves", "swap,swap"], ["--climb", "x"], ["--validate", "-1"], ["--validate", "x"]):
            self.assertEqual(parse("dream-hunt", "cap", *bad), "bad", bad)

    def test_explicit_seeds_replace_seeds(self):
        run_hunt(["--date", "2026-12-18", "--seed", "11", "--seed", "22", "--out", self.out])
        self.assertEqual(self.result()["seeds"], [11, 22])

    def test_artifacts_not_owned_or_in_a_team(self):
        code, _, err = self.run_to("--artifacts", "52", "99")
        self.assertIn("99: not owned", str(code) + err)
        code, _, err = self.run_to("--artifacts", "50")
        self.assertIn("50: already in a team", str(code) + err)
        self.assertEqual(self.battles(), 0)
        self.run_to("--artifacts", "52")
        self.assertEqual(self.result()["spare"], [52])

    def teams_file(self, doc):
        import json
        self.n_files = getattr(self, "n_files", 0) + 1
        p = Path(self.td.name) / f"t{self.n_files}.json"
        p.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        return str(p)

    def test_teams_file_refusals_before_any_battle(self):
        good = [{"heroes": [1, 2], "artifact": 50}, {"heroes": [3, 4]}, {"heroes": [5, 6]}]
        cases = {"missing": (str(Path(self.td.name) / "nope.json"), "no such file"),
                 "not json": (self.teams_file("{oops"), "not JSON"),
                 "count": (self.teams_file({"teams": good[:2]}), "2 teams for 3 fields"),
                 "roster": (self.teams_file({"teams": good[:2] + [{"heroes": [5, 99]}]}), "hero 99"),
                 "artifact": (self.teams_file({"teams": good[:2] + [{"heroes": [5], "artifact": 77}]}), "artifact 77"),
                 "npc": (self.teams_file({"teams": [good[0], {"heroes": [7]}, good[2]]}), "NPC of field 2")}
        for name, (path, why) in cases.items():
            code, _, err = self.run_to("--teams", path)
            self.assertIn(why, str(code) + err, name)
            self.assertEqual(self.battles(), 0, name)

    def test_teams_file_start_with_default_squares(self):
        path = self.teams_file({"teams": [{"heroes": [1, 2]}, {"heroes": [3]}, {"heroes": [5, 6, 8], "artifact": 51}]})
        code, _, _ = self.run_to("--teams", path)
        self.assertEqual(code, 0)
        st = self.result()["start"]["teams"]
        self.assertEqual([t["squares"] for t in st], [[1, 2], [1], [1, 2, 3]])       # the template's hero slots
        self.assertEqual([t["artifact"] for t in st], [0, 0, 51])

    def test_no_battle_and_no_teams_says_give_teams(self):
        code, _, err = self.run_to(battle=False)
        self.assertIn("give --teams", str(code) + err)
        self.assertEqual(self.battles(), 0)

    def test_old_week_square_on_an_npc_is_repaired_and_printed(self):
        rounds = [HUNT_ROUNDS[0], ([3, 4], {3: 13, 4: 2}, {}, [None, None], 51), HUNT_ROUNDS[2]]
        code, text, _ = self.run_to(rounds=rounds)
        self.assertEqual(code, 0)
        self.assertIn("field 2: unit 0 on an NPC square: square 1 (repaired)", text)
        self.assertEqual(self.result()["start"]["teams"][1]["squares"], [1, 2])

    def test_start_hero_that_is_the_npc_stops_naming_the_field(self):
        rounds = [HUNT_ROUNDS[0], ([7, 4], {7: 1, 4: 2}, {}, [None, None], 51), HUNT_ROUNDS[2]]
        code, _, err = self.run_to(rounds=rounds)
        self.assertIn("NPC hero: hero 7 is the NPC of field 2", str(code) + err)
        self.assertEqual(self.battles(), 0)

    def test_start_that_scores_none_stops(self):
        FakeSearchScorer.none_heroes = ()
        orig = FakeSearchScorer.play

        def play(self_, field, team, seed):
            return None if 3 in team[0] else orig(self_, field, team, seed)
        with mock.patch.object(FakeSearchScorer, "play", play):
            code, _, err = self.run_to()
        self.assertIn("scores None on field 2", str(code) + err)

    def test_unregistered_account_with_a_registry_is_refused(self):
        code, _, err = self.run_to(registry={"acct1": 9})
        self.assertEqual(code, 2)
        self.assertIn("not registered", err)
        self.assertEqual(self.battles(), 0)

    def test_out_inside_the_repository_is_refused(self):
        from gamelab.paths import REPO_ROOT
        code, _, err = run_hunt(["--date", "2026-12-18", "--out", str(REPO_ROOT / "zz-hunt-out.json")])
        self.assertIn("refusing to write", str(code) + err)
        self.assertFalse((REPO_ROOT / "zz-hunt-out.json").exists())
        self.assertEqual(self.battles(), 0)

    def test_second_run_writes_equal_bytes_and_a_search_runs_inside_the_budget(self):
        second = str(Path(self.td.name) / "r2.json")
        for o in (self.out, second):
            code, text, _ = run_hunt(["--date", "2026-12-18", "--seeds", "2", "--budget", "400", "--out", o])
            self.assertEqual(code, 0)
        self.assertEqual(Path(self.out).read_bytes(), Path(second).read_bytes())
        doc = self.result()
        self.assertLessEqual(doc["battles"], 400)
        self.assertIn(doc["stop"], ("budget", "local optimum"))
        self.assertIn(f"battles {doc['battles']} of budget 400; stopped: {doc['stop']}", text)
        self.assertIn("  move 1: ", text)                       # the fake scorer rewards a move, so one was accepted
        self.assertGreater(len(doc["accepted"]), 0)
        self.assertNotIn("\r", Path(self.out).read_text(encoding="utf-8"))

    def test_output_fed_back_as_teams_reproduces_the_best_scores(self):
        run_hunt(["--date", "2026-12-18", "--seeds", "2", "--budget", "60", "--out", self.out])
        first = self.result()
        again = str(Path(self.td.name) / "again.json")
        code, _, _ = run_hunt(["--date", "2026-12-18", "--seeds", "2", "--teams", self.out, "--out", again])
        self.assertEqual(code, 0)
        self.assertEqual(self.result(again)["start"]["scores"], first["scores"])
        self.assertEqual(self.result(again)["start"]["teams"], first["teams"])

    def test_interrupt_writes_the_best_so_far_and_exits_130(self):
        FakeSearchScorer.interrupt_after = None
        orig = FakeSearchScorer.play

        def play(self_, field, team, seed):
            if self_.battles >= 14:
                raise KeyboardInterrupt
            return orig(self_, field, team, seed)
        with mock.patch.object(FakeSearchScorer, "play", play):
            code, text, _ = run_hunt(["--date", "2026-12-18", "--seeds", "2", "--budget", "500", "--out", self.out])
        self.assertEqual(code, 130)
        doc = self.result()
        self.assertEqual(doc["stop"], "interrupted")
        self.assertEqual(len(doc["teams"]), 3)
        self.assertIn("stopped: interrupted", text)
        # the file is a valid --teams input
        code, _, _ = run_hunt(["--date", "2026-12-18", "--seeds", "2", "--teams", self.out,
                               "--out", str(Path(self.td.name) / "x.json")])
        self.assertEqual(code, 0)

    def test_interrupt_counts_only_the_battles_really_scored(self):
        done = []
        orig = FakeSearchScorer.score

        def score(self_, field, team):
            if len(done) == 6:                          # the 7th call: the start took 3, then 3 moves' fields
                raise KeyboardInterrupt
            r = orig(self_, field, team)
            done.append(1)
            return r
        with mock.patch.object(FakeSearchScorer, "score", score):
            code, _, _ = run_hunt(["--date", "2026-12-18", "--seeds", "2", "--budget", "500", "--out", self.out])
        self.assertEqual(code, 130)
        doc = self.result()
        self.assertEqual((doc["stop"], doc["failed_moves"]), ("interrupted", 0))
        self.assertEqual(doc["battles"], (len(done) - 3) * 2)

    def test_interrupt_in_the_engine_start_writes_nothing(self):
        with mock.patch.object(FakeSearchScorer, "__init__", side_effect=KeyboardInterrupt):
            code, _, err = run_hunt(["--date", "2026-12-18", "--out", self.out])
        self.assertEqual(code, 130)
        self.assertIn("interrupted while the engine started", err)
        self.assertFalse(Path(self.out).exists())

    def test_six_heroes_on_a_field_without_a_count_limit_is_refused(self):
        nolimit = dict(HUNT_LIMITS, count=None)
        path = self.teams_file({"teams": [{"heroes": [1, 2, 3, 4, 5, 6]}, {"heroes": [8]}, {"heroes": [9]}]})
        code, _, err = run_hunt(["--date", "2026-12-18", "--seeds", "1", "--teams", path, "--out", self.out],
                                limits=nolimit)
        self.assertIn("6 heroes, at most 5", str(code) + err)
        self.assertEqual(self.battles(), 0)

    def test_equal_limit_is_a_minimum_too(self):
        eq = dict(HUNT_LIMITS, count=(2, "equal"))
        path = self.teams_file({"teams": [{"heroes": [1, 2]}, {"heroes": [8]}, {"heroes": [9, 10]}]})
        code, _, err = run_hunt(["--date", "2026-12-18", "--seeds", "1", "--teams", path, "--out", self.out],
                                limits=eq)
        self.assertIn("1 heroes, at least 2", str(code) + err)
        self.assertEqual(self.battles(), 0)

    def test_teams_file_seeds_are_used_unless_an_option_is_given(self):
        path = self.teams_file({"seeds": [7, 8, 9], "teams": [{"heroes": [1, 2]}, {"heroes": [3]}, {"heroes": [5, 6]}]})
        base = ["--date", "2026-12-18", "--teams", path, "--out", self.out]
        code, text, _ = run_hunt(base)
        self.assertEqual(code, 0)
        self.assertEqual(self.result()["seeds"], [7, 8, 9])
        self.assertIn("seeds: 3 from ", text)
        run_hunt(base + ["--seed", "1"])
        self.assertEqual(self.result()["seeds"], [1])
        code, text, _ = run_hunt(base + ["--seeds", "2"])
        self.assertEqual(len(self.result()["seeds"]), 2)
        self.assertNotIn("seeds: 3 from", text)

    def test_repeated_seed_is_refused_by_name(self):
        code, _, err = run_hunt(["--date", "2026-12-18", "--seed", "5", "--seed", "9", "--seed", "5", "--out", self.out])
        self.assertEqual(code, 2)
        self.assertIn("--seed given twice", err)
        self.assertIn("5", err.split("--seed given twice")[1])
        code, _, err = run_hunt(["--date", "2026-12-18", "--attempts", "0", "--out", self.out])
        self.assertEqual(code, 2)
        self.assertIn("--attempts must be 1 or more", err)
        self.assertEqual(self.battles(), 0)

    def test_result_shape_totals_and_best_of(self):
        run_hunt(["--date", "2026-12-18", "--seed", "3", "--seed", "4", "--seed", "5", "--attempts", "1",
                  "--out", self.out])
        doc = self.result()
        self.assertEqual((doc["attempts"], doc["best_of_index"]), (1, 1))          # the median of 3 attempts
        self.assertEqual([[len(f) for f in doc["scores"]], len(doc["totals"])], [[3, 3, 3], 3])
        self.assertEqual([t["seed"] for t in doc["totals"]], [3, 4, 5])
        self.assertEqual(sorted(doc["scores"][0][0]), ["cost_ms", "kills", "points", "reach_ms"])
        for key in ("kills", "cost_ms", "points"):
            self.assertEqual(doc["totals"][1][key], sum(f[1][key] for f in doc["scores"]))
        self.assertEqual(doc["best_of"], doc["totals"][1])
        self.assertEqual(sorted(doc["start"]), ["best_of", "scores", "teams", "totals"])
        self.assertEqual(sorted(doc["final"]), ["best_of", "scores", "teams", "totals"])

    def test_attempts_count_edge_cases(self):
        for argv, idx in ((["--seeds", "1", "--attempts", "1"], 0), (["--seeds", "3", "--attempts", "70"], 0),
                          (["--seeds", "3", "--attempts", "1"], 1)):
            code, _, _ = run_hunt(["--date", "2026-12-18", "--out", self.out, *argv])
            self.assertEqual(code, 0, argv)
            self.assertEqual(self.result()["best_of_index"], idx, argv)

    def test_show_prints_the_best_of_line(self):
        _, text, _ = run_hunt(["--date", "2026-12-18", "--show", "--seeds", "2"])
        self.assertIn("best of 10: attempt 1 of 2 seeds", text)

    def test_climb_rank_accepts_a_move_and_writes_the_file(self):
        code, text, _ = run_hunt(["--date", "2026-12-18", "--seeds", "2", "--budget", "400", "--climb", "rank",
                                  "--out", self.out])
        self.assertEqual(code, 0)
        self.assertIn("  move 1: ", text)
        self.assertRegex(text, r"\(key \(.*\) -> \(.*\)\)")
        self.assertGreater(len(self.result()["accepted"]), 0)

    def test_one_failing_seed_rejects_that_move_and_the_search_goes_on(self):
        orig = FakeSearchScorer.play

        def play(self_, field, team, seed):
            return None if 8 in team[0] and seed == 2 else orig(self_, field, team, seed)
        with mock.patch.object(FakeSearchScorer, "play", play):
            code, _, _ = run_hunt(["--date", "2026-12-18", "--seed", "1", "--seed", "2", "--budget", "400",
                                   "--out", self.out])
        doc = self.result()
        self.assertEqual(code, 0)
        self.assertGreater(doc["failed_moves"], 0)
        self.assertTrue(all(8 not in t["heroes"] for t in doc["teams"]))
        self.assertGreater(len(doc["accepted"]), 0)

    def test_result_fed_back_keeps_scores_and_seeds(self):
        run_hunt(["--date", "2026-12-18", "--seeds", "2", "--budget", "60", "--out", self.out])
        first = self.result()
        again = str(Path(self.td.name) / "again.json")
        run_hunt(["--date", "2026-12-18", "--teams", self.out, "--out", again])
        self.assertEqual(self.result(again)["seeds"], first["seeds"])
        self.assertEqual(self.result(again)["start"]["scores"], first["scores"])

    def test_old_shape_teams_file_is_still_read(self):
        path = self.teams_file({"seeds": [7, 8], "scores": [{"kills": 0.5, "cost_ms": 1.0, "points": 2.0, "reach_ms": 3.0}] * 3,
                                "teams": [{"heroes": [1, 2], "squares": [1, 2], "artifact": 50},
                                          {"heroes": [3, 4]}, {"heroes": [5, 6]}]})
        code, _, _ = run_hunt(["--date", "2026-12-18", "--teams", path, "--out", self.out])
        self.assertEqual(code, 0)
        self.assertEqual(self.result()["seeds"], [7, 8])

    def test_back_test_ignores_attempts(self):
        from tools import modes
        calls = []
        with mock.patch.object(modes, "hunt_back_test", side_effect=lambda *a, **k: calls.append(a)), \
                mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.lineup, "need_hotupdate_pack"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""):
            self.assertEqual(modes.main(["dream-hunt", "cap", "--back-test", "--attempts", "5"]), 0)
        self.assertEqual(len(calls), 1)

    def test_show_prints_the_pass_size_and_plays_nothing(self):
        code, text, _ = run_hunt(["--date", "2026-12-18", "--show", "--seeds", "2", "--moves", "swap"])
        self.assertEqual(code, 0)
        self.assertEqual(self.battles(), 0)
        self.assertIn("one pass: ", text)
        self.assertIn("evaluations", text)
        self.assertIn("at 0.55 s a battle", text)

    def test_moves_restrict_the_pass(self):
        from tools import modes
        sizes = {}
        for kinds in (("swap",), ("artifact",), ("swap", "bench", "artifact", "squares")):
            code, text, _ = run_hunt(["--date", "2026-12-18", "--show", "--seeds", "1", "--moves", ",".join(kinds)])
            sizes[kinds] = int(text.split("one pass: ")[1].split(" moves")[0])
        self.assertLess(sizes[("artifact",)], sizes[("swap", "bench", "artifact", "squares")])
        self.assertGreater(sizes[("swap",)], 0)

    # ---- OPT-64: --converge ----

    def start_file(self, name, *teams):
        path = Path(self.td.name) / name
        path.write_text(json.dumps({"teams": [{"heroes": list(h)} for h in teams]}), encoding="utf-8")
        return str(path)

    def test_converge_ends_converged_and_says_what_it_did(self):
        other = self.start_file("s.json", (8,), (9,), (10,))
        code, text, _ = self.run_to("--converge", "--starts", other, "--budget", "100000", "--patience", "2", "--validate", "3")
        doc = self.result()
        self.assertEqual((code, doc["stop"]), (0, "converged"))
        self.assertRegex(text, r"stopped: converged \(2 restarts without a better split; \d+ teams scored; bound \d+ ms\)")
        self.assertIn("freshened: 0 teams, 0 changed", text)
        self.assertEqual((doc["starts"], doc["patience"], doc["idle"]), (["s.json"], 2, 2))
        self.assertGreaterEqual(doc["restarts"], 2)
        self.assertEqual(len(doc["optima"]), 1 + sum(a["move"].startswith(("restart", "recombine")) for a in doc["accepted"][1:]))
        self.assertLessEqual(doc["bound"], sum(sum(e["reach_ms"] for e in f) / 2 for f in doc["scores"]))
        self.assertEqual(self.battles(), doc["start_battles"] + doc["battles"] + doc["validation"]["battles"])
        self.assertEqual(doc["library"]["lines"], doc["teams_scored"] + 1)

    def test_converge_without_a_budget_joins_the_starts(self):
        code, text, _ = self.run_to("--converge", "--starts", self.start_file("s.json", (8,), (9,), (10,)), "--validate", "2")
        doc = self.result()
        self.assertEqual((code, doc["stop"], doc["battles"], doc["start_battles"]), (0, "budget", 0, 2 * 3 * 2))
        self.assertIn("stopped: budget (not converged; 6 teams scored", text)
        self.assertEqual(doc["validation"]["start"]["totals"][0]["seed"], doc["validation"]["seeds"][0])

    def test_converge_counts_the_teams_file_among_the_starts_once(self):
        path = self.start_file("s.json", (8,), (9,), (10,))
        self.assertEqual(self.run_to("--converge", "--teams", path, "--starts", path)[0], 0)
        self.assertEqual(self.result()["start_battles"], 3 * 2)

    def test_converge_refuses_bad_use_before_any_battle(self):
        good = self.start_file("s.json", (8,), (9,), (10,))
        lib = Path(self.td.name) / "none.teams.jsonl"
        for word, *argv in (("hero 8 in field 1 and field 2", "--starts", self.start_file("a.json", (8,), (8,), (10,))),
                            ("hero 99", "--starts", good, self.start_file("b.json", (8,), (9,), (99,))),
                            ("takes files", "--starts", "share:1"),
                            ("no such file", "--starts", "nowhere.json"),
                            ("no such team library", "--library", str(lib)),
                            ("no such team library", "--library", good),
                            ("hero 77 is not in the account's roster", "--bench-heroes", "11,77"),
                            ("each once", "--bench-heroes", "11,11"), ("each once", "--bench-heroes", "x"),
                            ("0 or more", "--patience", "-1"), ("0 or more", "--field-budget", "-1")):
            code, _, err = self.run_to("--converge", *argv)
            self.assertEqual((code, self.battles()), (2, 0), argv)
            self.assertIn(word, err)
        for argv in (["--starts", good], ["--library", good], ["--patience", "2"], ["--field-budget", "5"]):
            self.assertIn("go with --converge", self.run_to(*argv)[2])

    def test_converge_refuses_an_expired_hire(self):
        path = self.start_file("s.json", (8,), (9,), (10,))
        from tools import modes
        gone = mock.patch.object(modes.accounts, "leave_out_expired_hires", return_value={9: 1})
        code, _, err = self.run_to("--converge", "--starts", path, extra_patches=[gone, mock.patch.object(modes, "report_hires")])
        self.assertEqual((code, self.battles()), (2, 0))
        self.assertIn("whose hire has expired", err)

    def test_bench_heroes_are_the_bench(self):
        self.assertEqual(self.run_to("--bench-heroes", "12,9,11,1")[0], 0)
        self.assertEqual(self.result()["bench"], [12, 9, 11])              # hero 1 is in the start
        self.run_to("--bench-heroes", "12,9,11", "--bench", "2")
        self.assertEqual(self.result()["bench"], [12, 9])

    def whole_library(self, *argv, **kw):
        """The side file of a search, under a name of its own."""
        self.assertEqual(self.run_to("--budget", "300", *argv, **kw)[0], 0)
        path = Path(self.td.name) / "old.teams.jsonl"
        os.replace(Path(self.td.name) / "r.teams.jsonl", path)
        return path

    @contextlib.contextmanager
    def briefs(self, *ids):
        """The real reading of a main work folder with briefs of `ids`, though the work folder in use is another one."""
        from tools import capture_coverage, modes
        folder = Path(self.td.name) / "main" / "learn" / "briefs"
        folder.mkdir(parents=True, exist_ok=True)
        for h in ids:
            (folder / f"{h}.md").write_text(f"briefed hero ids: {h}\ntext\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(Path(self.td.name) / "hot")}), \
                mock.patch.object(capture_coverage, "main_work", lambda: Path(self.td.name) / "main"), \
                mock.patch.object(modes, "briefed_heroes", self.real_briefed):
            yield

    def test_converge_fields_a_library_hero_only_with_a_brief(self):
        path = self.whole_library()
        heroes = {h for x in path.read_text(encoding="utf-8").splitlines()[1:] for h in json.loads(x)["heroes"]}
        self.assertLessEqual({8, 9}, heroes)
        code, text, _ = self.run_to("--converge", "--library", str(path), "--bench-heroes", "11", "--budget", "600",
                                    extra_patches=[self.briefs(8)])
        self.assertEqual(code, 0)
        self.assertIn(f"library heroes outside the starts: 2 joined the bench, {len(heroes - set(range(1, 7))) - 2} left out", text)
        (_, *lines), _ = self.library()
        doc = self.result()
        held = {h for x in lines + doc["teams"] for h in x["heroes"]} | set(doc["bench"])
        self.assertLessEqual(held, {1, 2, 3, 4, 5, 6, 8, 11})
        self.assertGreater(doc["unusable"], 0)

    def test_converge_default_bench_takes_no_library_hero_that_was_left_out(self):
        path = self.whole_library()
        heroes = {h for x in path.read_text(encoding="utf-8").splitlines()[1:] for h in json.loads(x)["heroes"]}
        code, text, _ = self.run_to("--converge", "--library", str(path), "--budget", "600", extra_patches=[self.briefs(8)])
        self.assertEqual(code, 0)
        self.assertIn("1 joined the bench", text)
        (_, *lines), _ = self.library()
        doc = self.result()
        held = {h for x in lines + doc["teams"] for h in x["heroes"]} | set(doc["bench"])
        self.assertEqual(held & heroes, heroes & {1, 2, 3, 4, 5, 6, 8})
        self.assertGreater(len(heroes - {1, 2, 3, 4, 5, 6, 8}), 0)

    def test_converge_default_bench_has_briefs_and_names_who_has_none(self):
        code, text, _ = self.run_to("--converge", "--bench", "2", extra_patches=[self.briefs(1, 8, 9, 10)])
        self.assertEqual((code, self.result()["bench"]), (0, [10, 9]))
        self.assertIn("left out, without a hero brief, strongest first: 12,11\n", text)
        code, text, _ = self.run_to("--bench", "2", extra_patches=[self.briefs(8)])   # the plain search is as it was
        self.assertEqual((code, self.result()["bench"]), (0, [12, 11]))
        self.assertNotIn("brief", text)
        none = Path(self.td.name) / "none"
        from tools import capture_coverage, modes
        gone = [mock.patch.object(capture_coverage, "main_work", lambda: none),
                mock.patch.object(modes, "briefed_heroes", self.real_briefed)]
        self.assertEqual(self.run_to("--converge", extra_patches=gone)[0], 2)
        self.assertEqual(self.run_to("--converge", "--bench", "0", extra_patches=gone)[0], 0)

    def test_converge_names_every_hero_passed_over_for_the_default_bench(self):
        code, text, _ = self.run_to("--converge", "--bench", "2", extra_patches=[self.briefs(7, 9)])
        self.assertEqual((code, self.result()["bench"]), (0, [9, 7]))
        self.assertIn("left out, without a hero brief, strongest first: 12,11,10,8\n", text)

    def test_converge_does_not_name_a_bench_hero_as_left_out(self):
        path = self.whole_library()
        heroes = {h for x in path.read_text(encoding="utf-8").splitlines()[1:] for h in json.loads(x)["heroes"]}
        self.assertIn(12, heroes)
        left = sorted(heroes - {1, 2, 3, 4, 5, 6, 8, 12}, reverse=True)
        self.assertTrue(left)
        code, text, _ = self.run_to("--converge", "--library", str(path), "--bench-heroes", "12", "--budget", "600",
                                    extra_patches=[self.briefs(8)])
        doc = self.result()
        self.assertEqual(code, 0)
        self.assertEqual({h for t in doc["teams"] for h in t["heroes"]} | set(doc["bench"]), {1, 2, 3, 4, 5, 6, 8, 12})
        self.assertIn(f"library heroes outside the starts: 2 joined the bench, {len(left)} left out", text)
        self.assertIn(f"left out, without a hero brief, strongest first: {','.join(map(str, left))}\n", text)

    def test_converge_without_any_brief_refuses_a_library(self):
        path = self.whole_library()
        code, _, err = self.run_to("--converge", "--library", str(path), "--bench-heroes", "11", extra_patches=[self.briefs()])
        self.assertEqual((code, self.battles()), (2, 0))
        self.assertIn("the hero briefs: none in", err)

    def test_converge_takes_a_fresh_library_without_a_battle(self):
        path = self.whole_library()
        n = len(path.read_text(encoding="utf-8").splitlines()) - 1
        code, text, _ = self.run_to("--converge", "--library", str(path))
        self.assertEqual((code, self.battles()), (0, 0))
        self.assertIn(f"library old.teams.jsonl: {n} teams of this account state, 0 of an older one", text)
        self.assertEqual(self.result()["loaded"], [{"name": "old.teams.jsonl", "fresh": n, "older": 0}])

    def test_converge_plays_an_older_library_again_before_it_counts(self):
        path = self.whole_library()
        lines = path.read_text(encoding="utf-8").splitlines()
        cheap = [json.dumps({**json.loads(x), "entries": [[1, 1, 1, 1]] * 2}) for x in lines[1:]]
        path.write_text("\n".join([lines[0], *cheap]) + "\n", encoding="utf-8")
        code, text, _ = self.run_to("--converge", "--library", str(path), "--budget", "3000",
                                    roster={h: b"up" for h in range(1, 13)})
        doc = self.result()
        self.assertEqual(code, 0)
        self.assertGreater(doc["freshened"], 0)
        self.assertEqual(doc["freshened"], doc["freshened_changed"])
        self.assertIn(f"freshened: {doc['freshened']} teams", text)
        for tag in (doc, doc["start"], doc["final"]):
            self.assertNotIn(1, [e["reach_ms"] for f in tag["scores"] for e in f])

    def test_converge_library_of_another_week_or_seed_list_loads_nothing(self):
        path = self.whole_library()
        lines = path.read_text(encoding="utf-8").splitlines()
        for change, word in (({"group": 1}, "week"), ({"seeds": [1, 2]}, "seed list")):
            path.write_text("\n".join([json.dumps({**json.loads(lines[0]), **change}), *lines[1:]]) + "\n", encoding="utf-8")
            code, text, _ = self.run_to("--converge", "--library", str(path))
            self.assertEqual((code, self.battles()), (0, 6))
            self.assertIn(f"library old.teams.jsonl: 0 teams, it is of another {word}", text)
            self.run_to("--converge", "--library", str(path), "--bench-heroes", "11")
            self.assertEqual(self.result()["bench"], [11])                 # nor do its heroes join the bench

    def test_converge_uses_the_artifacts_of_every_start(self):
        path = Path(self.td.name) / "s.json"
        path.write_text(json.dumps({"teams": [{"heroes": [8], "artifact": 52}, {"heroes": [9]}, {"heroes": [10]}]}),
                        encoding="utf-8")
        code, _, err = self.run_to("--converge", "--teams", self.start_file("t.json", (8,), (9,), (11,)), "--starts", str(path),
                                   "--artifacts", "51")
        self.assertEqual(code, 0, err)

    def test_converge_version_1_library_is_fresh_only_under_its_own_digest(self):
        from tools import modes
        path = self.whole_library()
        lines = path.read_text(encoding="utf-8").splitlines()
        head = {k: v for k, v in json.loads(lines[0]).items() if k in ("mode", "group", "std_level", "attribute_rule", "seeds")}
        for inputs, code_, fresh in (("aa", "c", True), ("bb", "c", False), ("aa", "d", False)):
            calls = []
            path.write_text("\n".join([json.dumps({**head, "library": 1, "inputs": inputs}), *lines[1:]]) + "\n", encoding="utf-8")
            self.assertEqual(self.run_to("--converge", "--library", str(path), extra_patches=[
                mock.patch.object(modes, "hunt_inputs", return_value="aa"), mock.patch.object(modes, "_ENTRY_CODE_1", "c"),
                mock.patch.object(modes, "_entry_code", side_effect=lambda: calls.append(1) or code_)])[0], 0)
            self.assertLessEqual(len(calls), 2)                            # once for the header, once for the file
            self.assertEqual(self.result()["loaded"][0]["older"] == 0, fresh)
            self.assertEqual(self.battles() == 0, fresh)

    def test_converge_interrupted_writes_the_best_so_far(self):
        orig = FakeSearchScorer.play
        for after, code in ((3, 130), (40, 130)):
            def play(self_, field, team, seed):
                if self_.battles >= after:
                    raise KeyboardInterrupt
                return orig(self_, field, team, seed)
            got = self.run_to("--converge", "--budget", "4000",
                              extra_patches=[mock.patch.object(FakeSearchScorer, "play", play)])
            self.assertEqual(got[0], code)
            self.assertEqual(Path(self.out).exists(), after == 40)
        self.assertEqual(self.result()["stop"], "interrupted")

    def test_converge_is_equal_with_the_pool(self):
        from tests import test_score_pool as sp
        from tools import modes
        got = []
        for workers in ("1", "4"):
            patches = [mock.patch.object(modes, "HuntScorer", sp.served(FakeSearchScorer, modes.HuntScorer)),
                       mock.patch.object(sp.score_pool, "ProcessPoolExecutor", sp.InProcess)]
            code, text, err = self.run_to("--converge", "--budget", "1500", "--patience", "1", "--validate", "2", "--workers",
                                          workers, extra_patches=patches)
            self.assertEqual((code, "score ahead: " in err), (0, workers == "4"))
            got.append((text, self.library()[1], Path(self.out).read_bytes()))
        self.assertEqual(got[0], got[1])

    # ---- OPT-64: the team library beside the result ----

    def library(self, tag=""):
        """(the parsed lines, the bytes) of the side file of the result; `tag` ".part" while the run is on."""
        raw = Path(self.out.removesuffix(".json") + tag + ".teams.jsonl").read_bytes()
        self.assertTrue(raw.endswith(b"\n"))
        return [json.loads(x) for x in raw.decode("utf-8").splitlines()], raw

    def test_library_of_the_start_is_a_header_and_a_line_per_field(self):
        self.assertEqual(self.run_to("--validate", "3")[0], 0)             # and the validation battles are not in it
        (head, *lines), _ = self.library()
        doc = self.result()
        self.assertEqual({k: v for k, v in head.items() if k not in ("common", "heroes", "artifacts", "state")}, {
            "library": 2, "mode": "dream-hunt", "group": doc["group"], "std_level": doc["std_level"],
            "attribute_rule": doc["attribute_rule"], "seeds": doc["seeds"]})
        self.assertEqual((sorted(head["heroes"], key=int), head["artifacts"]),
                         ([str(h) for h in range(1, 13)], {"50": 1, "51": 1, "52": 1}))
        for digest in (head["common"], head["state"], *head["heroes"].values()):
            self.assertRegex(digest, "^[0-9a-f]{16}$")
        self.assertEqual([x["field"] for x in lines], [1, 2, 3])           # the made-up week has three fields
        self.assertEqual([{k: x[k] for k in ("heroes", "squares", "artifact")} for x in lines], doc["teams"])
        self.assertEqual([[dict(zip(("kills", "cost_ms", "points", "reach_ms"), e)) for e in x["entries"]] for x in lines],
                         doc["scores"])
        self.assertEqual(doc["library"], {"lines": 4, "state": head["state"]})
        self.assertEqual(sorted(p.name for p in Path(self.td.name).iterdir()), ["r.json", "r.teams.jsonl"])

    def test_library_holds_a_team_once_and_a_failed_score_as_null(self):
        from tools import modes
        none = mock.patch.object(FakeSearchScorer, "play", lambda self_, field, team, seed, orig=FakeSearchScorer.play:
                                 None if 12 in team[0] else orig(self_, field, team, seed))
        self.assertEqual(self.run_to("--budget", "400", extra_patches=[none])[0], 0)
        (_, *lines), _ = self.library()
        teams = [(x["field"], *map(tuple, (x["heroes"], x["squares"])), x["artifact"]) for x in lines]
        self.assertEqual(len(teams), len(set(teams)))
        doc = self.result()
        self.assertEqual(len(teams) * 2, doc["start_battles"] + doc["battles"])
        self.assertEqual(doc["library"]["lines"], len(teams) + 1)
        self.assertGreater(len(doc["accepted"]), 0)
        for x in lines:
            self.assertEqual(x["entries"] is None, 12 in x["heroes"])
        self.assertTrue(any(x["entries"] is None for x in lines))

        def twice(start, bench, spare, free, subs, score, *a, orig=modes.team_split.improve, **k):
            score(0, start[0])
            return orig(start, bench, spare, free, subs, score, *a, **k)
        self.assertEqual(self.run_to(extra_patches=[mock.patch.object(modes.team_split, "improve", twice)])[0], 0)
        self.assertEqual(len(self.library()[0]), 4)                        # scored again by the caller: still one line

    def test_library_of_a_stopped_run_has_whole_lines_only(self):
        orig = FakeSearchScorer.play

        def play(self_, field, team, seed):
            if self_.battles >= 15:                                        # between the two seeds of a team
                raise KeyboardInterrupt
            return orig(self_, field, team, seed)
        self.assertEqual(self.run_to("--budget", "400", extra_patches=[mock.patch.object(FakeSearchScorer, "play", play)])[0], 130)
        self.assertEqual(len(self.library()[0]), 1 + 7)
        self.assertEqual(self.result()["library"]["lines"], 8)

    def test_library_is_on_disk_after_each_score(self):
        seen, orig = [], FakeSearchScorer.score

        def score(self_, field, team):
            seen.append(len(self.library(".part")[0]))
            return orig(self_, field, team)
        self.run_to(extra_patches=[mock.patch.object(FakeSearchScorer, "score", score)])
        self.assertEqual(seen, [1, 2, 3])

    def test_library_twice_is_equal_and_replaces_the_old_file(self):
        side = Path(self.td.name) / "r.teams.jsonl"
        side.write_text("old\n" * 5000, encoding="utf-8")
        self.run_to("--budget", "100")
        first = self.library()[1]
        self.assertNotIn(b"old", first)
        self.run_to("--budget", "100")
        self.assertEqual(self.library()[1], first)

    def test_library_is_equal_with_the_pool(self):
        from tests import test_score_pool as sp
        from tools import modes
        got = []
        for workers in ("1", "4"):
            patches = [mock.patch.object(modes, "HuntScorer", sp.served(FakeSearchScorer, modes.HuntScorer)),
                       mock.patch.object(sp.score_pool, "ProcessPoolExecutor", sp.InProcess)]
            code, _, err = self.run_to("--budget", "100", "--workers", workers, extra_patches=patches)
            self.assertEqual((code, "score ahead: " in err), (0, workers == "4"))
            got.append((self.library()[1], Path(self.out).read_bytes()))
        self.assertEqual(got[0], got[1])

    def test_library_state_is_of_the_account_and_not_of_the_start(self):
        def head(*argv, **kw):
            self.assertEqual(self.run_to(*argv, **kw)[0], 0)
            return self.library()[0][0]
        path = self.teams_file({"teams": [{"heroes": [8]}, {"heroes": [9]}, {"heroes": [10]}]})
        one = head()
        self.assertEqual(head("--teams", path, "--bench", "2"), one)
        up = head(roster={3: b"up"})                                       # one hero one level higher
        self.assertEqual({k for k in one if up[k] != one[k]}, {"heroes", "state"})
        self.assertEqual([h for h in one["heroes"] if up["heroes"][h] != one["heroes"][h]], ["3"])
        up = head(owned={50: 2, 51: 1, 52: 1})                             # and an artifact
        self.assertEqual({k for k in one if up[k] != one[k]}, {"artifacts", "state"})

    def test_library_common_is_what_every_battle_reads(self):
        from tools import modes

        def state(tpl_self=None, login=None, **data):
            d = _classes()(**{"mode": 5, "seed": 1, "groupID": 7, "attrRuleID": 2, **data})
            p = d.self.players.add(uid=987654321)
            p.heroes.add(tid=self.hero, level=1)
            p.jobEquips.add(a=self.equip)
            p.fairies.add(tid=50, level=self.hero)
            sc = SimpleNamespace(profile=d.SerializeToString(), ults="backstage", roster={1: b"x"}, owned={50: 1})
            return modes.hunt_state(sc, (d, {"teamID": 1, **(tpl_self or {})}, {}, {}), login)
        self.hero, self.equip = 1, 1
        one = state()
        self.hero = 2                                                      # another own battle is the template
        self.assertEqual(state({"slotUnits": [1], "fairies": [2]}, seed=9, groupID=8, attrRuleID=3), one)
        self.equip = 2
        for other in (state(), state(stdLvID=4), state({"teamID": 2})):
            self.assertNotEqual(other["common"], one["common"])
        self.equip = 1
        with mock.patch.object(modes, "_ENTRY_CODE", ("other",)):
            self.assertNotEqual(state()["common"], one["common"])
        self.assertEqual(state(login=77), {**one, "login_ms": 77})         # the order of two states, not a part of one
        self.assertNotIn("987654321", json.dumps(one))

    def test_library_is_written_by_a_run_with_a_result_only(self):
        self.run_to("--show")
        with mock.patch("tools.modes.hunt_back_test"):
            run_hunt(["--back-test"])
        with mock.patch.object(FakeSearchScorer, "score", side_effect=KeyboardInterrupt):
            self.assertEqual(self.run_to()[0], 130)
        self.assertEqual(list(Path(self.td.name).iterdir()), [])

    def test_library_inside_the_repository_is_refused(self):
        from gamelab.paths import REPO_ROOT, InsideRepoError
        from tools import modes
        with self.assertRaises(InsideRepoError):
            modes.HuntLibrary(REPO_ROOT / "zz-hunt.json", {})
        self.assertEqual(list(REPO_ROOT.glob("zz-hunt*")), [])

    def killed(self, *argv, after=20):
        """A run that ends hard on battle `after`; the bytes it leaves."""
        orig = FakeSearchScorer.play

        def play(self_, field, team, seed):
            if self_.battles >= after:
                raise SystemError("killed")
            return orig(self_, field, team, seed)
        with self.assertRaises(SystemError):
            self.run_to("--budget", "400", *argv, extra_patches=[mock.patch.object(FakeSearchScorer, "play", play)])
        return self.library(".part")[1]

    def test_library_of_an_earlier_result_stays_until_the_next_result(self):
        self.run_to()
        before = self.library()[1], Path(self.out).read_bytes()
        self.killed()
        self.assertEqual((self.library()[1], Path(self.out).read_bytes()), before)

    def test_library_of_a_killed_run_is_gone_on_from(self):
        self.run_to("--budget", "400")
        whole = self.library()[1]
        part = Path(self.td.name) / "r.part.teams.jsonl"
        left = self.killed()
        self.assertEqual(len(left.splitlines()), 1 + 10)
        part.write_bytes(left + b'{"artifact":0,"ent')                    # and the last line was cut
        self.killed(after=8)                                              # shorter than the first: nothing is lost
        self.assertEqual(part.read_bytes(), left)
        self.run_to("--budget", "400")
        self.assertEqual(self.library()[1], whole)
        self.assertFalse(part.exists())

    def test_library_part_of_another_state_is_put_aside(self):
        left = self.killed()
        self.run_to("--budget", "0", owned={50: 2, 51: 1, 52: 1})
        lines, raw = self.library()
        self.assertEqual(len(lines), 4)
        self.assertNotEqual(raw.splitlines()[0], left.splitlines()[0])
        aside = [p.read_bytes() for p in Path(self.td.name).glob("r.part-*")]
        self.assertEqual(aside, [left])
        self.killed()
        self.killed("--seeds", "3")                                        # one state, two seed lists: both stay
        self.run_to()
        self.assertEqual(len(list(Path(self.td.name).glob("r.part-*"))), 2)
        (Path(self.td.name) / "r.part.teams.jsonl").write_bytes(b"\xff{")   # no header at all
        self.assertEqual(self.run_to()[0], 0)
        self.assertIn(b"\xff{", [p.read_bytes() for p in Path(self.td.name).glob("r.part-*")])

    def test_library_of_a_late_error_stays_and_of_an_unscored_start_goes(self):
        from tools import modes

        def late(start, bench, spare, free, subs, score, *a, **k):
            for f, t in enumerate(start):
                score(f, t)
            raise ValueError("late")
        self.assertIn("late", str(self.run_to(extra_patches=[mock.patch.object(modes.team_split, "improve", late)])[0]))
        self.assertEqual(len(self.library(".part")[0]), 4)
        part = Path(self.td.name) / "r.part.teams.jsonl"
        kept = part.read_bytes()
        none = mock.patch.object(FakeSearchScorer, "score", side_effect=KeyboardInterrupt)
        self.assertEqual(self.run_to(extra_patches=[none])[0], 130)
        self.assertEqual(part.read_bytes(), kept)                         # it was there before this run
        part.unlink()
        self.assertIn("scores None", str(self.run_to(extra_patches=[
            mock.patch.object(FakeSearchScorer, "score", return_value=None)])[0]))
        self.assertEqual(list(Path(self.td.name).iterdir()), [])

    # ---- OPT-47 best of N, step 4: held-out validation (--validate V) ----

    SEARCH = ["--seed", "1", "--seed", "2"]

    def hunt_v(self, *argv, out=None, play=None):
        """A search on seeds 1 and 2 (plus `argv`); `play(orig, self_, field, team, seed)` replaces the fake battle.
        Returns (code, text, err, held-out seeds played, in order of first play)."""
        orig, seen = FakeSearchScorer.play, []

        def wrapped(self_, field, team, seed):
            if seed not in (1, 2) and seed not in seen:
                seen.append(seed)
            return play(orig, self_, field, team, seed) if play else orig(self_, field, team, seed)
        with mock.patch.object(FakeSearchScorer, "play", wrapped):
            code, text, err = run_hunt(["--date", "2026-12-18", *argv, "--out", out or self.out])
        return code, text, err, seen

    def held_out(self, v, exclude=(1, 2)):
        from tools import winprob
        return winprob.fresh_seeds(v, exclude=exclude)

    def test_validate_zero_plays_nothing_extra(self):
        code, text, _, seen = self.hunt_v(*self.SEARCH, "--budget", "400")
        doc = self.result()
        self.assertEqual((code, doc["validation"], seen), (0, None, []))
        self.assertTrue(text.rstrip().split("result:")[0].count("; not validated") == 1)
        self.assertEqual(self.battles(), doc["start_battles"] + doc["battles"])

    def test_validate_after_a_search_that_moved_counts_fields_and_changed_fields(self):
        code, text, _, seen = self.hunt_v(*self.SEARCH, "--budget", "400", "--validate", "5")
        doc = self.result()
        self.assertEqual(code, 0)
        changed = sum(a != b for a, b in zip(doc["start"]["teams"], doc["teams"]))
        self.assertGreater(changed, 0)
        v = doc["validation"]
        self.assertEqual(v["battles"], 5 * (3 + changed))
        self.assertEqual(self.battles(), doc["start_battles"] + doc["battles"] + v["battles"])   # outside the budget
        self.assertEqual(v["seeds"], self.held_out(5))
        self.assertEqual((v["failed_seeds"], v["index"]), ([], 0))
        self.assertEqual(sorted(v), ["battles", "best", "failed_seeds", "index", "seeds", "start", "verdict"])
        self.assertEqual(sorted(v["best"]), ["best_of", "totals"])
        self.assertIn(v["verdict"], ("better", "equal", "worse"))
        self.assertIn("validation: 5 of 5 held-out seeds, best of 10 = attempt 1: ", text)
        self.assertIn(f"best is {v['verdict']}; {v['battles']} battles", text)
        self.assertNotIn("not validated", text)

    def test_validate_when_the_best_is_the_start(self):
        code, text, _, _ = self.hunt_v(*self.SEARCH, "--validate", "5")
        v = self.result()["validation"]
        self.assertEqual((code, v["battles"], v["verdict"]), (0, 5 * 3, "same teams"))
        self.assertEqual(v["start"]["best_of"], v["best"]["best_of"])
        self.assertIn("same teams; 15 battles", text)

    def test_validate_worse_when_only_the_search_seeds_reward_the_best(self):
        def play(orig, self_, field, team, seed):
            if seed in (1, 2):
                return orig(self_, field, team, seed)
            self_.battles += 1                                   # held out: more power is slower, nothing kills
            power = sum(team[0]) + (10 if team[2] else 0)
            return 0, False, 50000 + power * 1000
        code, text, _, _ = self.hunt_v(*self.SEARCH, "--budget", "400", "--validate", "4", play=play)
        doc = self.result()
        self.assertEqual(code, 0)
        self.assertGreater(len(doc["accepted"]), 0)
        self.assertEqual(doc["validation"]["verdict"], "worse")
        self.assertIn("best is worse;", text)

    def test_validate_one_failing_seed_is_dropped_for_both_states(self):
        bad = self.held_out(4)[1]

        def play(orig, self_, field, team, seed):
            return None if seed == bad else orig(self_, field, team, seed)
        code, text, _, _ = self.hunt_v(*self.SEARCH, "--budget", "400", "--validate", "4", play=play)
        v = self.result()["validation"]
        self.assertEqual((code, v["failed_seeds"], v["seeds"]), (0, [bad], self.held_out(4)))
        for state in ("start", "best"):
            self.assertEqual([t["seed"] for t in v[state]["totals"]], [s for s in v["seeds"] if s != bad])
        self.assertIn("validation: 3 of 4 held-out seeds", text)

    def test_validate_every_seed_failing_is_not_played(self):
        def play(orig, self_, field, team, seed):
            return orig(self_, field, team, seed) if seed in (1, 2) else None
        code, text, _, _ = self.hunt_v(*self.SEARCH, "--validate", "3", play=play)
        v = self.result()["validation"]
        self.assertEqual((code, v["verdict"], v["start"], v["best"], v["index"]), (0, "not played", None, None, None))
        self.assertEqual(v["failed_seeds"], v["seeds"])
        self.assertIn("0 of 3 held-out seeds played: not played", text)

    def test_validate_seeds_never_include_a_search_seed(self):
        from tools import winprob
        first = winprob.fresh_seeds(5)
        # search seeds that are the scheme's own first seeds, from --seed
        self.hunt_v("--seed", str(first[0]), "--seed", str(first[1]), "--validate", "5")
        v = self.result()["validation"]
        self.assertEqual(v["seeds"], winprob.fresh_seeds(5, exclude=first[:2]))
        self.assertFalse(set(v["seeds"]) & set(first[:2]))
        # from --seeds
        run_hunt(["--date", "2026-12-18", "--seeds", "3", "--validate", "6", "--out", self.out])
        doc = self.result()
        self.assertFalse(set(doc["validation"]["seeds"]) & set(doc["seeds"]))
        # from a --teams file
        path = self.teams_file({"seeds": [first[2], first[3]], "teams": [{"heroes": [1, 2]}, {"heroes": [3]},
                                                                           {"heroes": [5, 6]}]})
        run_hunt(["--date", "2026-12-18", "--teams", path, "--validate", "5", "--out", self.out])
        doc = self.result()
        self.assertEqual(doc["seeds"], [first[2], first[3]])
        self.assertEqual(doc["validation"]["seeds"], winprob.fresh_seeds(5, exclude=[first[2], first[3]]))
        self.assertFalse(set(doc["validation"]["seeds"]) & set(doc["seeds"]))

    def test_validate_interrupted_leaves_null_says_so_and_exits_130(self):
        def play(orig, self_, field, team, seed):
            if seed not in (1, 2):
                raise KeyboardInterrupt
            return orig(self_, field, team, seed)
        code, text, _, _ = self.hunt_v(*self.SEARCH, "--budget", "400", "--validate", "3", play=play)
        doc = self.result()
        self.assertEqual(code, 130)
        self.assertIsNone(doc["validation"])
        self.assertIn("validation: interrupted", text)
        self.assertEqual(doc["stop"], "interrupted during validation")          # not the search's earlier reason
        self.assertIn("stopped: interrupted during validation", text)

    def test_interrupt_in_the_search_skips_validation_and_exits_130(self):
        from tools import team_split
        calls, orig_moves = [], team_split.moves

        def moves(*a, **k):
            calls.append(1)
            if len(calls) == 3:
                raise KeyboardInterrupt
            return orig_moves(*a, **k)
        with mock.patch.object(team_split, "moves", moves):
            code, text, _, seen = self.hunt_v(*self.SEARCH, "--budget", "400", "--validate", "3")
        doc = self.result()
        self.assertEqual((code, doc["stop"], doc["validation"], seen), (130, "interrupted", None, []))
        self.assertIn("validation: skipped", text)

    def test_validate_a_saved_best_through_teams(self):
        self.hunt_v(*self.SEARCH, "--budget", "400")
        saved = self.result()
        again = str(Path(self.td.name) / "again.json")
        code, text, _, _ = self.hunt_v("--teams", self.out, "--budget", "0", "--validate", "4", out=again)
        doc = self.result(again)
        self.assertEqual(code, 0)
        self.assertEqual(doc["teams"], saved["teams"])
        self.assertEqual(doc["seeds"], saved["seeds"])
        self.assertEqual(doc["validation"]["battles"], 4 * 3)                  # the start is the saved best
        self.assertEqual(doc["validation"]["verdict"], "same teams")
        self.assertEqual(doc["validation"]["seeds"], self.held_out(4))

    def test_validate_twice_writes_equal_bytes(self):
        second = str(Path(self.td.name) / "r2.json")
        for o in (self.out, second):
            code, _, _, _ = self.hunt_v(*self.SEARCH, "--budget", "400", "--validate", "4", out=o)
            self.assertEqual(code, 0)
        self.assertEqual(Path(self.out).read_bytes(), Path(second).read_bytes())
        self.assertIsNotNone(self.result()["validation"])

    def test_show_with_validate_prints_the_cap_line(self):
        code, text, _ = run_hunt(["--date", "2026-12-18", "--show", "--seeds", "2", "--validate", "5"])
        self.assertEqual(code, 0)
        self.assertEqual(self.battles(), 0)
        self.assertIn("validation: at most 30 battles, outside the budget", text)

    def test_hunt_entry_is_the_entry_the_scorer_reports(self):
        from tools import modes
        sc = object.__new__(modes.HuntScorer)
        sc.seeds = (5,)
        for rnd in ((10000, True, 70000), (4000, False, 90000), (12000, False, 80000)):
            with mock.patch.object(modes.HuntScorer, "play", lambda self_, f, t, sd, rnd=rnd: rnd):
                got = sc.score(1, "team")
            self.assertEqual(got, (modes.hunt_entry(*rnd),))
        self.assertEqual(modes.hunt_entry(10000, True, 70000), (1, 70000, 10000, 70000))
        self.assertEqual(modes.hunt_entry(4000, False, 90000), (0, 90000, 4000, 90000 * 1.6))

    def test_helpers(self):
        from tools import modes
        self.assertEqual(modes.hunt_bench({1: 5, 2: 9, 3: 9}, [1, 2, 3, 4], {4}, 2), [2, 3])
        self.assertEqual([modes.hunt_max_heroes(x) for x in (
            None, dict(HUNT_LIMITS, count=None), dict(HUNT_LIMITS, count=(5, "less")), dict(HUNT_LIMITS, count=(0, "less")),
            dict(HUNT_LIMITS, count=(5, "greater")), HUNT_LIMITS)], [None, None, 4, None, None, 5])


class HuntShare(unittest.TestCase):
    """OPT-47 F2 step 17b: `--teams share:K` on made-up entries (no game data, no uid, no record id)."""
    ROSTER = {h: b"" for h in range(1, 13)}
    GS = {h: 100 * h for h in range(1, 13)}
    FIELDS = {f: {"free": tuple(range(1, 14)), "npc": (7,) if f == 2 else (), "npc_squares": (13,) if f == 2 else (),
                  "limits": HUNT_LIMITS} for f in (1, 2, 3)}

    @staticmethod
    def entry(teams, arts=(50, 0, 0), param=3, damage=900_000):
        return {"pos": 0, "param": param, "damage": damage, "std_lv": 1,
                "units": [[i + 1, t] for i, t in enumerate(teams)], "artifacts": list(arts)}

    @staticmethod
    def h(hid, sq, kind="hero", sup=None):
        return [kind, hid, sq, sup]

    def spec(self, entry, roster=None, owned=None, fields=None, gs=None, units=None):
        from tools import modes
        return modes.hunt_share_spec(entry, self.ROSTER if roster is None else roster, self.GS if gs is None else gs,
                                     {50: 1, 51: 1} if owned is None else owned, fields or self.FIELDS, units or {})

    def full(self):
        h = self.h
        return self.entry([[h(1, 1), h(2, 2)], [h(3, 4), h(4, 5)], [h(5, 6), h(6, 8)]])

    def test_every_hero_owned_no_replacement_squares_as_listed(self):
        teams, notes = self.spec(self.full())
        self.assertEqual(notes, [])
        self.assertEqual([t[0] for t in teams], [(1, 2), (3, 4), (5, 6)])
        self.assertEqual(teams[2][1], {5: 6, 6: 8})
        self.assertEqual(teams[0][3], 50)

    def test_missing_hero_replaced_after_all_listed_owned_are_reserved(self):
        h = self.h
        # hero 12 (the strongest) is listed in team 3; team 1's missing hero 99 must not take it, nor the NPC 7 of field 2
        e = self.entry([[h(99, 3), h(2, 2)], [h(3, 4), h(98, 5)], [h(12, 6), h(6, 8)]])
        teams, notes = self.spec(e)
        self.assertEqual(teams[0][0], (11, 2))                       # 12 is reserved: the next strongest
        self.assertEqual(teams[0][1][11], 3)                          # on the listed square
        self.assertEqual(teams[1][0], (3, 10))                        # 11 taken: 10 (7 is the field's NPC, anyway)
        self.assertEqual(teams[1][1][10], 5)
        self.assertEqual(teams[2][0], (12, 6))
        self.assertEqual(sorted(f for f, _ in notes), [1, 2])
        self.assertIn("hero 99 not owned: replaced by hero 11 on square 3", notes[0][1])

    def test_a_listed_hero_that_is_the_fields_npc_is_reported_as_the_npc_not_as_not_owned(self):
        h = self.h
        # hero 7 is field 2's NPC and is in the roster; the entry lists it as a team hero there
        e = self.entry([[h(1, 1), h(2, 2)], [h(3, 4), h(7, 5)], [h(5, 6), h(6, 8)]])
        teams, notes = self.spec(e)
        text = " | ".join(t for _, t in notes)
        self.assertIn("hero 7 is the field's NPC: replaced by hero", text)
        self.assertNotIn("hero 7 not owned", text)
        self.assertNotIn(7, teams[1][0])

    def test_replacement_is_never_the_fields_npc_or_a_refused_hero(self):
        h = self.h
        roster = {7: b"", 8: b"", 9: b"", 1: b"", 4: b""}
        limits = dict(HUNT_LIMITS, allow=frozenset({7, 1}), races=frozenset(), jobs=frozenset())
        fields = {f: dict(v, limits=limits if f == 2 else HUNT_LIMITS) for f, v in self.FIELDS.items()}
        e = self.entry([[h(1, 1)], [h(4, 2), h(99, 3)], [h(9, 3)]], arts=(0, 0, 0))
        teams, notes = self.spec(e, roster=roster, fields=fields)
        # field 2: 7 is its NPC and 8 is not on its allow list (9 is reserved by field 3): no replacement
        self.assertEqual(teams[2][0], (9,))
        self.assertEqual(teams[1][0], (4,))
        self.assertTrue(any("no replacement left" in t for f, t in notes if f == 2))

    def test_no_candidate_below_the_minimum_stops_by_name(self):
        h = self.h
        fields = {f: dict(v, limits=dict(HUNT_LIMITS, count=(2, "equal"))) for f, v in self.FIELDS.items()}
        e = self.entry([[h(1, 1), h(2, 2)], [h(3, 4), h(99, 5)], [h(5, 6), h(6, 8)]])
        with self.assertRaisesRegex(ValueError, "field 2 holds 1 heroes after the fill, the field needs 2"):
            self.spec(e, roster={h_: b"" for h_ in (1, 2, 3, 5, 6)}, fields=fields)
        # a shorter team that still meets a minimum of 1 is fine
        teams, _ = self.spec(e, roster={h_: b"" for h_ in (1, 2, 3, 5, 6)})
        self.assertEqual(teams[1][0], (3,))

    def test_artifact_not_owned_or_used_by_an_earlier_team_is_none(self):
        e = self.full()
        e["artifacts"] = [50, 50, 99]
        teams, notes = self.spec(e)
        self.assertEqual([t[3] for t in teams], [50, 0, 0])
        self.assertEqual([t for f, t in notes if f == 2], ["artifact already in an earlier team: none"])
        self.assertEqual([t for f, t in notes if f == 3], ["artifact not owned: none"])

    def test_hero_in_two_teams_is_refused(self):
        h = self.h
        e = self.entry([[h(1, 1), h(2, 2)], [h(3, 4), h(2, 5)], [h(5, 6)]])
        with self.assertRaisesRegex(ValueError, "hero 2 is in teams 1 and 2"):
            self.spec(e)
        e = self.entry([[h(1, 1), h(1, 2)], [h(3, 4)], [h(5, 6)]])
        with self.assertRaisesRegex(ValueError, "hero 1 is twice in team 1"):
            self.spec(e)

    def test_team_ids_must_be_the_fields(self):
        e = self.full()
        e["units"][2][0] = 7
        with self.assertRaisesRegex(ValueError, r"team ids \[1, 2, 7\] are not the fields 1-3"):
            self.spec(e)

    def test_unit_on_the_npc_square_is_the_npc_and_not_taken(self):
        h = self.h
        e = self.entry([[h(1, 1)], [["other", 0, 13, None], h(3, 4)], [h(5, 6), ["other", 0, 9, None]]], arts=(0, 0, 0))
        teams, notes = self.spec(e)
        self.assertEqual([t[0] for t in teams], [(1,), (3,), (5,)])
        self.assertEqual(notes, [(2, "unit on square 13 is the field's NPC: not taken"),
                                 (3, "unit of kind other on square 9: not taken")])

    def test_hero_on_an_npc_square_is_repaired_and_printed(self):
        from tools import modes
        h = self.h
        e = self.entry([[h(1, 1)], [h(3, 13), h(4, 5)], [h(5, 6)]], arts=(0, 0, 0))
        spec, _ = self.spec(e)
        tpl = {f: {"subs": {}} for f in (1, 2, 3)}
        team, notes = modes.hunt_place(tpl, self.FIELDS, 2, *spec[1])
        self.assertEqual(team, ((3, 4), (1, 5), 0))
        self.assertEqual(notes, [(2, "unit 0 on an NPC square: square 1")])

    def test_subordinate_with_no_listed_square_takes_the_lowest_free_one(self):
        from tools import modes
        h = self.h
        sub = lambda tid: {"unitKey": {"subordinate": {"tid": tid}}, "slotID": 1}
        e = self.entry([[h(1, 2), h(2, 3), h(9999, 8, "sub", 1)], [h(3, 4)], [h(5, 6)]], arts=(0, 0, 0))
        spec, _ = self.spec(e)
        self.assertEqual(spec[0][2], {(1, 9999): 8})                  # the listed one is kept
        tpl = {1: {"subs": {1: [sub(9999)], 2: [sub(5016)]}}, 2: {"subs": {}}, 3: {"subs": {}}}
        team, notes = modes.hunt_place(tpl, self.FIELDS, 1, *spec[0])
        self.assertEqual(team[1], (2, 3, 8, 1))                      # 5016 has no listed square: lowest free is 1
        self.assertEqual(notes, [(1, "unit 3 with no recorded square: square 1")])

    def test_a_subordinate_of_a_replaced_hero_is_dropped(self):
        h = self.h
        e = self.entry([[h(99, 1), h(2, 2), h(9999, 8, "sub", 99)], [h(3, 4)], [h(5, 6)]], arts=(0, 0, 0))
        teams, _ = self.spec(e)
        self.assertEqual(teams[0][2], {})

    # --- the store ---

    def store(self, rows):
        """A history store with the share tables and made-up rows (type, grp, sha, pos, svr_ms, frame, param, units)."""
        import sqlite3
        from tools import records
        self.n_db = getattr(self, "n_db", 0) + 1
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        path = Path(td.name) / f"b{self.n_db}.db"
        con = sqlite3.connect(path)
        con.executescript(records.SCHEMA)
        for type_, grp, sha, pos, ms, frame, param, units in rows:
            con.execute("INSERT OR IGNORE INTO share_lineups VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (type_, 1, sha, None, grp, 1, param, 1000 * param, 0, 0, len(units), __import__("json").dumps(units),
                         "[50, 0, 0]", "[]"))
            con.execute("INSERT INTO share_sightings VALUES (?,?,?,?,?,?)", (sha, "cap", "s", frame, pos, ms))
        con.commit()
        con.close()
        return path

    def test_entries_are_the_newest_list_of_the_group_in_list_order(self):
        from tools import modes
        u = [[1, [["hero", 1, 1, None]]]]
        path = self.store([(6, 700, "a", 1, 100, 4, 3, u), (6, 700, "b", 0, 100, 4, 5, u),   # an older list, pos out of order
                           (6, 700, "c", 1, 200, 9, 4, u), (6, 700, "d", 0, 200, 9, 6, u),   # the newest list
                           (6, 701, "e", 0, 300, 2, 7, u), (3, 700, "f", 0, 400, 2, 8, u)])  # another group, another type
        got = modes.hunt_share_entries(path, 6, 700)
        self.assertEqual([(e["pos"], e["param"]) for e in got], [(0, 6), (1, 4)])
        self.assertEqual(got[0]["units"], u)
        self.assertEqual(got[0]["artifacts"], [50, 0, 0])

    def test_no_store_no_table_no_entry_name_the_maintainers_fetch(self):
        from tools import modes
        import sqlite3
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        bare = Path(td.name) / "bare.db"
        sqlite3.connect(bare).close()
        for path in (Path(td.name) / "none.db", bare, self.store([(6, 701, "e", 0, 300, 2, 7, [])])):
            with self.assertRaisesRegex(ValueError, "maintainer decides"):
                modes.hunt_share_entries(path, 6, 700)

    def test_store_is_opened_read_only(self):
        from tools import modes
        path = self.store([(6, 700, "a", 0, 100, 1, 3, [[1, []]])])
        before = path.read_bytes()
        modes.hunt_share_entries(path, 6, 700)
        self.assertEqual(path.read_bytes(), before)

    def test_entry_with_the_wrong_team_count_is_not_usable(self):
        from tools import modes
        es = [self.full(), self.entry([[self.h(1, 1)]]), self.full()]
        self.assertEqual(len(modes.hunt_share_usable(es, 3)), 2)

    # --- the argument, the time, the comparison ---

    def test_share_k_forms(self):
        from tools import modes
        self.assertEqual(modes.hunt_share_k("share:3"), 3)
        self.assertIsNone(modes.hunt_share_k("teams.json"))
        for bad in ("share:0", "share:x", "share:", "share:-1", "share:1.5", "share:٣"):
            with self.assertRaises(ValueError, msg=bad):
                modes.hunt_share_k(bad)
            self.assertEqual(parse("dream-hunt", "cap", "--teams", bad), "bad", bad)

    def test_time_is_the_limit_minus_damage_and_never_below_zero(self):
        from tools import modes
        self.assertEqual(modes.hunt_share_time({"damage": 930_000}, 999_999), 69_999)
        self.assertEqual(modes.hunt_share_time({"damage": 2_000_000}, 999_999), 0)

    def test_time_limit_is_read_through_the_clients_table(self):
        from tools import modes
        lua = SimpleNamespace(eval=lambda src: (lambda span: {1: 999_999}.get(span)))
        self.assertEqual(modes.hunt_time_limit(lua, 1), 999_999)
        with self.assertRaisesRegex(ValueError, "no row for span 2"):
            modes.hunt_time_limit(lua, 2)

    def test_outranks_by_kills_then_less_time_and_a_tie_is_not_outranked(self):
        from tools import modes
        es = [{"param": 5, "damage": 900_000}, {"param": 4, "damage": 100_000}, {"param": 4, "damage": 950_000},
              {"param": 0, "damage": 0}]
        # limit 1_000_000: times 100_000, 900_000, 50_000, 1_000_000
        self.assertEqual(modes.hunt_outranks(5, 99_999, es, 1_000_000), 4)
        self.assertEqual(modes.hunt_outranks(5, 100_000, es, 1_000_000), 3)    # a tie with the first entry
        self.assertEqual(modes.hunt_outranks(4, 60_000, es, 1_000_000), 2)     # fewer kills than the first; slower than the third
        self.assertEqual(modes.hunt_outranks(0, 1, es, 1_000_000), 1)

    # --- the command ---

    def run_share(self, argv, entries, limit=1_000_000, **kw):
        from tools import modes
        self.n_run = getattr(self, "n_run", 0) + 1
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.out = str(Path(td.name) / "r.json")
        with mock.patch.object(modes, "hunt_share_entries", side_effect=entries if isinstance(entries, Exception) else
                               (lambda *a: entries)), mock.patch.object(modes, "hunt_time_limit", return_value=limit):
            return run_hunt(["--date", "2026-12-18", "--seeds", "2", "--out", self.out, *argv], **kw)

    def listed(self):
        h = self.h
        a = self.entry([[h(1, 1), h(2, 2)], [h(3, 4), h(99, 5), ["other", 0, 13, None]], [h(5, 6), h(6, 8)]],
                       arts=(50, 0, 99), param=3, damage=900_000)
        b = self.entry([[h(3, 1)], [h(4, 4)], [h(5, 6)]], arts=(0, 0, 0), param=2, damage=100_000)   # shares heroes: fine
        return [a, self.entry([[h(1, 1)]]), b]

    def test_command_builds_the_start_prints_notes_and_the_outranks_line(self):
        import json
        code, text, _ = self.run_share(["--teams", "share:1"], self.listed())
        self.assertEqual(code, 0)
        self.assertIn("start: shared lineup 1 of 2 listed (kills 3, time 100.0 s, owned heroes 5 of 6)", text)
        self.assertIn("  field 2: unit on square 13 is the field's NPC: not taken", text)
        self.assertIn("  field 2: hero 99 not owned: replaced by hero 12 on square 5", text)
        self.assertIn("  field 3: artifact not owned: none", text)
        doc = json.loads(Path(self.out).read_text(encoding="utf-8"))
        self.assertEqual([t["heroes"] for t in doc["start"]["teams"]], [[1, 2], [3, 12], [5, 6]])
        self.assertEqual([t["artifact"] for t in doc["start"]["teams"]], [50, 0, 0])
        self.assertEqual(doc["share"]["listed"], 3)                      # the whole list, skipped entry included
        self.assertRegex(text, r"listed entries the best found outranks by \(kills, time\): \d of 3 \(the start: \d\); "
                               r"each side is its best of 10 = attempt 1 of 2 seeds")
        # the output is a valid --teams file
        again = str(Path(self.out).with_name("again.json"))
        code, _, _ = run_hunt(["--date", "2026-12-18", "--seeds", "2", "--teams", self.out, "--out", again])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(Path(again).read_text(encoding="utf-8"))["start"]["teams"], doc["start"]["teams"])

    def test_k_indexes_the_usable_entries_and_beyond_names_the_count(self):
        code, text, err = self.run_share(["--teams", "share:2"], self.listed())
        self.assertEqual(code, 0)
        self.assertIn("start: shared lineup 2 of 2 listed (kills 2, time 900.0 s", text)
        code, _, err = self.run_share(["--teams", "share:3"], self.listed())
        self.assertIn("the list holds 2 entries with 3 teams (1 of 3 listed skipped)", str(code) + err)
        self.assertEqual(sum(sc.battles for sc in FakeSearchScorer.made), 0)

    def test_no_list_stops_before_any_battle(self):
        code, _, err = self.run_share(["--teams", "share:1"], ValueError("no Dream Hunt list: the maintainer decides"))
        self.assertIn("no Dream Hunt list", str(code) + err)
        self.assertEqual(sum(sc.battles for sc in FakeSearchScorer.made), 0)

    def test_a_hero_in_two_teams_of_the_entry_stops_the_run(self):
        h = self.h
        bad = self.entry([[h(1, 1)], [h(1, 4)], [h(5, 6)]])
        code, _, err = self.run_share(["--teams", "share:1"], [bad])
        self.assertIn("hero 1 is in teams 1 and 2", str(code) + err)

    def test_show_lists_up_to_five_entries_with_kills_time_and_owned_heroes(self):
        h = self.h
        many = [self.entry([[h(1, 1), h(40 + i, 2)], [h(3, 4)], [h(5, 6)]], param=i, damage=800_000 + i) for i in range(7)]
        code, text, _ = self.run_share(["--teams", "share:1", "--show"], many)
        self.assertEqual(code, 0)
        self.assertEqual(sum(1 for ln in text.splitlines() if ln.startswith("  share ")), 5)
        self.assertIn("  share 1: kills 0, time 200.0 s, owned heroes 3 of 4", text)
        self.assertNotIn("listed entries the best", text)

    def test_back_test_mapping_line_counts_the_battles_it_compared(self):
        from tools import modes
        lines = []
        msg = SimpleNamespace(DESCRIPTOR=SimpleNamespace(full_name="cs.Dn"), svrMs=2_000_000)
        bt = ("x", SimpleNamespace(mode=94, groupID=700, stdLvID=800, self=SimpleNamespace(
            players=[SimpleNamespace(uid=5)])), object())

        def play(state, cfg, m, data, out, fields, share=None):
            share += [True, False]
            return "ok", [True] * 5, [], True
        with tempfile.TemporaryDirectory() as td:
            Path(td, "a_dn.bin").write_bytes(b"")
            with mock.patch.object(lineup, "_messages", return_value=[msg]), \
                    mock.patch.object(modes.replay_battles, "find_battles", return_value=[bt]), \
                    mock.patch.object(modes.accounts, "read_account",
                                      return_value={"user": SimpleNamespace(schedules=[]), "data": 1}), \
                    mock.patch.object(modes, "read_hunt_config", return_value=({}, {})), \
                    mock.patch.object(modes, "hunt_entries", return_value={}), \
                    mock.patch.object(modes, "hunt_battle", return_value=(1, 1, 1, 700, 800)), \
                    mock.patch.object(modes, "round_state", return_value=("state",)), \
                    mock.patch.object(modes, "hunt_play_battle", side_effect=play):
                modes.hunt_back_test([td], None, None, object(), out=lines.append)
        self.assertEqual(lines[-1], "share mapping: starts equal to the recorded start: 1 of 2")

    def test_roundtrip_of_a_recorded_battle_equals_hunt_start(self):
        from tools import modes
        rs = [([1, 2], {1: 1, 2: 2}, {(1, 5016): 3}, [None, None], 50),
              ([3, 4], {3: 13, 4: 2}, {}, [None, None], 51), ([5], {5: 6}, {}, [None, None], 0)]
        bt = SimpleNamespace(rounds=list(range(3)))
        sub = lambda tid: {"unitKey": {"subordinate": {"tid": tid}}, "slotID": 1}
        tpl = {1: {"subs": {1: [sub(5016)]}}, 2: {"subs": {}}, 3: {"subs": {}}}
        with mock.patch.object(modes, "recorded_team", side_effect=lambda o, k: rs[k]):
            teams, _ = modes.hunt_start(bt, tpl, self.FIELDS, self.ROSTER, {50: 1, 51: 1})
            self.assertTrue(modes.hunt_share_roundtrip(bt, teams, tpl, self.FIELDS, self.ROSTER, {50: 1, 51: 1}))
            self.assertFalse(modes.hunt_share_roundtrip(bt, {**teams, 3: ((5,), (1,), 0)}, tpl, self.FIELDS,
                                                        self.ROSTER, {50: 1, 51: 1}))


HuntScorerTests._real_fields = staticmethod(__import__("tools.modes", fromlist=["x"]).hunt_fields)
HuntScorerTests._real_templates = staticmethod(__import__("tools.modes", fromlist=["x"]).hunt_templates)


if __name__ == "__main__":
    unittest.main()


class DreamScorerTests(unittest.TestCase):
    """OPT-53 step 1: `DreamScorer` and `dream-realm --back-test` on the fake engine of `HuntScorerTests` (made-up ids)."""
    TPL = HuntScorerTests.TPL
    setUp = HuntScorerTests.setUp
    STATE = (object(), {}, {1: b"a", 2: b"b", 3: b"c"}, {50: 3})

    def scorer(self, seeds=(11,)):
        return self.modes.DreamScorer(self.STATE, object(), 700, 800, 1, [1, 2, 3], seeds)

    def battle(self, uid=5, damage=7, rule=1):
        data = SimpleNamespace(mode=14, groupID=700, stdLvID=800, seed=11, attrRuleID=rule,
                               self=SimpleNamespace(players=[SimpleNamespace(uid=uid)]))
        return ("d", "s", 1, "p", data, SimpleNamespace(rounds=[0], damage=damage))

    def run_bt(self, battles, team=([1, 2], {1: 1, 2: 2}, {}, [None, None], 50), state="state", reads=None):
        modes = self.modes
        lines = []
        fields = {700: {1: self.fields[1]}}
        patches = [mock.patch.object(modes, "own_battles", return_value=battles),
                   mock.patch.object(modes, "recorded_team", return_value=team),
                   mock.patch.object(modes, "round_state", return_value=self.STATE if state == "state" else state),
                   mock.patch.object(modes.accounts, "read_account", side_effect=reads or (lambda *a, **k: {"data": 1}))]
        orig = modes.dream_play_battle
        patches.append(mock.patch.object(modes, "dream_play_battle", side_effect=lambda s, c, d, o, f, share=None: orig(s, c, d, o, fields, share)))
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            got = modes.dream_back_test(["d"], None, None, object(), out=lines.append)
        return got, lines

    # --- the scorer ---

    def test_play_gives_the_damage_of_the_engine_and_profiles_mode_14(self):
        modes = self.modes
        seen = []
        with mock.patch.object(lineup, "battle_profile", side_effect=lambda d, m, s: seen.append(m) or SimpleNamespace(
                SerializeToString=lambda: b"")):
            sc = self.scorer()
        self.assertEqual((seen, modes.DreamScorer.MODE, modes.HuntScorer.MODE), ([14], 14, 94))
        self.assertEqual(sc.play(1, ((1, 2), (1, 2), 50), 11), 7)
        self.assertEqual(self.played[0][1][:5], (800, 700, 1, (1, 2), 11))
        self.assertEqual(self.played[0][1][5], (50, 3))

    def test_score_gives_one_damage_per_seed_and_none_when_a_seed_fails(self):
        sc = self.scorer(seeds=(1, 2))
        self.assertEqual(sc.score(1, ((1,), (1,), 0)), (7, 7))
        self.host.plan = [{}, None]
        self.assertIsNone(sc.score(1, ((1,), (1,), 0)))
        self.assertEqual((sc.battles, sc.failures), (4, 1))

    def test_artifact_not_owned_and_play_errors_propagate(self):
        sc = self.scorer()
        with self.assertRaisesRegex(ValueError, "artifact 99 is not owned"):
            sc.play(1, ((1,), (1,), 99), 1)
        with mock.patch.object(lineup, "_play", side_effect=ValueError("stacked squares")):
            with self.assertRaises(ValueError):
                sc.play(1, ((1,), (1,), 0), 1)

    # --- the back-test ---

    def test_no_own_battle_prints_zero_of_zero_and_exits_0(self):
        modes = self.modes
        got, lines = self.run_bt([])
        self.assertEqual(got, (0, 0, 0, {}))
        self.assertEqual(lines, ["scorer: damage equal to the recorded battle: 0 of 0",
                                 "share mapping: starts equal to the recorded start: 0 of 0"])
        with mock.patch.object(modes, "own_battles", return_value=[]), \
                mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(lineup, "need_hotupdate_pack"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(modes.main(["dream-realm", "cap", "--back-test"]), 0)

    def test_equal_and_differing_damage(self):
        got, lines = self.run_bt([self.battle(damage=7), self.battle(damage=8)])
        self.assertEqual(got[:3], (1, 2, 0))
        self.assertEqual(lines[-2], "scorer: damage equal to the recorded battle: 1 of 2")

    def test_no_template_and_no_login_are_counted_by_name(self):
        reads = {5: {"data": None}, 6: None}

        def read(dirs, pool, key, uid, account_from):
            if reads[uid] is None:
                raise self.modes.accounts.registry.AccountError("none")
            return reads[uid]
        got, lines = self.run_bt([self.battle(5), self.battle(6)], reads=read)
        self.assertEqual(got, (0, 0, 0, {"no template": 1, "no login": 1}))
        self.assertIn("not rebuilt: {'no template': 1, 'no login': 1}", lines[-2])

    def test_no_roster_hero_and_no_artifact_level_are_counted_by_name(self):
        got, _ = self.run_bt([self.battle()], team=([1, 9], {1: 1, 9: 2}, {}, [None, None], 50))
        self.assertEqual(got[3], {"no roster hero": 1})
        got, lines = self.run_bt([self.battle()], team=([1, 2], {1: 1, 2: 2}, {}, [None, None], 51))
        self.assertEqual(got[3], {"no artifact level": 1})
        self.assertIn("not rebuilt: {'no artifact level': 1}", lines[-2])

    def test_a_field_with_an_npc(self):
        npc = {"free": (1, 2, 3), "npc": (3,), "npc_squares": (13,), "limits": None}
        self.fields[1] = npc
        got, _ = self.run_bt([self.battle()], team=([1, 3], {1: 1, 3: 2}, {}, [None, None], 0))
        self.assertEqual(got[3], {"NPC hero": 1})   # the NPC unit itself is refused by name
        got, lines = self.run_bt([self.battle()], team=([1, 2], {1: 13, 2: 2}, {}, [None, None], 0))
        self.assertEqual(got[:2], (0, 1))           # a unit on the NPC square is moved: played, counted as differing
        self.assertIn("damage differs", lines[0])
        self.assertEqual(self.played[-1][1][6], (1, 2))

    def test_a_host_failure_is_counted_and_exits_1(self):
        modes = self.modes
        self.host.plan = [None]
        got, lines = self.run_bt([self.battle()])
        self.assertEqual(got[:3], (0, 1, 1))
        self.assertIn("host failures: 1", lines[-2])
        self.host.plan = [None]
        with mock.patch.object(modes, "dream_back_test", return_value=(0, 1, 1, {})), \
                mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(lineup, "need_hotupdate_pack"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""):
            self.assertEqual(modes.main(["dream-realm", "cap", "--back-test"]), 1)

    def test_back_test_with_show_exits_2(self):
        with self.assertRaises(SystemExit) as c, contextlib.redirect_stderr(io.StringIO()) as err:
            self.modes.main(["dream-realm", "cap", "--back-test", "--show"])
        self.assertEqual(c.exception.code, 2)
        self.assertIn("--show and --back-test are exclusive", err.getvalue())


class FakeDreamScorer:
    """`DreamScorer` stand-in for the climb's tests (made-up ids): a team's damage is 1000 times the sum of its hero ids,
    plus 500 with an artifact and the seed modulo 7. Class attributes steer it: `none_heroes` (a team holding one scores
    None), `interrupt_after` (KeyboardInterrupt on that battle)."""
    MODE = 14
    made, none_heroes, interrupt_after, subs = [], (), None, {}

    def __init__(self, state, cfg, group, std, rule, heroes, seeds):
        self.state, self.group, self.std, self.seeds, self.heroes = state, group, std, tuple(seeds), heroes
        self.roster, self.owned = state[2], state[3]
        self.templates = {1: {"subs": FakeDreamScorer.subs, "hero_slots": [1, 2, 3, 4, 5], "field": 1}}
        self.battles = self.failures = 0
        FakeDreamScorer.made.append(self)

    def play(self, field, team, seed):
        if FakeDreamScorer.interrupt_after is not None and self.battles >= FakeDreamScorer.interrupt_after:
            raise KeyboardInterrupt
        self.battles += 1
        if any(h in FakeDreamScorer.none_heroes for h in team[0]):
            self.failures += 1
            return None
        return 1000 * sum(team[0]) + (500 if team[2] else 0) + seed % 7

    def score(self, field, team):
        out = []
        for seed in self.seeds:
            x = self.play(field, team, seed)
            if x is None:
                return None
            out.append(x)
        return tuple(out)


CLIMB_ROUND = ([1, 2], {1: 1, 2: 2}, {}, [None, None], 50)


def _share_store(shares):
    """A `hunt_share_entries` stand-in: {BossID: [entries]} or, with None, no store at all."""
    def read(path, type_, grp):
        if shares is None or grp not in shares:
            raise ValueError("no list")
        return shares[grp]
    return read


def share_entry(heroes, damage=1_000_000, art=50, subs=(), pos=0, npc_unit=None):
    """A stored one-team shared lineup (made-up ids): heroes on squares 1.., then `subs` [(tid, square, superior)]."""
    units = [["hero", h, i + 1, None] for i, h in enumerate(heroes)] + [["sub", t, q, h] for t, q, h in subs]
    if npc_unit:
        units.append(["staticUnit", 99, 13, None])
    return {"pos": pos, "param": 1003, "damage": damage, "std_lv": 501, "units": [[1, units]], "artifacts": [art]}


def run_climb(argv, battle=True, lim=NOLIM, units=None, owned=None, order=None, extra_patches=(), shares=None,
              hired=(), names={"realm": [{"boss": 1003, "unit": 9001}]}, examples_path=None):
    """main(["dream-realm", "cap", ...]) on level 2 of a made-up calendar with the account, the config and the scorer
    made up: (exit code, stdout, stderr). Heroes 1-12 (power 100 times the id), hero 7 the field's NPC (square 13),
    artifacts 50-52, one field."""
    from types import SimpleNamespace as N
    from tools import modes
    panel = _panel(level=2, rewards=(11, 12, 21, 22))
    acc = {"user": N(base=N(enterSeasonTs=T0), heroes=[N(tid=h, gs=100 * h) for h in range(1, 13)]),
           "user_dir": "x/cap", "user_ms": T0 * 1000, "name": None, "uid": 5, "note": "n"}
    fields = {1: {"free": tuple(range(1, 9)), "npc": (7,), "npc_squares": (13,), "limits": lim}}
    bt = (T0 * 1000, N(seed=123), N(rounds=[0]), None) if battle else None
    if hired:   # the real `leave_out_expired_hires` cuts the heroes; the roster then follows the account, as `round_state`
        acc["user"].voidRent = N(heroes=list(hired))
        extra_patches = [mock.patch.object(modes.accounts, "expired_hires", return_value=list(hired)),
                         mock.patch.object(modes.accounts, "ending_hires", return_value=[]),
                         mock.patch.object(modes.accounts, "hire_days", return_value=7),
                         mock.patch.object(modes, "round_state", side_effect=lambda a: (
                             None, {}, {h.tid: b"" for h in a["user"].heroes}, {50: 1, 51: 1, 52: 1})),
                         *extra_patches]
    FakeDreamScorer.made, FakeDreamScorer.none_heroes, FakeDreamScorer.interrupt_after = [], (), None
    FakeDreamScorer.subs = {}
    out, err = io.StringIO(), io.StringIO()

    def need(what, fail):
        if order is not None:
            order.append(("pack", what))

    def pool():
        if order is not None:
            order.append("pool")

    patches = [mock.patch("gamelab.sim.host.available", return_value=True),
               mock.patch("gamelab.sim.host.pool", side_effect=pool),
               mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"),
               mock.patch.object(modes.lineup, "need_hotupdate_pack", need),
               mock.patch.object(modes.codec, "request_key", return_value=b""),
               mock.patch.object(modes, "newest_reply", return_value=(panel, T0 * 1000, "x/cap")),
               mock.patch.object(modes, "default_state", return_value=[]),
               mock.patch.object(modes, "read_dream_config", return_value=(DreamRealmCommand.BOSSES, DreamRealmCommand.STD)),
               mock.patch.object(modes, "read_units", return_value=units or {}),
               mock.patch.object(modes, "team_limits", return_value=lim),
               mock.patch.object(modes, "base_of", return_value=None),
               mock.patch.object(modes.accounts.registry, "load", return_value={}),
               mock.patch.object(modes.accounts, "read_account", return_value=acc),
               mock.patch.object(modes, "default_rule", return_value=2),
               mock.patch.object(modes, "round_state", return_value=(
                   None, {}, {h: b"" for h in range(1, 13)}, owned or {50: 1, 51: 1, 52: 1})),
               mock.patch.object(modes, "hunt_fields", return_value=fields),
               mock.patch.object(modes, "DreamScorer", FakeDreamScorer),
               mock.patch.object(modes, "read_mode_names", return_value=names),
               mock.patch.object(modes, "dream_examples_path",   # never the work folder's real file
                                 return_value=Path(examples_path or "/made-up/no/dream-realm.jsonl")),
               mock.patch.object(modes, "dream_newest_battle", return_value=bt),
               mock.patch.object(modes, "hunt_share_entries", side_effect=_share_store(shares)),
               mock.patch.object(modes, "recorded_team", side_effect=lambda o, k: CLIMB_ROUND),
               mock.patch.object(modes.lineup, "pack_hash", return_value="pk"),
               mock.patch("tools.history.engine_digest", return_value="dg"),
               contextlib.redirect_stderr(err), contextlib.redirect_stdout(out), *extra_patches]
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        try:
            code = modes.main(["dream-realm", "cap", "--date", "2026-12-08", *argv])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class DreamClimbCommand(unittest.TestCase):
    """OPT-53 step 2: `dream-realm --search climb` on the fake scorer and made-up ids (no game data, no battle)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.out = str(Path(self.td.name) / "r.json")

    def go(self, *argv, **kw):
        return run_climb(["--search", "climb", "--seeds", "2", "--out", self.out, *argv], **kw)

    def result(self, path=None):
        import json
        return json.loads(Path(path or self.out).read_text(encoding="utf-8"))

    def battles(self):
        return sum(sc.battles for sc in FakeDreamScorer.made)

    def teams_file(self, doc):
        import json
        p = Path(self.td.name) / "t.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        return str(p)

    def test_enumerate_is_the_default_and_calls_lineup_as_before(self):
        from tools import modes
        calls = []
        for extra in ([], ["--search", "enumerate"]):
            with mock.patch.object(modes, "own_pool", return_value=[1, 2, 3, 4, 5]), \
                    mock.patch.object(modes, "dream_climb", side_effect=AssertionError("climb")), \
                    mock.patch.object(modes.lineup, "main", side_effect=lambda a: calls.append(a) or 0):
                code, _, _ = run_climb([*extra, "--", "--plan"])
            self.assertEqual(code, 0)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[0], ["cap", "--battle", "1003", "--battle-kind", "dream-realm", "--score", "damage",
                                    "--std-level", "501", "--pool", "1,2,3,4,5", "--json", calls[0][calls[0].index("--json") + 1],
                                    "--uid", "5", "--plan"])

    def test_climb_only_option_without_climb_exits_2(self):
        for bad in (["--teams", "x"], ["--bench", "3"], ["--artifacts", "50"], ["--seeds", "2"], ["--seed", "1"],
                    ["--budget", "5"], ["--moves", "swap"], ["--order", "fixed"], ["--validate", "2"], ["--out", "x.json"], ["--examples-file", "x"]):
            self.assertEqual(parse("dream-realm", "cap", *bad), "bad", bad)

    def test_lineup_options_after_dashes_with_climb_exit_2(self):
        self.assertEqual(parse("dream-realm", "cap", "--search", "climb", "--", "--seeds", "3"), "bad")

    def test_no_own_battle_and_no_teams_stops_by_name(self):
        code, _, _ = self.go(battle=False)
        self.assertIn("no own Dream Realm battle", str(code))
        self.assertEqual(self.battles(), 0)

    def test_start_hero_outside_roster_artifact_not_owned_and_limits_stop_by_name(self):
        t = lambda **kw: self.teams_file({"teams": [{"heroes": [1, 2], "artifact": 50, **kw}]})
        code, _, _ = self.go("--teams", t(heroes=[1, 99]))
        self.assertIn("hero 99", str(code))
        self.assertIn("not in the account's roster", str(code))
        code, _, _ = self.go("--teams", t(artifact=99))
        self.assertIn("artifact 99", str(code))
        lim = {**NOLIM, "races": frozenset({2})}
        code, _, _ = self.go("--teams", t(), lim=lim, units={1: (2, 1), 2: (1, 1)})
        self.assertIn("start hero 2 is not allowed by the team limits", str(code))
        self.assertEqual(self.battles(), 0)

    def test_the_pool_leaves_out_an_expired_hire(self):
        # hero 1 is in the own battle, hero 12 the strongest: both expired hires (the fake rewards heavier heroes)
        code, text, _ = self.go("--budget", "200", hired=(1, 12), shares={1003: [share_entry([12, 2])]})
        self.assertEqual(code, 0)
        self.assertIn("2 hired heroes left out", text)
        self.assertIn("hero 1 is a hired hero whose hire has expired: replaced by hero 11", text)
        doc = self.result()
        used = set(doc["bench"]) | {h for k in ("teams", "start") for t in (doc[k] if k == "teams" else doc[k]["teams"])
                                    for h in t["heroes"]}
        self.assertFalse(used & {1, 12})
        self.assertFalse(set(FakeDreamScorer.made[0].heroes) & {1, 12})
        t = self.teams_file({"teams": [{"heroes": [2, 12], "artifact": 50}]})
        code, _, _ = self.go("--teams", t, hired=(12,))
        self.assertIn("hero 12 (field 1) is a hired hero whose hire has expired", str(code))

    def test_start_that_scores_nothing_stops_before_the_search(self):
        code, _, _ = self.go("--budget", "50", extra_patches=[mock.patch.object(FakeDreamScorer, "none_heroes", (1,))])
        self.assertIn("the start scores None on field 1", str(code))

    def test_seed_twice_with_one_value_seeds_zero_and_negative_budget_exit_2(self):
        for bad in (["--seed", "5", "--seed", "5"], ["--seeds", "0"], ["--bench", "-1"], ["--budget", "-1"],
                    ["--seed", "5", "--seeds", "2"], ["--moves", "swap,jump"]):
            self.assertEqual(parse("dream-realm", "cap", "--search", "climb", *bad), "bad", bad)

    def test_bench_0_is_accepted_and_budget_0_plays_the_start_only(self):
        code, text, _ = self.go("--bench", "0")
        self.assertEqual(code, 0)
        doc = self.result()
        self.assertEqual((doc["bench"], doc["stop"], doc["battles"], doc["budget"]), ([], "budget", 0, 0))
        self.assertEqual(self.battles(), 2)                       # the start on 2 seeds
        self.assertEqual(doc["teams"], doc["start"]["teams"])
        self.assertIn("would play", text)

    def test_out_inside_the_repository_exits_2(self):
        from tools import modes
        inside = str(Path(modes.__file__).resolve().parent / "r.json")
        self.assertEqual(parse("dream-realm", "cap", "--search", "climb", "--out", inside), "bad")

    def test_ctrl_c_writes_the_best_so_far_and_exits_130(self):
        code, text, _ = run_climb(["--search", "climb", "--seeds", "1", "--out", self.out, "--budget", "500"],
                                  extra_patches=[mock.patch.object(FakeDreamScorer, "play", _interrupting_play(6))])
        self.assertEqual(code, 130)
        doc = self.result()
        self.assertEqual(doc["stop"], "interrupted")
        self.assertTrue(doc["teams"])

    def test_the_same_input_writes_the_same_bytes(self):
        b = []
        for name in ("a.json", "b.json"):
            path = str(Path(self.td.name) / name)
            code, _, _ = run_climb(["--search", "climb", "--seeds", "2", "--out", path, "--budget", "40"])
            self.assertEqual(code, 0)
            b.append(Path(path).read_bytes())
        self.assertEqual(b[0], b[1])

    def test_the_result_is_a_valid_teams_file_with_digest_and_pack_and_no_timestamp(self):
        from tools import modes
        code, _, _ = self.go("--budget", "40")
        doc = self.result()
        self.assertEqual((doc["engine_digest"], doc["pack_hash"]), ("dg", "pk"))
        self.assertFalse([k for k in doc if "time" in k or "date" in k])
        got = modes.hunt_read_teams(self.out, 1, {h: b"" for h in range(1, 13)}, {50: 1, 51: 1, 52: 1}, [(7,)])
        self.assertEqual(got[0][0], tuple(doc["teams"][0]["heroes"]))
        self.assertGreater(sum(doc["damage"]), sum(doc["start"]["damage"]))   # the fake rewards heavier heroes

    def test_the_pack_is_chosen_before_the_pool_and_a_wrong_pack_is_refused_by_name(self):
        order = []
        self.go("--budget", "0", order=order)
        self.assertEqual(order[:2], [("pack", "dream-realm --search climb"), "pool"])
        order.clear()
        run_climb(["--out", self.out], order=order)           # enumerate does not touch the pack
        self.assertNotIn(("pack", "dream-realm --search climb"), order)
        from tools import modes
        with mock.patch("tools.mode_smoke.use_hotupdate_pack"), \
                mock.patch("gamelab.paths.work_dir", return_value=Path("/x/other")), \
                mock.patch("gamelab.packs.folder", return_value=Path("/x/hot")), \
                mock.patch("tools.capture_coverage.main_work", return_value=Path("/x")):
            with self.assertRaises(SystemExit) as c:
                modes.dream_realm(SimpleNamespace(search="climb"), [])
        self.assertIn("modes: dream-realm --search climb plays only on the hotupdate pack", str(c.exception.code))

    def test_show_stops_before_the_climb(self):
        code, text, _ = self.go("--show")
        self.assertEqual(code, 0)
        self.assertEqual(FakeDreamScorer.made, [])


def _interrupting_play(after):
    """A `FakeDreamScorer.play` that raises KeyboardInterrupt on the call number `after` (counting from 1)."""
    real = FakeDreamScorer.play
    n = [0]

    def play(self, field, team, seed):
        n[0] += 1
        if n[0] == after:
            raise KeyboardInterrupt
        return real(self, field, team, seed)
    return play


def _square_play(self, field, team, seed, real=FakeDreamScorer.play):
    """The fake scorer's damage plus a bonus that depends on the squares, so a square move can be accepted."""
    return real(self, field, team, seed) + sum(i * q for i, q in enumerate(team[1], 1))


def _odd_play(self, field, team, seed, real=FakeDreamScorer.play):
    """The fake scorer with a host failure for a team holding hero 12 and no damage for one holding hero 11."""
    got = real(self, field, team, seed)
    return None if 12 in team[0] else 0 if 11 in team[0] else got


class MoveOrderOption(unittest.TestCase):
    """OPT-53 step 8: `dream-realm --search climb --order fixed|model`, on the fake scorer and made-up ids."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.n = 0

    def go(self, *argv, play=None):
        """(exit code, stdout without the result path, result)"""
        self.n += 1
        path = Path(self.td.name) / f"r{self.n}.json"
        patches = [mock.patch.object(FakeDreamScorer, "play", play)] if play else []
        code, text, _ = run_climb(["--search", "climb", "--seeds", "2", "--out", str(path), *argv], extra_patches=patches)
        text = "\n".join(line for line in text.splitlines() if not line.startswith("result: "))
        self.raw = path.read_bytes()
        return code, text, json.loads(self.raw)

    def test_fixed_is_the_default_and_the_result_gains_order_and_evaluated(self):
        a = self.go("--budget", "60")
        b = self.go("--budget", "60", "--order", "fixed")
        self.assertEqual(a, b)
        code, _, doc = a
        self.assertEqual((code, doc["order"]), (0, {"kind": "fixed"}))
        self.assertEqual(len(doc["evaluated"]) * 2, doc["battles"] + doc["start_battles"])
        self.assertEqual(doc["evaluated"][0], {"field": 1, "team": doc["start"]["teams"][0],
                                               "damage": doc["start"]["damage"]})

    def test_model_reorders_the_moves(self):
        fixed = self.go("--budget", "200")[2]
        code, text, doc = self.go("--budget", "200", "--order", "model")
        self.assertEqual(code, 0)
        self.assertNotEqual(doc["evaluated"], fixed["evaluated"])
        m = doc["order"]
        self.assertGreater(m["passes"], 0)
        self.assertIn(f"model order: {m['passes']} passes ordered by the model, which had seen "
                      f"{m['observed'][0][1]} teams", text)
        self.assertEqual((doc["order"]["kind"], doc["order"]["lam"], doc["order"]["min_obs"]), ("model", 1.0, 8))
        self.assertGreaterEqual(doc["order"]["observed"][0][1], 8)

    def test_order_with_enumerate_or_a_wrong_word_exits_2(self):
        for argv, said in ((["--order", "model"], "--order goes with --search climb"),
                           (["--search", "climb", "--order", "x"], "argument --order: invalid choice")):
            code, _, err = run_climb(argv)
            self.assertEqual(code, 2)
            self.assertIn(said, err)

    def test_model_with_budget_0_plays_the_start_only(self):
        code, _, doc = self.go("--budget", "0", "--order", "model")
        self.assertEqual((code, doc["battles"], doc["stop"]), (0, 0, "budget"))
        self.assertEqual([e["team"] for e in doc["evaluated"]], doc["start"]["teams"])

    def test_model_with_square_moves_accepts_what_fixed_accepts(self):
        a = self.go("--budget", "400", "--moves", "squares", play=_square_play)[2]
        b = self.go("--budget", "400", "--moves", "squares", "--order", "model", play=_square_play)[2]
        self.assertTrue(a["accepted"])
        self.assertEqual((a["accepted"], a["teams"]), (b["accepted"], b["teams"]))

    def test_model_takes_a_host_failure_and_no_damage(self):
        code, _, doc = self.go("--budget", "200", "--order", "model", play=_odd_play)
        self.assertEqual(code, 0)
        damages = [e["damage"] for e in doc["evaluated"]]
        self.assertIn(None, damages)
        self.assertIn([0, 0], damages)

    def test_below_8_scored_teams_the_model_changes_nothing(self):
        _, said, fixed = self.go("--budget", "12")
        self.assertNotIn("model order", said)
        _, text, doc = self.go("--budget", "12", "--order", "model")
        self.assertIn("model order: never became active (fewer than 8 scored teams or no accepted move)", text)
        self.assertLess(doc["order"]["observed"][0][1], 8)
        for key in ("evaluated", "accepted", "teams"):
            self.assertEqual(doc[key], fixed[key], key)

    def test_ctrl_c_with_model_writes_the_best_so_far_and_exits_130(self):
        code, _, doc = self.go("--budget", "500", "--order", "model", play=_interrupting_play(30))
        self.assertEqual((code, doc["stop"], doc["order"]["kind"]), (130, "interrupted", "model"))
        self.assertGreaterEqual(doc["order"]["observed"][0][1], 8)
        self.assertTrue(doc["teams"])

    def test_model_twice_writes_the_same_bytes(self):
        self.go("--budget", "200", "--order", "model")
        first = self.raw
        self.go("--budget", "200", "--order", "model")
        self.assertEqual(self.raw, first)

    def test_the_learned_value(self):
        from tools import modes
        self.assertEqual(modes.dream_value((0, 0)), 0.0)                 # no damage has no log 0
        self.assertAlmostEqual(modes.dream_value((100, 300)), math.log(200))


def ex_row(heroes, board=1, date="2026-12-01", unit=9001, subs=(), art=50, squares=None, picture="made-up.png"):
    """An example row (made-up ids): heroes on squares 1.. (or `squares`), then `subs` [(tid, square, superior)]."""
    units = [["hero", h, q, None] for h, q in zip(heroes, squares or range(1, 9))]
    units += [["sub", t, q, h] for t, q, h in subs]
    return {"mode": "dream-realm", "boss": "Testboss", "boss_units": [unit], "phase": "endless", "date": date,
            "picture": picture, "board": board, "units": units, "artifact": art, "whose": "other"}


def _twin_subs(self, state, cfg, group, std, rule, heroes, seeds, real=FakeDreamScorer.__init__):
    real(self, state, cfg, group, std, rule, heroes, seeds)
    self.templates[1]["subs"] = {3: [{"unitKey": {"subordinate": {"tid": 77}}}]}


class DreamExampleStart(unittest.TestCase):
    """OPT-53 step 10: example rows as climb starts and bench order, on the fake scorer and made-up ids. BossID 1003 is
    boss unit 9001, hero 7 is the field's NPC, heroes 1-12 are owned and the own battle holds heroes 1 and 2."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.n = 0

    def rows_file(self, *rows, raw=None):
        self.n += 1
        p = Path(self.td.name) / f"rows{self.n}.jsonl"
        p.write_text(raw if raw is not None else "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return str(p)

    def go(self, *argv, **kw):
        """(exit code, stdout without the result path, result or None)"""
        self.n += 1
        path = Path(self.td.name) / f"r{self.n}.json"
        code, text, err = run_climb(["--search", "climb", "--seeds", "1", "--out", str(path), *argv], **kw)
        self.err = err
        self.raw = path.read_bytes() if path.exists() else None
        text = "\n".join(line for line in text.splitlines() if not line.startswith("result: "))
        return code, text, json.loads(self.raw) if self.raw else None

    def start(self, doc):
        t = doc["start"]["teams"][0]
        return t["heroes"], t["squares"], t["artifact"]

    def test_no_file_an_empty_file_or_no_row_of_the_boss_changes_nothing(self):
        base = self.go("--budget", "40")
        self.assertEqual(base[0], 0)
        self.assertNotIn("example", base[1])
        self.assertTrue(base[2]["start_from"].startswith("the newest own battle"))
        for f in (self.rows_file(), self.rows_file(ex_row([9, 8], unit=9002))):
            self.assertEqual(self.go("--budget", "40", "--examples-file", f), base)

    def test_the_default_file_is_in_the_main_work_folder_under_the_hot_update_one(self):
        from tools import history, modes
        root = Path(self.td.name).resolve()
        hot = root / "afk-work-hotupdate"                      # no captures: what the climb points GAMELAB_WORK_DIR at
        folder = root / "afk-work" / "learn" / "examples"
        folder.mkdir(parents=True)
        hot.mkdir()
        (folder / "dream-realm.jsonl").write_text(json.dumps(ex_row([9, 8])) + "\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(hot)}), \
                mock.patch.object(history, "main_checkout", return_value=root / "checkout"), \
                mock.patch.object(modes, "read_mode_names", return_value={"realm": [{"boss": 1003, "unit": 9001}]}):
            os.environ.pop("GAMELAB_HISTORY_DIR", None)
            rows = modes.dream_example_rows(SimpleNamespace(), None, 1003, self.fail)
        self.assertEqual([r["board"] for r in rows], [1])

    def test_a_boss_missing_from_the_table_is_said(self):
        from tools import modes
        said = []
        args = SimpleNamespace(examples_file=self.rows_file(ex_row([9, 8])))
        with mock.patch.object(modes, "read_mode_names", return_value={"realm": [{"boss": 1004, "unit": 9001}]}):
            self.assertEqual(modes.dream_example_rows(args, None, 1003, said.append), [])
        self.assertEqual(said, ["the examples are not used: BossID 1003 is not in the boss table"])

    def test_the_default_file_is_read(self):
        doc = self.go(battle=False, examples_path=self.rows_file(ex_row([9, 8])))[2]
        self.assertEqual(self.start(doc)[0], [9, 8])

    def test_a_bad_or_missing_file_stops_by_name_before_the_engine(self):
        bad = self.rows_file(raw="{\n")
        for f, said in ((bad, "line 1: not a line of UTF-8 JSON"), (str(Path(self.td.name) / "none"), "cannot be read")):
            code, _, _ = self.go("--examples-file", f)
            self.assertIn("modes: examples: ", str(code))
            self.assertIn(said, str(code))
            self.assertEqual(FakeDreamScorer.made, [])

    def test_no_own_battle_and_no_shared_list_starts_from_a_row(self):
        code, text, doc = self.go("--examples-file", self.rows_file(ex_row([9, 8], board=3)), battle=False)
        self.assertEqual(code, 0)
        self.assertEqual(self.start(doc), ([9, 8], [1, 2], 50))
        self.assertEqual(doc["start_from"], "example board 3 of 2026-12-01 (endless; owned heroes 2 of 2)")
        self.assertNotIn("the start is the newest own battle", text)

    def test_rows_come_first_by_owned_heroes_then_board_and_the_first_n_are_scored(self):
        f = self.rows_file(ex_row([98, 2], board=1), ex_row([3, 4], board=3), ex_row([5, 6], board=2))
        code, text, doc = self.go("--examples-file", f, "--examples", "2", shares={1003: [share_entry([9, 8])]})
        self.assertEqual(code, 0)
        cands = [line.split(": ", 1)[1] for line in text.splitlines() if line.startswith("start candidate")]
        self.assertEqual(len(cands), 3)                        # the own battle and two rows: no third row, no share
        self.assertTrue(cands[0].startswith("the newest own battle"))
        self.assertTrue(cands[1].startswith("example board 2 of 2026-12-01 (endless; owned heroes 2 of 2): "), cands[1])
        self.assertTrue(cands[2].startswith("example board 3 of "), cands[2])
        self.assertTrue(doc["start_from"].startswith("example board 2 of "))

    def test_shared_lineups_follow_the_rows(self):
        f = self.rows_file(ex_row([3, 4]))
        _, text, _ = self.go("--examples-file", f, shares={1003: [share_entry([9, 8])]})
        self.assertLess(text.index("example board 1"), text.index("shared lineup 1 of 1"))

    def test_a_hero_the_account_lacks_or_the_limits_forbid_is_filled_and_noted(self):
        f = self.rows_file(ex_row([99, 4]))
        _, text, doc = self.go("--examples-file", f, battle=False)
        self.assertIn("example board 1 of 2026-12-01: hero 99 not owned: replaced by hero 12 on square 1", text)
        self.assertEqual(self.start(doc)[0], [12, 4])
        lim = {**NOLIM, "races": frozenset({2})}
        units = {h: (1 if h == 5 else 2, 1) for h in range(1, 13)}       # only hero 5 is outside the allowed race
        _, text, doc = self.go("--examples-file", self.rows_file(ex_row([5, 4])), battle=False, lim=lim, units=units)
        self.assertIn("example board 1 of 2026-12-01: hero 5 not owned: replaced by hero 12 on square 1", text)
        self.assertEqual(self.start(doc)[0], [12, 4])

    def test_a_row_below_the_field_minimum_is_skipped_and_counted(self):
        lim = {**NOLIM, "count": (5, "equal")}
        f = self.rows_file(ex_row([3, 4], board=1), ex_row([3, 4, 5, 6, 8], board=2))
        code, text, doc = self.go("--examples-file", f, battle=False, lim=lim)
        self.assertEqual(code, 0)
        self.assertIn("examples skipped (they do not map on the roster): 1", text)
        self.assertNotIn("shared lineups skipped", text)
        self.assertTrue(doc["start_from"].startswith("example board 2 "))

    def test_a_twin_keeps_its_square_and_goes_with_its_hero(self):
        patches = [mock.patch.object(FakeDreamScorer, "__init__", _twin_subs)]
        f = self.rows_file(ex_row([3, 4], subs=[(77, 5, 3)]))
        doc = self.go("--examples-file", f, battle=False, extra_patches=patches)[2]
        self.assertEqual(self.start(doc)[:2], ([3, 4], [1, 2, 5]))
        f = self.rows_file(ex_row([99, 4], subs=[(77, 5, 99)]))          # hero 99 is replaced by hero 12
        doc = self.go("--examples-file", f, battle=False, extra_patches=patches)[2]
        self.assertEqual(self.start(doc)[:2], ([12, 4], [1, 2]))

    def test_the_npc_is_not_taken_and_an_artifact_not_owned_is_none(self):
        f = self.rows_file(ex_row([7, 4], squares=[13, 2], art=99))
        _, text, doc = self.go("--examples-file", f, battle=False)
        heroes, squares, art = self.start(doc)
        self.assertEqual((heroes, art), ([12, 4], 0))
        self.assertNotIn(13, squares)
        self.assertIn("hero 7 is the field's NPC", text)
        self.assertIn("artifact not owned: none", text)

    def test_another_boss_unit_and_an_older_date_are_never_used(self):
        f = self.rows_file(ex_row([9, 8], board=1, unit=9002, date="2026-12-05"),
                           ex_row([6, 5], board=2, date="2026-11-01"), ex_row([3, 4], board=3))
        _, text, doc = self.go("--examples-file", f, battle=False)
        self.assertEqual(self.start(doc)[0], [3, 4])
        self.assertNotIn("example board 1 ", text)
        self.assertNotIn("example board 2 ", text)

    def test_the_bench_is_the_rows_heroes_by_boards_then_power_then_hunt_bench(self):
        f = self.rows_file(ex_row([3, 4, 1, 7], board=1), ex_row([3, 5, 99], board=2))
        code, text, doc = self.go("--examples-file", f, "--examples", "0", "--bench", "4")
        self.assertEqual(code, 0)
        self.assertNotIn("start candidate", text)              # no row is scored
        self.assertEqual(doc["bench"], [3, 5, 4, 12])          # 1 is in the start, 7 the NPC, 99 not owned
        self.assertIn("bench: 3 of 4 heroes from the examples", text)
        self.assertLessEqual(set(doc["bench"]), set(FakeDreamScorer.made[0].heroes))
        doc = self.go("--examples-file", f, "--examples", "0", "--bench", "2")[2]
        self.assertEqual(doc["bench"], [3, 5])
        doc = self.go("--examples-file", f, "--examples", "0", "--bench", "0")[2]
        self.assertEqual(doc["bench"], [])

    def test_a_weak_bench_hero_of_the_rows_is_in_the_scorer(self):
        doc = self.go("--examples-file", self.rows_file(ex_row([3, 4])), "--examples", "0", "--bench", "2",
                      "--budget", "20")[2]
        self.assertLessEqual({3, 4}, set(FakeDreamScorer.made[0].heroes))
        self.assertEqual(doc["stop"], "budget")

    def test_teams_file_and_share_are_unchanged_and_examples_file_with_them_exits_2(self):
        rows = self.rows_file(ex_row([9, 8]))
        t = Path(self.td.name) / "t.json"
        t.write_text(json.dumps({"teams": [{"heroes": [1, 2], "artifact": 50}]}), encoding="utf-8")
        for teams in (str(t), "share:1"):
            kw = {"shares": {1003: [share_entry([3, 4])]}}
            a = self.go("--teams", teams, "--budget", "20", **kw)
            b = self.go("--teams", teams, "--budget", "20", examples_path=rows, **kw)
            self.assertEqual(a[0], 0)
            self.assertEqual(a, b)
            code, _, _ = self.go("--teams", teams, "--examples-file", rows, **kw)
            self.assertEqual(code, 2)
            self.assertIn("--examples-file goes with --teams examples", self.err)

    def test_without_the_mode_names_a_line_says_so_and_the_climb_goes_on(self):
        base = self.go("--budget", "40")
        got = self.go("--budget", "40", "--examples-file", self.rows_file(ex_row([9, 8])), names=None)
        self.assertIn("the examples are not used", got[1])
        self.assertEqual(got[2], base[2])

    def test_two_runs_write_the_same_bytes(self):
        f = self.rows_file(ex_row([3, 4]), ex_row([5, 6], board=2))
        self.go("--examples-file", f, "--budget", "40")
        first = self.raw
        self.go("--examples-file", f, "--budget", "40")
        self.assertEqual(self.raw, first)

    def test_show_lists_five_rows_then_the_shared_lineups(self):
        f = self.rows_file(*[ex_row([3, 4], board=b) for b in range(1, 7)])
        code, text, _ = self.go("--examples-file", f, "--show", shares={1003: [share_entry([9, 8])]})
        self.assertEqual((code, FakeDreamScorer.made), (0, []))
        self.assertIn("  example board 5 of 2026-12-01 (endless; owned heroes 2 of 2)", text)
        self.assertNotIn("example board 6", text)
        self.assertLess(text.index("example board 5"), text.index("share 1: "))


class DreamShareStart(unittest.TestCase):
    """OPT-53 step 3: shared lineups as the Dream Realm start, on the fake scorer, fake store and made-up ids. The group's
    levels are BossIDs 1001-1003 and the level played is 1003; hero 7 is the field's NPC, heroes 1-12 are owned."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.out = str(Path(self.td.name) / "r.json")

    def go(self, *argv, **kw):
        return run_climb(["--search", "climb", "--seeds", "2", "--out", self.out, *argv], **kw)

    def result(self):
        import json
        return json.loads(Path(self.out).read_text(encoding="utf-8"))

    def battles(self):
        return sum(sc.battles for sc in FakeDreamScorer.made)

    def store(self):
        return {1003: [share_entry([1, 2, 3], 10, pos=0), share_entry([4, 5, 6], 20, pos=1)],
                1002: [share_entry([8, 9, 10], 900, pos=0)], 1001: [share_entry([10, 11, 12], 500, pos=0)]}

    def test_this_level_first_then_the_other_levels_by_damage(self):
        code, text, _ = self.go("--teams", "share:3", "--show", shares=self.store())
        self.assertEqual(code, 0)
        self.assertIn("start: shared lineup 3 of 4 listed (level 2, damage 900, owned heroes 3 of 3)", text)
        self.assertEqual([ln for ln in text.splitlines() if ln.startswith("  share ")],
                         ["  share 1: level 3, damage 10, owned heroes 3 of 3",
                          "  share 2: level 3, damage 20, owned heroes 3 of 3",
                          "  share 3: level 2, damage 900, owned heroes 3 of 3",
                          "  share 4: level 1, damage 500, owned heroes 3 of 3"])
        self.assertEqual(FakeDreamScorer.made, [])

    def test_show_lists_at_most_five_entries(self):
        many = {1003: [share_entry([1, 2, 3], 100 + i, pos=i) for i in range(7)]}
        code, text, _ = self.go("--show", shares=many)
        self.assertEqual(sum(1 for ln in text.splitlines() if ln.startswith("  share ")), 5)

    def test_k_zero_and_not_a_number_exit_2_and_above_the_list_stops_by_name(self):
        for bad in ("share:0", "share:x", "share:"):
            self.assertEqual(parse("dream-realm", "cap", "--search", "climb", "--teams", bad), "bad", bad)
        code, _, _ = self.go("--teams", "share:5", shares=self.store())
        self.assertIn("the list holds 4 entries", str(code))

    def test_no_store_share_k_stops_by_name_and_examples_falls_back_to_the_own_battle(self):
        code, _, _ = self.go("--teams", "share:1", shares=None)
        self.assertIn("no shared lineup list", str(code))
        code, text, _ = self.go("--budget", "0", shares=None)
        self.assertEqual(code, 0)
        self.assertIn("no shared lineup list in the history store: the start is the newest own battle", text)
        self.assertEqual(self.result()["teams"][0]["heroes"], [1, 2])

    def test_examples_score_the_own_team_and_the_first_n_entries_and_start_from_the_best(self):
        code, text, _ = self.go("--examples", "2", "--budget", "0", shares=self.store())
        self.assertEqual(code, 0)
        self.assertEqual(text.count("start candidate "), 3)                 # the own battle and 2 entries
        self.assertEqual(self.battles(), 3 * 2)                              # each on 2 seeds, counted
        self.assertIn("start: candidate 3 (6 battles played to choose it)", text)
        doc = self.result()
        self.assertEqual(doc["teams"][0]["heroes"], [4, 5, 6])               # the heaviest of the three
        self.assertEqual(doc["battles"], 0)

    def test_examples_default_is_three_and_zero_means_the_own_battle_only(self):
        _, text, _ = self.go("--budget", "0", shares=self.store())
        self.assertEqual(text.count("start candidate "), 4)                 # own + the 3 listed this-level-first
        _, text, _ = self.go("--examples", "0", "--budget", "0", shares=self.store())
        self.assertEqual(text.count("start candidate "), 0)
        self.assertEqual(self.result()["teams"][0]["heroes"], [1, 2])

    def test_no_own_battle_with_a_list_starts_from_the_entries_and_with_no_list_stops_by_name(self):
        code, text, _ = self.go("--budget", "0", battle=False, shares=self.store())
        self.assertEqual(code, 0)
        self.assertEqual(text.count("start candidate "), 3)
        code, _, _ = self.go("--budget", "0", battle=False, shares=None)
        self.assertIn("no own Dream Realm battle in the folders and no shared list", str(code))

    def test_a_hero_not_owned_or_forbidden_by_the_limits_is_filled_and_noted(self):
        lim = {**NOLIM, "races": frozenset({2})}
        units = {h: ((2 if h != 3 else 1), 1) for h in range(1, 13)}        # hero 3 is of a race the limit forbids
        shares = {1003: [share_entry([1, 50, 3], 10)]}                       # hero 50 is not on the roster
        code, text, _ = self.go("--teams", "share:1", "--budget", "0", lim=lim, units=units, shares=shares)
        self.assertEqual(code, 0)
        self.assertIn("hero 50 not owned: replaced by hero", text)
        self.assertIn("hero 3 not owned: replaced by hero", text)
        heroes = self.result()["teams"][0]["heroes"]
        self.assertNotIn(50, heroes)
        self.assertNotIn(3, heroes)
        self.assertEqual(len(heroes), 3)

    def test_an_entry_shorter_than_the_minimum_is_skipped_and_counted(self):
        lim = {**NOLIM, "count": (3, "equal")}
        shares = {1003: [share_entry([1, 2], 10), share_entry([4, 5, 6], 20), share_entry([8], 30, pos=2)]}
        code, text, _ = self.go("--budget", "0", lim=lim, shares=shares)
        self.assertEqual(code, 0)
        self.assertIn("shared lineups skipped (they do not map on the roster): 2", text)
        code, _, _ = self.go("--teams", "share:1", lim=lim, shares=shares)
        self.assertIn("holds 2 heroes after the fill, the field needs 3", str(code))

    def test_a_unit_on_the_npc_square_is_not_taken_and_an_artifact_not_owned_becomes_none(self):
        shares = {1003: [share_entry([1, 2, 3], 10, art=99, npc_unit=True)]}
        code, text, _ = self.go("--teams", "share:1", "--budget", "0", shares=shares)
        self.assertEqual(code, 0)
        self.assertIn("unit on square 13 is the field's NPC: not taken", text)
        self.assertIn("artifact not owned: none", text)
        self.assertEqual(self.result()["teams"][0]["artifact"], 0)

    def test_examples_goes_only_with_teams_examples(self):
        self.assertEqual(parse("dream-realm", "cap", "--search", "climb", "--teams", "f.json", "--examples", "2"), "bad")
        self.assertEqual(parse("dream-realm", "cap", "--search", "climb", "--examples", "-1"), "bad")
        self.assertEqual(parse("dream-realm", "cap", "--examples", "2"), "bad")


def _without_template(user_ms):
    """A patch that runs the real `round_state` on the helper's made-up account with its template taken away (a login
    and no own `stage.startBattleRound`). `user_ms` 0 and 5 reach the two branches of `play_account`'s default mode."""
    from tools import modes
    real = modes.round_state
    return mock.patch.object(modes, "round_state", lambda acc: real(
        {**acc, "user_ms": user_ms, "up": None, "data": None, "template_ms": None, "note": "account acct1"}))


class BestTeam(unittest.TestCase):
    """OPT-65 step 1.4: `best_team` reads a saved stage by `search_key.row_key`; what it returns is unchanged."""

    @staticmethod
    def row(team, wins, damage, ms=None):
        return {"team": team, "wins": wins, "seeds": 3, "damage": damage, **({} if ms is None else {"ms": ms})}

    def test_a_file_without_ms_gives_wins_then_damage_as_before(self):
        from tools import modes
        r = self.row
        stage = {"ranking": [r([1], 2, 999), r([2], 3, 10), r([3], 3, 40)], "placed": [r([4], 3, 40), r([5], 3, 30)]}
        old = max(stage["ranking"] + stage["placed"], key=lambda x: (x["wins"], x["damage"]))
        self.assertEqual(modes.best_team(stage), (old["team"], old["wins"], old["damage"]))
        self.assertEqual(modes.best_team(stage), ([3], 3, 40))  # a tie keeps the first: the ranking's before the placed
        self.assertEqual(modes.best_team({"ranking": [r([1], 0, 5)], "placed": []}), ([1], 0, 5))

    def test_a_timed_file_gives_the_faster_team_at_equal_wins(self):
        from tools import modes
        r = self.row
        stage = {"ranking": [r([1], 3, 900, 240000), r([2], 3, 100, 120000), r([6], 2, 9999, 1000)],
                 "placed": [r([1], 3, 50, 90000), r([2], 3, 60, 90000)]}
        self.assertEqual(modes.best_team(stage), ([2], 3, 60))  # the fastest; of two as fast, the one with more damage
        self.assertEqual(len(modes.best_team(stage)), 3)        # (team, wins, damage): the time is not returned

    def test_an_empty_stage_raises_as_before(self):
        from tools import modes
        with self.assertRaises(ValueError):
            modes.best_team({"ranking": [], "placed": []})


class NoTemplateCommands(unittest.TestCase):
    """OPT-65 step 1.2: the three callers of `round_state` that do not check for a template first stop with the
    named line and exit 1 (the code `tools.lineup` gives), instead of an AttributeError's traceback."""

    LINE = "modes: no stage.startBattleRound of account acct1 in the captures\n"

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.folder = Path(self.td.name) / "modes"

    def patches(self, user_ms):
        from tools import modes
        return [_without_template(user_ms), mock.patch.object(modes, "results_folder", return_value=self.folder)]

    def stopped(self, got):
        code, _, err = got
        self.assertEqual(code, 1)
        self.assertEqual(err, self.LINE)  # the named line alone: no traceback, no uid
        self.assertEqual(list(Path(self.td.name).iterdir()), [])  # the results folder is not even made

    def test_dream_hunt(self):
        for user_ms in (0, 5):
            for argv in ((), ("--show",)):
                with self.subTest(user_ms=user_ms, argv=argv):
                    self.stopped(run_hunt(["--date", "2026-12-18", "--seeds", "2", *argv],
                                          extra_patches=self.patches(user_ms)))
                    self.assertEqual(FakeSearchScorer.made, [])

    def test_dream_realm_show_of_the_climb(self):
        for user_ms in (0, 5):
            with self.subTest(user_ms=user_ms):
                self.stopped(run_climb(["--search", "climb", "--show"], extra_patches=self.patches(user_ms)))
        # `--show` of the enumerating search builds no team: it never asked for the template, and still does not
        code, _, err = run_climb(["--show"], extra_patches=self.patches(5))
        self.assertEqual((code, err), (0, ""))

    def test_dream_realm_climb(self):
        for user_ms in (0, 5):
            with self.subTest(user_ms=user_ms):
                self.stopped(run_climb(["--search", "climb", "--seeds", "2"], extra_patches=self.patches(user_ms)))
                self.assertEqual(FakeDreamScorer.made, [])

    def test_refuse_exits_1_with_the_line_and_keeps_its_other_two_exits(self):
        from tools import modes
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as c:
            modes.refuse(lineup.NoTemplate("no stage.startBattleRound of account acct1 in the captures"))
        self.assertEqual((c.exception.code, err.getvalue()), (1, self.LINE))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as c:
            modes.refuse(modes.accounts.registry.AccountError("x"))
        self.assertEqual(c.exception.code, 2)
        with self.assertRaises(SystemExit) as c:
            modes.refuse(ValueError("x"))
        self.assertEqual(c.exception.code, "x")

    def test_check_still_counts_a_login_without_a_template_itself(self):
        from tools import modes
        battle = (0, "s", 1, Path("p"), SimpleNamespace(mode=14, groupID=1), SimpleNamespace(result=1, damage=2))
        with mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=mock.MagicMock()), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch.object(modes.codec, "request_key", return_value=b""), \
                mock.patch("google.protobuf.message_factory.GetMessageClass"), \
                mock.patch.object(modes, "own_battles", return_value=[battle]), \
                mock.patch.object(modes.accounts, "read_account", return_value={"data": None}), \
                mock.patch.object(modes.lineup, "play_account") as play, \
                contextlib.redirect_stdout(io.StringIO()):
            total = modes.check(["cap"])
        self.assertEqual(total[14]["no template"], 1)
        play.assert_not_called()
