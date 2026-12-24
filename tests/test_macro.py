"""gamelab.macro (ENV-4 part 3, steps 13, 17 and 19): every loader rule at its limits and one beyond, and every stop of
the engine, with a fake screen, device, stream and clock that record each look, count, guard call, sleep, tap and
swipe in one list. `play` checks after every run that the call before each tap and each swipe is a look. Synthetic
only: the screens and signals here are invented names, and no image, device or capture is read."""
import json
import os
import tempfile
import unittest

from gamelab import macro
from gamelab.macro import (BUDGET, DATA, DEVICE, OK, PURCHASE, SCREEN, DeviceError, Halt, Limits, RouteError,
                           StreamError)

SCREENS = ("list", "card", "main", "ended", "shop", "empty")


def base():
    """A route with a seek, a "match" tap, the spending tap, a wait and a closing tap, as a dict."""
    return {
        "route": "r", "mode": 94, "size": [100, 200], "start": "nav:some_screen",
        "forbidden": ["shop"], "halt": ["empty"], "again": "go",
        "screen": {name: {"any": ["own/" + name]} for name in SCREENS},
        "step": [
            {"id": "find", "expect": ["card"], "scroll": [50, 150, 50, 50, 500], "on": ["list"], "repeat": 3},
            {"id": "open", "expect": ["card"], "tap": "match", "then": ["main"], "reply": "panel"},
            {"id": "go", "expect": ["main"], "tap": [10, 20], "reply": "battle", "spends": True},
            {"id": "ended", "expect": ["ended"], "timeout": 30},
            {"id": "close", "expect": ["ended"], "tap": [5, 6], "then": ["main"]},
        ],
    }


def no_spend():
    """The base route without its spending step and without `again`."""
    data = base()
    del data["again"]
    data["step"] = [step for step in data["step"] if step["id"] in ("find", "open")]
    return data


def toml(data):
    """TOML text of a route dict (tomllib has no writer)."""
    def value(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, str):
            return json.dumps(v)
        if isinstance(v, list):
            return "[" + ", ".join(value(item) for item in v) + "]"
        return repr(v)

    def rows(table):
        return [f"{key} = {value(v)}" for key, v in table.items()]

    screens = data.get("screen")
    steps = data.get("step")
    lines = rows({key: v for key, v in data.items() if key not in ("screen", "step")})
    if not isinstance(screens, dict):
        lines += rows({"screen": screens} if "screen" in data else {})
        screens = {}
    if not isinstance(steps, list) or not steps or not all(isinstance(step, dict) for step in steps):
        lines += rows({"step": steps} if "step" in data else {})
        steps = []
    lines += [f"screen.{name} = {value(v)}" for name, v in screens.items() if not isinstance(v, dict)]
    for name, table in screens.items():
        if isinstance(table, dict):
            lines += [f"[screen.{name}]"] + rows(table)
    for table in steps:
        lines += ["[[step]]"] + rows(table)
    return "\n".join(lines) + "\n"


def step_of(data, step_id):
    return next(step for step in data["step"] if step["id"] == step_id)


class LoaderCase(unittest.TestCase):
    def load(self, change=None, start=base):
        data = start()
        if change is not None:
            change(data)
        return macro.loads(toml(data), "r")

    def refused(self, change, *words, start=base):
        """The changed route is a RouteError whose message holds every one of `words` (the step or key)."""
        with self.assertRaises(RouteError) as caught:
            self.load(change, start)
        self.assertNotIn("not TOML", str(caught.exception))   # refused by the rule, not by this file's writer
        for word in words:
            self.assertIn(word, str(caught.exception))

    def set_step(self, step_id, **keys):
        def change(data):
            step_of(data, step_id).update(keys)
        return change

    def drop_step_key(self, step_id, key):
        def change(data):
            del step_of(data, step_id)[key]
        return change

    def set_screen(self, name, **keys):
        def change(data):
            data["screen"][name].update(keys)
        return change

    def set_top(self, **keys):
        def change(data):
            data.update(keys)
        return change

    def drop_top(self, key):
        def change(data):
            del data[key]
        return change


class LoaderTests(LoaderCase):
    def test_the_base_route_loads_with_its_defaults(self):
        route = self.load()
        self.assertEqual((route.name, route.mode, route.size, route.start), ("r", 94, (100, 200), "nav:some_screen"))
        self.assertEqual((route.forbidden, route.halt, route.again), (("shop",), ("empty",), "go"))
        self.assertEqual([screen.name for screen in route.screens], list(SCREENS))
        self.assertEqual(route.screens[0], macro.Screen("list", ("own/list",), 0.9, None))
        self.assertEqual([(step.id, step.kind) for step in route.steps],
                         [("find", "seek"), ("open", "tap"), ("go", "tap"), ("ended", "wait"), ("close", "tap")])
        find, opened, go, ended, close = route.steps
        self.assertEqual((find.scroll, find.on, find.repeat, find.timeout),
                         ((50, 150, 50, 50, 500), ("list",), 3, 10.0))
        self.assertEqual((opened.tap, opened.then, opened.reply, opened.spends), ("match", ("main",), "panel", False))
        self.assertEqual((opened.settle, opened.then_timeout, opened.reply_timeout), (1.0, 10.0, 20.0))
        self.assertEqual((go.tap, go.then, go.reply, go.spends), ((10, 20), (), "battle", True))
        self.assertEqual((ended.timeout, ended.tap, ended.scroll), (30.0, None, None))
        self.assertEqual(close.tap, (5, 6))

    def test_route_and_its_parts_are_frozen(self):
        route = self.load()
        for thing in (route, route.screens[0], route.steps[0], Limits(), macro.Result(0, "", "", 0, 0)):
            with self.assertRaises(AttributeError):
                thing.name = "x"

    def test_unknown_top_level_key(self):
        self.refused(self.set_top(speed=2), "top-level", "speed")

    def test_needed_top_level_keys(self):
        for key in ("route", "mode", "size", "forbidden", "screen", "step"):
            with self.subTest(key=key):
                self.refused(self.drop_top(key), repr(key), "missing")

    def test_start_halt_and_again_are_optional(self):
        def change(data):
            del data["start"], data["halt"]
        route = self.load(change, no_spend)
        self.assertEqual((route.start, route.halt, route.again), ("", (), ""))

    def test_route_is_the_name_given(self):
        self.refused(self.set_top(route="other"), "'route'", "other")
        with self.assertRaises(RouteError):
            macro.loads(toml(base()), "another-name")

    def test_load_takes_the_name_from_the_file_stem(self):
        with tempfile.TemporaryDirectory() as folder:
            good = os.path.join(folder, "r.toml")
            with open(good, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(toml(base()))
            self.assertEqual(macro.load(good), self.load())
            other = os.path.join(folder, "s.toml")
            with open(other, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(toml(base()))
            with self.assertRaises(RouteError) as caught:
                macro.load(other)
            self.assertIn("'route'", str(caught.exception))

    def test_a_file_that_is_not_toml(self):
        with self.assertRaises(RouteError) as caught:
            macro.loads("route = \n[[step", "r")
        self.assertIn("not TOML", str(caught.exception))
        with tempfile.TemporaryDirectory() as folder:
            for body in (b"{\"route\": \"r\"}", b"route = \"r\"\nmode = \xff\xfe"):
                path = os.path.join(folder, "r.toml")
                with open(path, "wb") as handle:
                    handle.write(body)
                with self.assertRaises(RouteError) as caught:
                    macro.load(path)
                self.assertIn("not TOML", str(caught.exception))

    def test_mode_is_a_whole_number(self):
        self.assertEqual(self.load(self.set_top(mode=7)).mode, 7)
        for bad in (9.5, "94", True):
            with self.subTest(mode=bad):
                self.refused(self.set_top(mode=bad), "'mode'")

    def test_size_is_two_whole_numbers_above_zero(self):
        def tiny(data):
            data["size"] = [1, 1]
            data["step"] = [{"id": "open", "expect": ["card"], "tap": [0, 0], "then": ["main"]}]
            del data["again"]
        self.assertEqual(self.load(tiny).size, (1, 1))
        for bad in ([0, 200], [100, 0], [100], [100, 200, 3], [100.0, 200], [-100, 200], "100x200", [True, 200]):
            with self.subTest(size=bad):
                self.refused(self.set_top(size=bad), "'size'")

    def test_start_is_empty_or_nav_and_a_word(self):
        for good in ("", "nav:a", "nav:battle_modes_screen"):
            self.assertEqual(self.load(self.set_top(start=good)).start, good)
        for bad in ("nav:", "nav:Home", "nav:a1", "nav:a b", "go:home", "home", "nav:a\n", 5):
            with self.subTest(start=bad):
                self.refused(self.set_top(start=bad), "'start'")

    def test_screen_names(self):
        def rename(new):
            def change(data):
                data["screen"][new] = data["screen"].pop("list")
                step_of(data, "find")["on"] = [new]
            return change
        for good in ("a", "a1_b"):
            self.assertIn(good, [screen.name for screen in self.load(rename(good)).screens])
        for bad in ("A", "1a", "_a", "a-b"):
            with self.subTest(name=bad):
                self.refused(rename(bad), "screen", repr(bad))

    def test_a_screen_needs_templates(self):
        self.refused(self.set_screen("card", any=[]), "screen 'card'", "any")
        self.refused(self.set_screen("card", any="own/card"), "screen 'card'", "any")
        self.refused(lambda data: data["screen"]["card"].pop("any"), "screen 'card'", "any")

    def test_template_names(self):
        for good in ("a", "a/b_1/c", "0"):
            self.assertEqual(self.load(self.set_screen("card", any=["own/card", good])).screens[1].any,
                             ("own/card", good))
        for bad in ("A", "a/", "/a", "a//b", "a.png", "a b", "../a", "", 5):
            with self.subTest(template=bad):
                self.refused(self.set_screen("card", any=["own/card", bad]), "screen 'card'", "template")

    def test_threshold_limits(self):
        for good in (0.5, 1.0, 1, 0.75):
            self.assertEqual(self.load(self.set_screen("card", threshold=good)).screens[1].threshold, good)
        for bad in (0.49, 1.01, 0, 2, "0.9"):
            with self.subTest(threshold=bad):
                self.refused(self.set_screen("card", threshold=bad), "screen 'card'", "threshold")

    def test_region_limits(self):
        for good in ([0, 0, 1, 1], [0.0, 0.1, 1.0, 0.9], [0.25, 0.5, 0.26, 0.51]):
            self.assertEqual(self.load(self.set_screen("card", region=good)).screens[1].region, tuple(good))
        for bad in ([0.5, 0, 0.5, 1], [0.6, 0, 0.5, 1], [0, 0.5, 1, 0.5], [0, 0.6, 1, 0.5], [-0.1, 0, 1, 1],
                    [0, -0.1, 1, 1], [0, 0, 1.1, 1], [0, 0, 1, 1.1], [0, 0, 1], [0, 0, 1, 1, 1], "all",
                    [0, 0, "1", 1]):
            with self.subTest(region=bad):
                self.refused(self.set_screen("card", region=bad), "screen 'card'", "region")

    def test_a_screen_takes_no_other_key(self):
        self.refused(self.set_screen("card", colour="red"), "screen 'card'", "colour")

    def test_screen_and_step_must_be_tables(self):
        self.refused(self.set_top(screen=5), "'screen'")
        self.refused(lambda data: data["screen"].update(card=5), "screen 'card'")
        self.refused(self.set_top(step=5), "'step'")
        self.refused(self.set_top(step=[5]), "step 1")

    def test_an_empty_step_list(self):
        self.refused(self.set_top(step=[], again=""), "'step'", "empty")

    def test_a_duplicate_id(self):
        self.refused(self.set_step("close", id="open"), "step 'open'", "twice")

    def test_step_ids(self):
        self.assertEqual(self.load(self.set_step("close", id="c1_x")).steps[4].id, "c1_x")
        for bad in ("Close", "1c", "_c", "c-d", "", 5):
            with self.subTest(id=bad):
                self.refused(self.set_step("close", id=bad), "step 5", "id")
        self.refused(self.drop_step_key("close", "id"), "step 5", "id")

    def test_expect_is_a_non_empty_list_of_known_screens(self):
        self.refused(self.drop_step_key("ended", "expect"), "step 'ended'", "expect")
        self.refused(self.set_step("ended", expect=[]), "step 'ended'", "expect")
        self.refused(self.set_step("ended", expect="ended"), "step 'ended'", "expect")

    def test_a_screen_named_in_a_step_but_not_defined(self):
        self.refused(self.set_step("ended", expect=["ended", "nowhere"]), "step 'ended'", "expect", "nowhere")
        self.refused(self.set_step("open", then=["nowhere"]), "step 'open'", "then", "nowhere")
        self.refused(self.set_step("find", on=["nowhere"]), "step 'find'", "on", "nowhere")

    def test_a_step_takes_no_unknown_key(self):
        self.refused(self.set_step("open", back=True), "step 'open'", "back")
        self.refused(self.set_step("open", taps=2), "step 'open'", "taps")

    def test_true_or_false_where_a_number_is_wanted(self):
        self.refused(self.set_top(mode=True), "'mode'")
        self.refused(self.set_top(size=[True, True]), "'size'")
        self.refused(self.set_screen("card", threshold=True), "screen 'card'", "threshold")
        self.refused(self.set_screen("card", region=[False, False, True, True]), "screen 'card'", "region")
        self.refused(self.set_step("open", tap=[True, True]), "step 'open'", "tap")
        self.refused(self.set_step("find", scroll=[True, 150, 50, 50, 500]), "step 'find'", "scroll")
        self.refused(self.set_step("find", repeat=True), "step 'find'", "repeat")
        for key in ("timeout", "then_timeout", "reply_timeout", "settle"):
            with self.subTest(key=key):
                self.refused(self.set_step("open", **{key: True}), "step 'open'", key)

    def test_tap_is_match_or_a_point_inside_the_size(self):
        self.assertEqual(self.load(self.set_step("close", tap="match")).steps[4].tap, "match")
        for good in ([0, 0], [99, 199], [0, 199], [99, 0]):
            self.assertEqual(self.load(self.set_step("close", tap=good)).steps[4].tap, tuple(good))
        for bad in ([100, 0], [0, 200], [-1, 0], [0, -1], [1.5, 2], [1], [1, 2, 3], "centre", "", 5):
            with self.subTest(tap=bad):
                self.refused(self.set_step("close", tap=bad), "step 'close'", "tap")

    def test_a_blind_tap_is_refused(self):
        self.refused(self.drop_step_key("close", "then"), "step 'close'", "blind")
        self.assertEqual(self.load(self.set_step("close", reply="panel")).steps[4].reply, "panel")  # then and reply

        def reply_only(data):
            step = step_of(data, "close")
            del step["then"]
            step["reply"] = "panel"
        self.assertEqual(self.load(reply_only).steps[4].then, ())

    def test_then_is_a_non_empty_list_of_known_screens(self):
        self.refused(self.set_step("open", then=[]), "step 'open'", "then")
        self.refused(self.set_step("open", then="main"), "step 'open'", "then")
        self.assertEqual(self.load(self.set_step("open", then=["main", "ended"])).steps[1].then, ("main", "ended"))

    def test_then_names_no_screen_of_the_steps_own_expect_or_need(self):
        self.refused(self.set_step("open", then=["main", "card"]), "step 'open'", "then", "'card'", "expect")

        def of_need(data):
            step_of(data, "open").update(need=["ended"], then=["main", "ended"])
        self.refused(of_need, "step 'open'", "then", "'ended'", "need")
        # a screen of another step's expect: `main` is what `go` waits for
        self.assertEqual(self.load(self.set_step("open", then=["main"])).steps[1].then, ("main",))

    def test_reply_is_a_word(self):
        for good in ("panel", "a_b", "_"):
            self.assertEqual(self.load(self.set_step("open", reply=good)).steps[1].reply, good)
        for bad in ("Panel", "p1", "", "a b", "a-b", "panel\n", 5, ["panel"]):
            with self.subTest(reply=bad):
                self.refused(self.set_step("open", reply=bad), "step 'open'", "reply")

    def test_spends_needs_tap_and_reply(self):
        self.refused(self.set_step("ended", spends=True), "step 'ended'", "spends")           # no tap
        self.refused(self.set_step("find", spends=True), "step 'find'", "spends")             # a seek
        self.refused(self.drop_step_key("go", "reply"), "step 'go'")                           # no reply, no then
        self.refused(lambda data: (step_of(data, "go").pop("reply"), step_of(data, "go").update(then=["ended"])),
                     "step 'go'", "spends", "reply")
        self.refused(self.set_step("go", spends=1), "step 'go'", "spends")
        self.assertFalse(self.load(self.set_step("close", spends=False)).steps[4].spends)

    def test_scroll_is_five_whole_numbers(self):
        for bad in ([50, 150, 50, 50], [50, 150, 50, 50, 500, 1], [50.5, 150, 50, 50, 500], "up",
                    [50, 150, 50, 50, "500"]):
            with self.subTest(scroll=bad):
                self.refused(self.set_step("find", scroll=bad), "step 'find'", "scroll")

    def test_scroll_points_are_inside_the_size(self):
        for good in ([0, 0, 99, 199, 500], [99, 199, 0, 0, 500]):
            self.assertEqual(self.load(self.set_step("find", scroll=good)).steps[0].scroll, tuple(good))
        for bad in ([100, 0, 50, 50, 500], [0, 200, 50, 50, 500], [50, 50, 100, 0, 500], [50, 50, 0, 200, 500],
                    [-1, 0, 50, 50, 500], [50, 50, 0, -1, 500]):
            with self.subTest(scroll=bad):
                self.refused(self.set_step("find", scroll=bad), "step 'find'", "scroll", "outside")

    def test_scroll_time_limits(self):
        for good in (100, 3000):
            self.assertEqual(self.load(self.set_step("find", scroll=[50, 150, 50, 50, good])).steps[0].scroll[4], good)
        for bad in (99, 3001, 0, -500):
            with self.subTest(ms=bad):
                self.refused(self.set_step("find", scroll=[50, 150, 50, 50, bad]), "step 'find'", "100 to 3000")

    def test_a_seek_needs_on_and_repeat(self):
        self.refused(self.drop_step_key("find", "on"), "step 'find'", "on and repeat")
        self.refused(self.drop_step_key("find", "repeat"), "step 'find'", "on and repeat")
        self.refused(self.set_step("find", on=[]), "step 'find'", "on")

    def test_repeat_limits(self):
        for good in (1, 10):
            self.assertEqual(self.load(self.set_step("find", repeat=good)).steps[0].repeat, good)
        for bad in (0, 11, -1, 2.0, "3"):
            with self.subTest(repeat=bad):
                self.refused(self.set_step("find", repeat=bad), "step 'find'", "repeat")

    def test_scroll_with_tap_is_refused(self):
        self.refused(self.set_step("find", tap="match", then=["main"]), "step 'find'", "scroll with tap")

    def test_on_or_repeat_without_scroll_is_refused(self):
        self.refused(self.set_step("open", on=["list"]), "step 'open'", "on without scroll")
        self.refused(self.set_step("open", repeat=2), "step 'open'", "repeat without scroll")
        self.refused(self.set_step("ended", on=["list"]), "step 'ended'", "on without scroll")
        self.refused(self.set_step("ended", repeat=2), "step 'ended'", "repeat without scroll")

    def test_then_reply_spends_or_settle_without_tap_is_refused(self):
        for step_id in ("ended", "find"):   # a wait and a seek
            for key, value in (("then", ["main"]), ("reply", "panel"), ("spends", True), ("spends", False),
                               ("settle", 2)):
                with self.subTest(step=step_id, key=key, value=value):
                    self.refused(self.set_step(step_id, **{key: value}), f"step '{step_id}'", f"{key} without tap")

    def test_timeout_limits(self):
        for key, index in (("timeout", 3), ("then_timeout", 1), ("reply_timeout", 1)):
            step_id = ("find", "open", "go", "ended", "close")[index]
            for good in (1, 600, 1.0, 599.5):
                with self.subTest(key=key, value=good):
                    self.assertEqual(getattr(self.load(self.set_step(step_id, **{key: good})).steps[index], key), good)
            for bad in (0, 0.99, 601, 600.5, -1, "10"):
                with self.subTest(key=key, value=bad):
                    self.refused(self.set_step(step_id, **{key: bad}), f"step '{step_id}'", key)

    def test_settle_limits(self):
        for good in (0, 10, 0.0, 2.5):
            self.assertEqual(self.load(self.set_step("open", settle=good)).steps[1].settle, good)
        for bad in (-0.1, 10.5, 11, -1, "1"):
            with self.subTest(settle=bad):
                self.refused(self.set_step("open", settle=bad), "step 'open'", "settle")

    def test_forbidden_and_halt_are_lists_of_known_screens(self):
        self.refused(self.set_top(forbidden=["shop", "nowhere"]), "'forbidden'", "nowhere")
        self.refused(self.set_top(halt=["nowhere"]), "'halt'", "nowhere")
        self.refused(self.set_top(forbidden="shop"), "'forbidden'")
        self.refused(self.set_top(halt="empty"), "'halt'")
        self.assertEqual(self.load(self.set_top(halt=[])).halt, ())

    def test_no_screen_is_both_forbidden_and_halt(self):
        self.refused(self.set_top(halt=["empty", "shop"]), "'halt'", "shop")

    def test_a_route_that_taps_or_scrolls_names_its_forbidden_screens(self):
        self.refused(self.set_top(forbidden=[]), "'forbidden'", "empty")

        def taps_only(data):
            data["forbidden"] = []
            data["step"] = [step_of(data, "open")]
        self.refused(taps_only, "'forbidden'", start=no_spend)

        def scrolls_only(data):
            data["forbidden"] = []
            data["step"] = [step_of(data, "find")]
        self.refused(scrolls_only, "'forbidden'", start=no_spend)

        def waits_only(data):
            data["forbidden"] = []
            data["step"] = [{"id": "see", "expect": ["card"]}]
        self.assertEqual(self.load(waits_only, no_spend).forbidden, ())

    def test_no_step_names_a_forbidden_or_halt_screen(self):
        for screen in ("shop", "empty"):
            for step_id, key in (("ended", "expect"), ("open", "then"), ("find", "on")):
                with self.subTest(screen=screen, key=key):
                    def change(data, step_id=step_id, key=key, screen=screen):
                        step_of(data, step_id)[key] = step_of(data, step_id)[key] + [screen]
                    self.refused(change, f"step '{step_id}'", key, screen)

    def test_at_most_one_step_spends(self):
        self.refused(self.set_step("close", reply="battle", spends=True), "step 'close'", "step 'go'", "spends")

    def test_again_is_a_step_at_or_before_the_one_that_spends(self):
        for good in ("go", "open", "find"):
            self.assertEqual(self.load(self.set_top(again=good)).again, good)
        self.refused(self.set_top(again="ended"), "'again'", "after")
        self.refused(self.set_top(again="close"), "'again'", "after")
        self.refused(self.set_top(again="nowhere"), "'again'", "nowhere")
        self.refused(self.set_top(again=""), "'again'")
        self.refused(self.drop_top("again"), "'again'")
        self.refused(self.set_top(again=3), "'again'")

    def test_again_is_empty_when_no_step_spends(self):
        self.refused(self.set_top(again="open"), "'again'", "no step spends", start=no_spend)
        self.assertEqual(self.load(self.set_top(again=""), no_spend).again, "")
        self.assertEqual(self.load(start=no_spend).again, "")


# ---------------------------------------------------------------------------------------------------------- engine

class World:
    """Fake screen, device, stream and clock in one. `calls` records every look, tap, swipe, count and sleep, and,
    through `play`, every guard call."""

    def __init__(self, shown=None, counts=None, reactions=()):
        self.shown = dict(shown or {})      # screen name -> centre
        self.counts = dict(counts or {})    # signal -> count
        self.reactions = list(reactions)    # one per input, in order: a function of the world
        self.errors = {}                    # "look" | "tap" | "swipe" | "count" | "sleep" -> the exception it raises
        self.during = {}                    # "count" | "guard" -> reactions, one per call, while that call runs
        self.cost = {}                      # "look" | "count" -> seconds one call takes on the clock
        self.timed = []                     # (time, reaction): applied by the first look at or after that time
        self.t = 0.0
        self.calls = []

    def _call(self, kind, *args):
        self.calls.append((kind,) + args)
        if kind in self.errors:
            raise self.errors[kind]

    def _react(self):
        if self.reactions:
            self.reactions.pop(0)(self)

    def runs(self, kind):
        """What happens while a slow call runs."""
        self.t += self.cost.get(kind, 0)
        if self.during.get(kind):
            self.during[kind].pop(0)(self)

    def look(self, names):
        self._call("look", tuple(names))
        while self.timed and self.timed[0][0] <= self.t:
            self.timed.pop(0)[1](self)
        self.runs("look")
        return {name: point for name, point in self.shown.items() if name in names}   # in the screen's own order

    def tap(self, x, y):
        self._call("tap", x, y)
        self._react()

    def swipe(self, x1, y1, x2, y2, ms):
        self._call("swipe", x1, y1, x2, y2, ms)
        self._react()

    def count(self, signal):
        self._call("count", signal)
        self.runs("count")
        return self.counts.get(signal, 0)

    def now(self):
        return self.t

    def sleep(self, seconds):
        self._call("sleep", seconds)
        self.t += seconds

    def of(self, *kinds):
        return [call for call in self.calls if call[0] in kinds]

    @property
    def inputs(self):
        return self.of("tap", "swipe")


def becomes(shown, **counts):
    """A reaction: the screen now shows `shown`, and each named count rises by the number given."""
    def react(world):
        world.shown = dict(shown)
        for signal, rise in counts.items():
            world.counts[signal] = world.counts.get(signal, 0) + rise
    return react


def nothing(world):
    pass


CARD, MAIN, ENDED = {"card": (40, 60)}, {"main": (7, 8)}, {"ended": (3, 3)}


def route_of(*step_ids, change=None):
    """The base route cut down to the named steps (`again` kept only with the spending step)."""
    data = base()
    data["step"] = [step for step in data["step"] if step["id"] in step_ids]
    if "go" not in step_ids:
        del data["again"]
    if change is not None:
        change(data)
    return macro.loads(toml(data), "r")


def play(world, route, limits=None, guard=None, after=None, log=None):
    """Run the engine on the world, and check the order rule: the call before every tap and every swipe is a look."""
    def recorded(step, battles):
        world.calls.append(("guard", step.id, battles))
        world.runs("guard")
        return guard(step, battles) if guard is not None else None

    result = macro.run(route, world, world, world, world, limits or Limits(), guard=recorded, after=after, log=log)
    for before, call in zip([("nothing",)] + world.calls, world.calls):
        if call[0] in ("tap", "swipe"):
            assert before[0] == "look", f"{call} came after {before}, not after a look"
    return result


def whole_play():
    """A world in which the base route plays two attempts: 2 swipes, then card, main, battle, close, battle, close."""
    return World({"list": (1, 1)}, reactions=[
        nothing, becomes(CARD), becomes(MAIN, panel=1),
        becomes(ENDED, battle=1), becomes(MAIN), becomes(ENDED, battle=1), becomes(MAIN)])


GO_TAP = ("tap", 10, 20)


class EngineTests(unittest.TestCase):
    def assertStop(self, result, code, step, inputs):
        self.assertEqual((result.code, result.step, result.inputs), (code, step, inputs), result)

    def test_expect_never_seen(self):
        world = World()
        result = play(world, route_of("open"))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertIn("card", result.reason)
        self.assertEqual(world.inputs, [])
        self.assertEqual(len(world.of("look")), 11)   # t = 0 to 10 s, one per second
        self.assertEqual(world.of("count"), [])

    def test_forbidden_screen_together_with_expect(self):
        world = World({"card": (40, 60), "shop": (1, 1)})
        result = play(world, route_of("open"))
        self.assertStop(result, PURCHASE, "open", 0)
        self.assertEqual(result.reason, "forbidden: shop")
        self.assertEqual(world.inputs, [])

    def test_forbidden_screen_appearing_after_a_tap(self):
        for name, reaction in (("while the reply is awaited", becomes({"shop": (1, 1)})),
                               ("while then is awaited", becomes({"shop": (1, 1)}, panel=1))):
            with self.subTest(name):
                world = World(CARD, reactions=[reaction])
                result = play(world, route_of("open"))
                self.assertStop(result, PURCHASE, "open", 1)
                self.assertEqual(world.inputs, [("tap", 40, 60)])

    def test_halt_screen_together_with_expect(self):
        world = World({"card": (40, 60), "empty": (1, 1)})
        result = play(world, route_of("open"))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertEqual(result.reason, "halt: empty")
        self.assertEqual(world.inputs, [])

    def test_halt_screen_appearing_after_a_tap(self):
        for name, reaction in (("while the reply is awaited", becomes({"empty": (1, 1)})),
                               ("while then is awaited", becomes({"empty": (1, 1)}, panel=1))):
            with self.subTest(name):
                world = World(CARD, reactions=[reaction])
                result = play(world, route_of("open"))
                self.assertStop(result, SCREEN, "open", 1)
                self.assertEqual(result.reason, "halt: empty")
                self.assertEqual(world.inputs, [("tap", 40, 60)])

    def test_forbidden_wins_over_halt_and_both_over_a_seek(self):
        world = World({"list": (1, 1), "shop": (1, 1), "empty": (1, 1)})
        result = play(world, route_of("find"))
        self.assertStop(result, PURCHASE, "find", 0)
        self.assertEqual(world.inputs, [])

    def test_every_look_asks_for_the_forbidden_and_halt_screens(self):
        world = whole_play()
        play(world, route_of("find", "open", "go", "ended", "close"), Limits(attempts=2))
        looks = world.of("look")
        self.assertGreater(len(looks), 8)
        for _, names in looks:
            self.assertIn("shop", names)
            self.assertIn("empty", names)

    def test_then_missing_after_a_tap(self):
        world = World(CARD, reactions=[becomes(CARD, panel=1)])
        result = play(world, route_of("open"))
        self.assertStop(result, SCREEN, "open", 1)
        self.assertIn("main", result.reason)
        self.assertEqual(world.inputs, [("tap", 40, 60)])
        self.assertGreaterEqual(world.t, 10)

    def test_reply_not_rising(self):
        world = World(CARD, reactions=[becomes(MAIN)])
        result = play(world, route_of("open"))
        self.assertStop(result, DATA, "open", 1)
        self.assertIn("panel", result.reason)
        self.assertNotIn("attempt", result.reason)
        self.assertEqual(world.inputs, [("tap", 40, 60)])
        self.assertGreaterEqual(world.t, 20)

    def test_a_count_above_zero_before_the_tap_that_does_not_rise(self):
        world = World(CARD, counts={"panel": 3}, reactions=[becomes(MAIN)])
        result = play(world, route_of("open"))
        self.assertStop(result, DATA, "open", 1)
        self.assertEqual(world.inputs, [("tap", 40, 60)])

    def test_a_count_that_rises_from_above_zero_passes(self):
        world = World(CARD, counts={"panel": 3}, reactions=[becomes(MAIN, panel=1)])
        self.assertStop(play(world, route_of("open")), OK, "", 1)

    def test_spending_tap_with_no_reply_says_the_attempt_may_have_been_used(self):
        world = World(MAIN, reactions=[becomes(ENDED)])
        result = play(world, route_of("go", "ended"), Limits(attempts=1))
        self.assertStop(result, DATA, "go", 1)
        self.assertTrue(result.reason.endswith("the attempt may have been used"), result.reason)
        self.assertEqual(result.battles, 0)
        self.assertEqual(world.inputs, [GO_TAP])

    def test_any_stop_before_the_spending_taps_reply_says_the_attempt_may_have_been_used(self):
        world = World(MAIN, reactions=[becomes({"shop": (1, 1)})])
        result = play(world, route_of("go", "ended"), Limits(attempts=1))
        self.assertStop(result, PURCHASE, "go", 1)
        self.assertTrue(result.reason.endswith("the attempt may have been used"), result.reason)

        def capture_breaks(world):
            world.errors["count"] = StreamError("the peek failed")
        world = World(MAIN, reactions=[capture_breaks])
        result = play(world, route_of("go", "ended"), Limits(attempts=1))
        self.assertStop(result, DATA, "go", 1)
        self.assertIn("the peek failed", result.reason)
        self.assertTrue(result.reason.endswith("the attempt may have been used"), result.reason)

    def test_a_seek_finds_its_screen_after_two_swipes_and_the_next_step_runs(self):
        world = World({"list": (1, 1)}, reactions=[nothing, becomes(CARD), becomes(MAIN, panel=1)])
        result = play(world, route_of("find", "open"))
        self.assertStop(result, OK, "", 3)
        self.assertEqual(world.inputs, [("swipe", 50, 150, 50, 50, 500)] * 2 + [("tap", 40, 60)])

    def test_a_seek_that_sees_its_screen_at_once_does_not_swipe(self):
        world = World({"card": (40, 60), "list": (1, 1)})
        self.assertStop(play(world, route_of("find")), OK, "", 0)
        self.assertEqual(world.inputs, [])

    def test_a_seek_stops_after_repeat_swipes(self):
        world = World({"list": (1, 1)})
        result = play(world, route_of("find"))
        self.assertStop(result, SCREEN, "find", 3)
        self.assertIn("3 swipes", result.reason)
        self.assertEqual(world.inputs, [("swipe", 50, 150, 50, 50, 500)] * 3)

    def test_a_seek_waits_its_timeout_again_after_a_swipe(self):
        # the list shows at 8 s and is swiped; nothing shows while it moves; the card shows at 15 s
        world = World(reactions=[becomes({})])
        world.timed = [(8, becomes({"list": (1, 1)})), (15, becomes(CARD))]
        self.assertStop(play(world, route_of("find")), OK, "", 1)
        world = World(reactions=[becomes({})])   # and the wait after the swipe ends too: 10 s with nothing
        world.timed = [(8, becomes({"list": (1, 1)}))]
        self.assertStop(play(world, route_of("find")), SCREEN, "find", 1)
        self.assertEqual(world.t, 19)

    def test_a_seek_whose_on_screen_does_not_show(self):
        world = World(MAIN)
        result = play(world, route_of("find"))
        self.assertStop(result, SCREEN, "find", 0)
        self.assertEqual(world.inputs, [])
        self.assertGreaterEqual(world.t, 10)

    def test_attempts_zero_stops_before_the_spending_tap_after_the_guard_was_asked(self):
        world = whole_play()
        asked = []

        def guard(step, battles):
            asked.append((step.id, battles, len(world.inputs)))

        result = play(world, route_of("find", "open", "go", "ended", "close"), guard=guard)
        self.assertStop(result, OK, "go", 3)
        self.assertEqual(result.reason, "stopped before go as asked")
        self.assertEqual(result.battles, 0)
        self.assertEqual(asked, [("go", 0, 3)])
        self.assertNotIn(GO_TAP, world.inputs)

    def test_the_guards_stop_wins_over_the_ok_of_attempts_zero(self):
        world = whole_play()
        result = play(world, route_of("find", "open", "go", "ended", "close"),
                      guard=lambda step, battles: (DATA, "no free attempt left"))
        self.assertStop(result, DATA, "go", 3)
        self.assertEqual(result.reason, "no free attempt left")
        self.assertNotIn(GO_TAP, world.inputs)

    def test_attempts_below_zero_never_tap(self):
        world = whole_play()
        result = play(world, route_of("find", "open", "go", "ended", "close"), Limits(attempts=-1))
        self.assertStop(result, OK, "go", 3)
        self.assertNotIn(GO_TAP, world.inputs)

    def test_a_guard_stop_sends_no_tap(self):
        world = World(MAIN)
        result = play(world, route_of("go", "ended"), Limits(attempts=1), guard=lambda step, battles: (22, "why"))
        self.assertStop(result, 22, "go", 0)
        self.assertEqual((result.reason, result.battles), ("why", 0))
        self.assertEqual(world.inputs, [])

    def test_the_count_is_read_before_the_guard_and_the_tap(self):
        world = World(MAIN, reactions=[becomes(ENDED, battle=1)])
        result = play(world, route_of("go", "ended"), Limits(attempts=1))
        self.assertStop(result, OK, "", 1)
        order = [call[0] for call in world.of("count", "guard", "tap")]
        self.assertEqual(order[:3], ["count", "guard", "tap"])

    def test_two_attempts_run_the_steps_from_again_twice(self):
        world = whole_play()
        seen = []

        def after(battles):
            seen.append((battles, len(world.inputs)))

        result = play(world, route_of("find", "open", "go", "ended", "close"), Limits(attempts=2), after=after)
        self.assertStop(result, OK, "", 7)
        self.assertEqual(result.battles, 2)
        self.assertEqual(seen, [(1, 5), (2, 7)])
        self.assertEqual(world.inputs, [("swipe", 50, 150, 50, 50, 500)] * 2 + [
            ("tap", 40, 60), GO_TAP, ("tap", 5, 6), GO_TAP, ("tap", 5, 6)])

    def test_again_may_be_an_earlier_step(self):
        world = World(CARD, reactions=[becomes(MAIN, panel=1), becomes(ENDED, battle=1), becomes(CARD),
                                       becomes(MAIN, panel=1), becomes(ENDED, battle=1), becomes(CARD)])
        route = route_of("open", "go", "ended", "close", change=lambda data: (
            data.update(again="open"), step_of(data, "close").update(then=["card"])))
        result = play(world, route, Limits(attempts=2))
        self.assertStop(result, OK, "", 6)
        self.assertEqual(world.inputs, [("tap", 40, 60), GO_TAP, ("tap", 5, 6)] * 2)

    def test_one_attempt_sends_one_spending_tap(self):
        world = whole_play()
        result = play(world, route_of("find", "open", "go", "ended", "close"), Limits(attempts=1))
        self.assertStop(result, OK, "", 5)
        self.assertEqual(result.battles, 1)
        self.assertEqual(world.inputs.count(GO_TAP), 1)

    def test_after_returning_a_stop_ends_the_run_before_a_second_spending_tap(self):
        world = whole_play()
        result = play(world, route_of("find", "open", "go", "ended", "close"), Limits(attempts=2),
                      after=lambda battles: (25, "the formation sent differs"))
        self.assertStop(result, 25, "close", 5)
        self.assertEqual((result.reason, result.battles),
                         ("the formation sent differs; the attempt was used", 1))
        self.assertEqual(world.inputs.count(GO_TAP), 1)

    def test_a_route_with_no_spending_step_runs_once_whatever_attempts_is(self):
        world = World(CARD, reactions=[becomes(MAIN, panel=1)])
        asked = []
        result = play(world, route_of("open"), Limits(attempts=3), guard=lambda *a: asked.append(a),
                      after=lambda *a: asked.append(a))
        self.assertStop(result, OK, "", 1)
        self.assertEqual((result.reason, result.battles, asked), ("done", 0, []))

    def test_the_second_input_stops_on_a_budget_of_one(self):
        world = whole_play()
        result = play(world, route_of("find", "open", "go", "ended", "close"), Limits(attempts=2, inputs=1))
        self.assertStop(result, BUDGET, "find", 1)
        self.assertEqual(world.inputs, [("swipe", 50, 150, 50, 50, 500)])

        world = World(CARD, reactions=[becomes(MAIN, panel=1)])   # the same for a tap as the second input
        result = play(world, route_of("open", "go", "ended"), Limits(attempts=1, inputs=1))
        self.assertStop(result, BUDGET, "go", 1)
        self.assertEqual(world.inputs, [("tap", 40, 60)])

    def test_an_input_budget_of_zero_sends_nothing(self):
        world = World(CARD)
        self.assertStop(play(world, route_of("open"), Limits(inputs=0)), BUDGET, "open", 0)
        self.assertEqual(world.inputs, [])

    def test_seconds_passed_on_the_clock(self):
        world = World()
        result = play(world, route_of("ended"), Limits(seconds=5))   # the step would wait 30 s
        self.assertStop(result, BUDGET, "ended", 0)
        self.assertEqual(len(world.of("look")), 6)   # t = 0 to 5 s; the look at 6 s is not taken
        self.assertEqual(world.t, 6)

    def test_seconds_exactly_at_the_limit_still_looks(self):
        world = World(ENDED)
        world.t = 100.0
        self.assertStop(play(world, route_of("ended"), Limits(seconds=0)), OK, "", 0)   # counted from the start

    def test_device_error_from_look(self):
        world = World(CARD)
        world.errors["look"] = DeviceError("no screenshot")
        result = play(world, route_of("open"))
        self.assertStop(result, DEVICE, "open", 0)
        self.assertIn("no screenshot", result.reason)

    def test_device_error_from_tap(self):
        world = World(CARD)
        world.errors["tap"] = DeviceError("adb failed")
        result = play(world, route_of("open"))
        self.assertStop(result, DEVICE, "open", 0)
        self.assertIn("adb failed", result.reason)
        self.assertEqual(len(world.of("tap")), 1)   # tried once, never again

    def test_device_error_from_swipe(self):
        world = World({"list": (1, 1)})
        world.errors["swipe"] = DeviceError("adb failed")
        self.assertStop(play(world, route_of("find")), DEVICE, "find", 0)
        self.assertEqual(len(world.of("swipe")), 1)

    def test_device_error_from_stream_count(self):
        world = World(CARD)
        world.errors["count"] = DeviceError("the pull failed")
        result = play(world, route_of("open"))
        self.assertStop(result, DEVICE, "open", 0)
        self.assertEqual(world.inputs, [])

    def test_stream_error(self):
        world = World(CARD)
        world.errors["count"] = StreamError("no login")
        result = play(world, route_of("open"))
        self.assertStop(result, DATA, "open", 0)
        self.assertIn("no login", result.reason)
        self.assertEqual(world.inputs, [])

    def test_errors_from_guard_and_after_stop_the_run_too(self):
        def broken(*_):
            raise StreamError("the peek failed")
        world = World(MAIN)
        self.assertStop(play(world, route_of("go", "ended"), Limits(attempts=1), guard=broken), DATA, "go", 0)
        world = World(MAIN, reactions=[becomes(ENDED, battle=1)])
        result = play(world, route_of("go", "ended"), Limits(attempts=2), after=broken)
        self.assertStop(result, DATA, "ended", 1)
        self.assertEqual(result.battles, 1)

    def test_match_taps_the_centre_of_the_first_showing_screen_of_expect(self):
        def either(data):
            step_of(data, "open")["expect"] = ["card", "ended"]
        for shown, point in (({"ended": (77, 88)}, (77, 88)),
                             ({"ended": (77, 88), "card": (11, 22)}, (11, 22)),
                             ({"card": (63, 150)}, (63, 150))):
            with self.subTest(shown=shown):
                world = World(shown, reactions=[becomes(MAIN, panel=1)])
                self.assertStop(play(world, route_of("open", change=either)), OK, "", 1)
                self.assertEqual(world.inputs, [("tap",) + point])

    def test_settle_is_slept_after_each_input(self):
        def slow(data):
            step_of(data, "open")["settle"] = 3
        world = World(CARD, reactions=[becomes(MAIN, panel=1)])
        play(world, route_of("open", change=slow))
        after_tap = world.calls[world.calls.index(("tap", 40, 60)) + 1]
        self.assertEqual(after_tap, ("sleep", 3.0))

    def test_the_polls_of_limits_are_the_sleeps_between_looks_and_counts(self):
        world = World(CARD, reactions=[becomes(MAIN)])
        play(world, route_of("open"), Limits(poll=0.5, stream_poll=4.0))
        self.assertEqual({call[1] for call in world.of("sleep")}, {1.0, 4.0})   # settle, then the count polls
        world = World()
        play(world, route_of("open"), Limits(poll=0.5))
        self.assertEqual({call[1] for call in world.of("sleep")}, {0.5})
        self.assertEqual(len(world.of("look")), 21)

    def test_the_log_gets_one_line_per_look_input_and_stop(self):
        lines = []
        world = whole_play()
        result = play(world, route_of("find", "open", "go", "ended", "close"), Limits(attempts=2), log=lines.append)
        self.assertEqual(result.code, OK)
        self.assertEqual(len(lines), len(world.of("look")) + len(world.inputs) + 1)
        self.assertEqual(sum(line.startswith("tap ") for line in lines), 5)
        self.assertEqual(sum(line.startswith("swipe ") for line in lines), 2)
        self.assertEqual(lines[-1], "done: 7 inputs, 2 battles")

        lines = []
        world = World({"card": (40, 60), "shop": (1, 1)})
        play(world, route_of("open"), log=lines.append)
        self.assertEqual(lines, ["look open: card, shop", "stop open: forbidden: shop (code 21)"])


# ------------------------------------------------------------------------------------- the step key `need` (13b)

def needing(step_id, *names):
    """A change: two more screens, `team` and `gear`, and `need` on the named step."""
    def change(data):
        for name in ("team", "gear"):
            data["screen"][name] = {"any": ["own/" + name]}
        step_of(data, step_id)["need"] = list(names)
    return change


TEAM, GEAR = {"team": (9, 9)}, {"gear": (2, 2)}


class NeedLoaderTests(LoaderCase):
    def test_need_is_an_empty_tuple_when_the_key_is_absent(self):
        self.assertEqual([step.need for step in self.load().steps], [()] * 5)

    def test_need_is_allowed_on_wait_tap_and_seek_steps(self):
        for step_id, kind in (("ended", "wait"), ("open", "tap"), ("go", "tap"), ("find", "seek")):
            with self.subTest(step=step_id):
                step = next(step for step in self.load(needing(step_id, "team", "gear")).steps if step.id == step_id)
                self.assertEqual((step.kind, step.need), (kind, ("team", "gear")))

    def test_need_an_empty_list_is_refused(self):
        self.refused(needing("open"), "step 'open'", "need", "empty")

    def test_need_must_be_a_list_of_screen_names(self):
        for bad in ("team", [1], True):
            with self.subTest(need=bad):
                def change(data, bad=bad):
                    needing("open", "team")(data)
                    step_of(data, "open")["need"] = bad
                self.refused(change, "step 'open'", "need")

    def test_need_an_unknown_screen_is_refused(self):
        self.refused(needing("open", "team", "nowhere"), "step 'open'", "need", "nowhere")

    def test_need_a_screen_also_in_expect_is_refused(self):
        self.refused(needing("open", "team", "card"), "step 'open'", "need", "card", "expect")

    def test_need_a_forbidden_or_halt_screen_is_refused(self):
        self.refused(needing("open", "team", "shop"), "step 'open'", "need", "shop", "forbidden")
        self.refused(needing("open", "empty"), "step 'open'", "need", "empty", "halt")


class NeedEngineTests(unittest.TestCase):
    def assertStop(self, result, code, step, inputs):
        self.assertEqual((result.code, result.step, result.inputs), (code, step, inputs), result)

    def test_expect_and_need_both_showing_the_tap_goes_out(self):
        world = World({**TEAM, **CARD}, reactions=[becomes(MAIN, panel=1)])
        result = play(world, route_of("open", change=needing("open", "team")))
        self.assertStop(result, OK, "", 1)
        self.assertEqual(world.inputs, [("tap", 40, 60)])   # "match" is the expect screen's centre, not the need's
        self.assertEqual(world.calls[0], ("look", ("card", "team", "main", "shop", "empty")))

    def test_expect_showing_and_need_never(self):
        world = World(CARD)
        result = play(world, route_of("open", change=needing("open", "team")))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertEqual(result.reason, "needs team: not seen in 10 s")
        self.assertEqual(world.inputs, [])
        self.assertEqual(world.of("count"), [])
        looks = world.of("look")
        self.assertEqual(len(looks), 11)   # it kept looking, t = 0 to 10 s
        for _, names in looks:
            self.assertIn("team", names)

    def test_need_showing_from_the_third_look_on(self):
        world = World(CARD, reactions=[becomes(MAIN, panel=1)])
        world.timed = [(2, becomes({**CARD, **TEAM}))]
        result = play(world, route_of("open", change=needing("open", "team")))
        self.assertStop(result, OK, "", 1)
        self.assertEqual(world.inputs, [("tap", 40, 60)])
        before_tap = world.calls[:world.calls.index(("tap", 40, 60))]
        self.assertEqual([call[0] for call in before_tap if call[0] != "sleep"],
                         ["look", "look", "look", "count", "look"])

    def test_need_showing_at_the_timeout_passes_and_one_look_later_does_not(self):
        world = World(CARD, reactions=[becomes(MAIN, panel=1)])
        world.timed = [(10, becomes({**CARD, **TEAM}))]
        self.assertStop(play(world, route_of("open", change=needing("open", "team"))), OK, "", 1)
        world = World(CARD, reactions=[becomes(MAIN, panel=1)])
        world.timed = [(11, becomes({**CARD, **TEAM}))]
        self.assertStop(play(world, route_of("open", change=needing("open", "team"))), SCREEN, "open", 0)

    def test_need_showing_without_expect_gives_the_expected_reason(self):
        usual = play(World(), route_of("open")).reason
        world = World(TEAM)
        result = play(world, route_of("open", change=needing("open", "team")))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertEqual(result.reason, usual)
        self.assertIn("card", result.reason)
        self.assertNotIn("needs", result.reason)
        self.assertEqual(world.inputs, [])

    def test_the_reason_follows_the_last_look(self):
        # expect showed earlier and is gone at the timeout: the "expected" reason; the other way round: `needs`
        world = World(CARD)
        world.timed = [(5, becomes({}))]
        result = play(world, route_of("open", change=needing("open", "team")))
        self.assertNotIn("needs", result.reason)
        world = World()
        world.timed = [(10, becomes(CARD))]
        result = play(world, route_of("open", change=needing("open", "team")))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertEqual(result.reason, "needs team: not seen in 10 s")

    def test_a_spending_step_whose_need_fails_never_asks_the_guard(self):
        world = World(MAIN)
        asked = []
        result = play(world, route_of("go", "ended", change=needing("go", "team")), Limits(attempts=1),
                      guard=lambda *a: asked.append(a))
        self.assertStop(result, SCREEN, "go", 0)
        self.assertEqual(result.reason, "needs team: not seen in 10 s")
        self.assertEqual((asked, world.inputs, world.of("count"), result.battles), ([], [], [], 0))
        self.assertNotIn("attempt", result.reason)

    def test_a_spending_step_whose_need_shows_asks_the_guard_and_taps(self):
        world = World({**MAIN, **TEAM}, reactions=[becomes(ENDED, battle=1)])
        asked = []
        result = play(world, route_of("go", "ended", change=needing("go", "team")), Limits(attempts=1),
                      guard=lambda step, battles: asked.append(step.id))
        self.assertStop(result, OK, "", 1)
        self.assertEqual((asked, world.inputs, result.battles), (["go"], [GO_TAP], 1))

    def test_two_need_screens_and_one_missing_names_the_missing_one(self):
        for shown, missing, showing in ((TEAM, "gear", "team"), (GEAR, "team", "gear")):
            with self.subTest(missing=missing):
                world = World({**CARD, **shown})
                result = play(world, route_of("open", change=needing("open", "team", "gear")))
                self.assertStop(result, SCREEN, "open", 0)
                self.assertEqual(result.reason, f"needs {missing}: not seen in 10 s")
                self.assertNotIn(showing, result.reason)
                self.assertEqual(world.inputs, [])
        world = World({**CARD, **TEAM, **GEAR}, reactions=[becomes(MAIN, panel=1)])
        self.assertStop(play(world, route_of("open", change=needing("open", "team", "gear"))), OK, "", 1)

    def test_two_need_screens_must_show_in_the_same_look(self):
        world = World({**CARD, **TEAM})
        world.timed = [(3, becomes({**CARD, **GEAR}))]   # never both at once
        result = play(world, route_of("open", change=needing("open", "team", "gear")))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertEqual(result.reason, "needs team: not seen in 10 s")

    def test_a_seek_with_expect_showing_and_need_missing_never_swipes(self):
        world = World({"card": (40, 60), "list": (1, 1)})   # `on` shows too, and still no swipe
        result = play(world, route_of("find", change=needing("find", "team")))
        self.assertStop(result, SCREEN, "find", 0)
        self.assertEqual(result.reason, "needs team: not seen in 10 s")
        self.assertEqual(world.inputs, [])
        self.assertEqual(len(world.of("look")), 11)

    def test_a_seek_waits_for_its_need_and_goes_on(self):
        world = World({"card": (40, 60), "list": (1, 1)}, reactions=[becomes(MAIN, panel=1)])
        world.timed = [(4, becomes({**CARD, **TEAM}))]
        result = play(world, route_of("find", "open", change=needing("find", "team")))
        self.assertStop(result, OK, "", 1)
        self.assertEqual(world.inputs, [("tap", 40, 60)])

    def test_a_seek_still_swipes_while_no_expect_screen_shows(self):
        world = World({"list": (1, 1), **TEAM}, reactions=[nothing, becomes(CARD), becomes({**CARD, **TEAM})])
        result = play(world, route_of("find", change=needing("find", "team")))
        self.assertStop(result, SCREEN, "find", 2)   # two swipes found the card; its need never showed
        self.assertEqual(result.reason, "needs team: not seen in 10 s")
        self.assertEqual(world.inputs, [("swipe", 50, 150, 50, 50, 500)] * 2)
        world = World({"list": (1, 1)}, reactions=[nothing, becomes({**CARD, **TEAM})])
        self.assertStop(play(world, route_of("find", change=needing("find", "team"))), OK, "", 2)
        world = World({"list": (1, 1), **TEAM})   # the need alone neither ends the seek nor stops the swipes
        result = play(world, route_of("find", change=needing("find", "team")))
        self.assertStop(result, SCREEN, "find", 3)
        self.assertIn("3 swipes", result.reason)

    def test_a_wait_step_waits_for_its_need(self):
        world = World(ENDED)
        world.timed = [(20, becomes({**ENDED, **TEAM}))]
        self.assertStop(play(world, route_of("ended", change=needing("ended", "team"))), OK, "", 0)
        self.assertEqual(world.t, 20)
        world = World(ENDED)
        result = play(world, route_of("ended", change=needing("ended", "team")))
        self.assertStop(result, SCREEN, "ended", 0)
        self.assertEqual(result.reason, "needs team: not seen in 30 s")

    def test_forbidden_and_halt_keep_their_precedence_over_need(self):
        for extra, code, reason in (("shop", PURCHASE, "forbidden: shop"), ("empty", SCREEN, "halt: empty")):
            for shown in (CARD, {**CARD, **TEAM}):   # the need missing, and the step otherwise seen
                with self.subTest(extra=extra, shown=sorted(shown)):
                    world = World({**shown, extra: (1, 1)})
                    result = play(world, route_of("open", change=needing("open", "team")))
                    self.assertStop(result, code, "open", 0)
                    self.assertEqual(result.reason, reason)
                    self.assertEqual((world.inputs, len(world.of("look"))), ([], 1))

    def test_the_log_names_the_need_screens_and_the_stop(self):
        lines = []
        world = World(CARD, reactions=[becomes(MAIN, panel=1)])
        world.timed = [(1, becomes({**CARD, **TEAM}))]
        play(world, route_of("open", change=needing("open", "team")), log=lines.append)
        self.assertEqual(lines[:4], ["look open: card", "look open: card, team", "look open: card, team",
                                     "tap open: 40, 60"])
        lines = []
        play(World(CARD), route_of("open", change=needing("open", "team")), log=lines.append)
        self.assertEqual(lines[-1], "stop open: needs team: not seen in 10 s (code 20)")


# ------------------------------------------------------------------- the look that justifies an input (step 17)

SHOP, EMPTY = {"shop": (1, 1)}, {"empty": (1, 1)}
USED, MAYBE_USED = "; the attempt was used", "; the attempt may have been used"


def fails(kind, exc):
    """A reaction: from now on every call of `kind` raises `exc`."""
    def react(world):
        world.errors[kind] = exc
    return react


def no_reply(data):
    del step_of(data, "open")["reply"]


def guarded(data):
    step_of(data, "open")["guarded"] = True


def guarded_only(data):
    """`open` is guarded and has no reply: the guard is its only slow call."""
    guarded(data)
    no_reply(data)


class OrderTests(unittest.TestCase):
    def assertStop(self, result, code, step, inputs):
        self.assertEqual((result.code, result.step, result.inputs), (code, step, inputs), result)

    def before_tap(self, world):
        kinds = [call[0] for call in world.calls]
        return kinds[:kinds.index("tap")] if "tap" in kinds else kinds

    def spend(self, world, attempts=1, change=None, **kwargs):
        return play(world, route_of("go", "ended", change=change), Limits(attempts=attempts), **kwargs)

    def test_the_calls_before_a_tap_by_kind_of_step(self):
        for name, shown, route, calls in (
                ("reply", CARD, route_of("open"), ["look", "count", "look"]),
                ("spends", MAIN, route_of("go", "ended"), ["look", "count", "guard", "look"]),
                ("guarded", CARD, route_of("open", change=guarded_only), ["look", "guard", "look"]),
                ("neither", CARD, route_of("open", change=no_reply), ["look"])):
            with self.subTest(name):
                world = World(shown, reactions=[becomes({**ENDED, "main": (7, 8)}, panel=1, battle=1)])
                self.assertStop(play(world, route, Limits(attempts=1)), OK, "", 1)
                self.assertEqual(self.before_tap(world), calls)

    def test_a_forbidden_screen_that_comes_up_during_the_guard_is_never_tapped(self):
        """The review's reproduction: a purchase screen came up while the counter child ran."""
        for screen, code, reason in ((SHOP, PURCHASE, "forbidden: shop"), (EMPTY, SCREEN, "halt: empty")):
            with self.subTest(reason=reason):
                world = World(MAIN)
                world.during["guard"] = [becomes({**MAIN, **screen})]
                result = self.spend(world)
                self.assertStop(result, code, "go", 0)
                self.assertEqual((result.reason, result.battles), (reason, 0))
                self.assertEqual((world.inputs, len(world.of("guard"))), ([], 1))

    def test_a_forbidden_or_halt_screen_that_comes_up_during_the_count_is_never_tapped(self):
        for screen, code, reason in ((SHOP, PURCHASE, "forbidden: shop"), (EMPTY, SCREEN, "halt: empty")):
            with self.subTest(reason=reason):
                world = World(CARD)
                world.during["count"] = [becomes({**CARD, **screen})]
                result = play(world, route_of("open"))
                self.assertStop(result, code, "open", 0)
                self.assertEqual((result.reason, world.inputs), (reason, []))

    def test_the_expect_screen_gone_after_the_guard_is_one_look_and_a_stop(self):
        world = World(MAIN)
        world.during["guard"] = [becomes(CARD)]
        result = self.spend(world)
        self.assertStop(result, SCREEN, "go", 0)
        self.assertEqual(result.reason, "the screen changed before the tap of go: none of main shows")
        self.assertEqual([call[0] for call in world.calls], ["look", "count", "guard", "look"])

    def test_a_need_screen_gone_after_the_count_is_a_stop(self):
        world = World({**CARD, **TEAM})
        world.during["count"] = [becomes(CARD)]
        result = play(world, route_of("open", change=needing("open", "team")))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertEqual(result.reason, "the screen changed before the tap of open: needs team")
        self.assertEqual(world.inputs, [])

    def test_a_screen_that_moved_during_the_count_is_tapped_where_it_is_now(self):
        world = World(CARD, reactions=[becomes(MAIN, panel=1)])
        world.during["count"] = [becomes({"card": (41, 99)})]
        self.assertStop(play(world, route_of("open")), OK, "", 1)
        self.assertEqual(world.inputs, [("tap", 41, 99)])

    def test_a_guard_stop_takes_no_further_look(self):
        for attempts in (0, 1):            # and it wins over the OK of attempts 0
            with self.subTest(attempts=attempts):
                world = World(MAIN)
                result = self.spend(world, attempts, guard=lambda *_: (DATA, "why"))
                self.assertStop(result, DATA, "go", 0)
                self.assertEqual(result.reason, "why")
                self.assertEqual([call[0] for call in world.calls], ["look", "count", "guard"])

    def test_attempts_zero_does_everything_but_the_tap(self):
        world = World(MAIN)
        result = self.spend(world, 0)
        self.assertStop(result, OK, "go", 0)
        self.assertEqual(result.reason, "stopped before go as asked")
        self.assertEqual([call[0] for call in world.calls], ["look", "count", "guard", "look"])

    def test_attempts_zero_with_a_forbidden_screen_during_the_guard_is_purchase(self):
        world = World(MAIN)
        world.during["guard"] = [becomes({**MAIN, **SHOP})]
        self.assertStop(self.spend(world, 0), PURCHASE, "go", 0)
        self.assertEqual(world.inputs, [])

    def test_a_spending_step_whose_need_fails_calls_neither_the_count_nor_the_guard(self):
        world = World(MAIN)
        self.assertStop(self.spend(world, change=needing("go", "team")), SCREEN, "go", 0)
        self.assertEqual(world.of("count", "guard", "tap"), [])

    def test_the_age_of_the_look_before_a_tap(self):
        for cost, limits, sent in ((2.9, Limits(), True), (3.0, Limits(), True), (3.1, Limits(), False),
                                   (3.1, Limits(look_age=5), True)):
            with self.subTest(cost=cost, limit=limits.look_age):
                world = World(CARD, reactions=[becomes(MAIN)])
                world.cost["look"] = cost
                result = play(world, route_of("open", change=no_reply), limits)
                if sent:
                    self.assertStop(result, OK, "", 1)
                else:
                    self.assertStop(result, DEVICE, "open", 0)
                    self.assertIn("is 3.1 s old; the limit is 3 s", result.reason)
                    self.assertEqual(world.inputs, [])

    def test_the_age_of_the_look_before_a_swipe(self):
        for cost, limits, sent in ((2.9, Limits(), True), (3.0, Limits(), True), (3.1, Limits(), False),
                                   (3.1, Limits(look_age=5), True)):
            with self.subTest(cost=cost, limit=limits.look_age):
                world = World({"list": (1, 1)}, reactions=[becomes(CARD)])
                world.cost["look"] = cost
                result = play(world, route_of("find"), limits)
                if sent:
                    self.assertStop(result, OK, "", 1)
                else:
                    self.assertStop(result, DEVICE, "find", 0)
                    self.assertIn("is 3.1 s old; the limit is 3 s", result.reason)
                    self.assertEqual(world.inputs, [])

    def test_the_age_is_the_tap_looks_not_the_sightings(self):
        world = World(CARD, reactions=[becomes(MAIN, panel=1)])
        world.cost["count"] = 10
        self.assertStop(play(world, route_of("open")), OK, "", 1)

    def test_a_then_screen_that_shows_before_the_tap(self):
        reason = "main already shows before the tap of open"
        world = World({**CARD, **MAIN})
        result = play(world, route_of("open"))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertEqual((result.reason, world.of("count", "tap")), (reason, []))
        world = World(CARD)
        world.during["count"] = [becomes({**CARD, **MAIN})]
        result = play(world, route_of("open"))
        self.assertStop(result, SCREEN, "open", 0)
        self.assertEqual((result.reason, world.inputs), (reason, []))


class AttemptNoteTests(unittest.TestCase):
    ALL = ("go", "ended", "close")

    def test_a_stop_after_the_reply_says_the_attempt_was_used_and_counts_the_battle(self):
        for name, reactions, after, code, step in (
                ("the wait step's screen never shows", [becomes({}, battle=1)], None, SCREEN, "ended"),
                ("the closing tap's then never shows", [becomes(ENDED, battle=1), nothing], None, SCREEN, "close"),
                ("after stops the run", [becomes(ENDED, battle=1), becomes(MAIN)], lambda _: (25, "why"), 25,
                 "close")):
            with self.subTest(name):
                result = play(World(MAIN, reactions=reactions), route_of(*self.ALL), Limits(attempts=1), after=after)
                self.assertEqual((result.code, result.step, result.battles), (code, step, 1), result)
                self.assertTrue(result.reason.endswith(USED), result.reason)
                if after is not None:
                    self.assertEqual(result.reason, "why" + USED)

    def test_a_guard_stop_of_the_second_pass_has_no_note(self):
        world = World(MAIN, reactions=[becomes(ENDED, battle=1), becomes(MAIN)])
        result = play(world, route_of(*self.ALL), Limits(attempts=2),
                      guard=lambda _, battles: (DATA, "none left") if battles else None)
        self.assertEqual((result.code, result.step, result.reason, result.battles), (DATA, "go", "none left", 1))

    def test_a_device_error_from_the_spending_taps_own_call(self):
        world = World(MAIN)
        world.errors["tap"] = DeviceError("adb failed")
        result = play(world, route_of(*self.ALL), Limits(attempts=1))
        self.assertEqual((result.code, result.step, result.inputs, result.battles), (DEVICE, "go", 0, 0))
        self.assertTrue(result.reason.endswith(MAYBE_USED), result.reason)
        world = World(CARD)                # a tap that does not spend
        world.errors["tap"] = DeviceError("adb failed")
        self.assertEqual(play(world, route_of("open")).reason, "device: adb failed")


class HaltTests(unittest.TestCase):
    HALT = Halt(130, "x")

    def stopped(self, world, route, step, reason, battles=0, **kwargs):
        lines = []
        result = play(world, route, Limits(attempts=1), log=lines.append, **kwargs)
        self.assertEqual((result.code, result.step, result.reason, result.battles), (130, step, reason, battles))
        self.assertEqual(lines[-1], f"stop {step}: {reason} (code 130)")

    def test_halt_is_no_exception_a_handler_on_the_way_may_swallow(self):
        self.assertFalse(issubclass(Halt, Exception))
        self.assertTrue(issubclass(Halt, BaseException))

    def test_from_a_look_before_any_tap(self):
        world = World(CARD)
        world.errors["look"] = self.HALT
        self.stopped(world, route_of("open"), "open", "x")
        self.assertEqual(world.inputs, [])

    def test_from_a_count_while_the_battle_reply_is_awaited(self):
        world = World(MAIN, reactions=[fails("count", self.HALT)])
        self.stopped(world, route_of("go", "ended"), "go", "x" + MAYBE_USED)

    def test_from_the_spending_taps_own_call(self):
        world = World(MAIN)
        world.errors["tap"] = self.HALT
        self.stopped(world, route_of("go", "ended"), "go", "x" + MAYBE_USED)

    def test_from_a_look_of_the_wait_step_after_the_reply(self):
        world = World(MAIN, reactions=[becomes({}, battle=1)])
        world.during["count"] = [nothing, fails("look", self.HALT)]     # the count that sees the reply
        self.stopped(world, route_of("go", "ended"), "ended", "x" + USED, battles=1)

    def test_from_a_sleep_the_guard_and_after(self):
        def halts(*_):
            raise self.HALT
        world = World()
        world.errors["sleep"] = self.HALT
        self.stopped(world, route_of("open"), "open", "x")
        world = World(MAIN)
        self.stopped(world, route_of("go", "ended"), "go", "x", guard=halts)
        self.assertEqual(world.inputs, [])
        world = World(MAIN, reactions=[becomes(ENDED, battle=1)])
        self.stopped(world, route_of("go", "ended"), "ended", "x" + USED, battles=1, after=halts)


# ------------------------------------------------------------------------------- the step key `guarded` (step 19)

class GuardedLoaderTests(LoaderCase):
    def test_guarded_on_tap_steps(self):
        steps = self.load(guarded_only).steps
        self.assertEqual((steps[1].guarded, steps[1].then, steps[1].reply), (True, ("main",), ""))
        self.assertEqual([step.guarded for step in steps], [False, True, False, False, False])

        def two(data):
            guarded(data)
            step_of(data, "go")["guarded"] = True          # with spends, together
        steps = self.load(two).steps
        self.assertEqual([(step.guarded, step.spends) for step in steps[1:3]], [(True, False), (True, True)])
        self.assertFalse(self.load(self.set_step("open", guarded=False)).steps[1].guarded)

    def test_guarded_without_a_tap_is_refused(self):
        for step_id in ("ended", "find"):   # a wait and a seek
            with self.subTest(step=step_id):
                self.refused(self.set_step(step_id, guarded=True), f"step '{step_id}': guarded without tap")

    def test_guarded_is_true_or_false(self):
        for bad in (1, "yes", [True]):
            with self.subTest(guarded=bad):
                self.refused(self.set_step("open", guarded=bad), "step 'open': guarded must be true or false, not")


class GuardedEngineTests(unittest.TestCase):
    ALL = ("open", "go", "ended", "close")

    def assertStop(self, result, code, step, inputs):
        self.assertEqual((result.code, result.step, result.inputs), (code, step, inputs), result)

    def kinds(self, world):
        return [call[0] for call in world.calls]

    def plays(self, attempts, **kwargs):
        """The walk open, go, ended, close with `open` guarded and `again` on it, twice if asked."""
        world = World(CARD, reactions=[becomes(MAIN, panel=1), becomes(ENDED, battle=1), becomes(CARD)] * 2)
        route = route_of(*self.ALL, change=lambda data: (
            guarded(data), data.update(again="open"), step_of(data, "close").update(then=["card"])))
        return world, play(world, route, Limits(attempts=attempts), **kwargs)

    def test_the_order_without_and_with_a_reply(self):
        for change, calls in ((guarded_only, ["look", "guard", "look", "tap"]),
                              (guarded, ["look", "count", "guard", "look", "tap"])):
            with self.subTest(calls=calls):
                world = World(CARD, reactions=[becomes(MAIN, panel=1)])
                self.assertStop(play(world, route_of("open", change=change)), OK, "", 1)
                self.assertEqual(self.kinds(world)[:len(calls)], calls)
                self.assertEqual(world.of("count") == [], change is guarded_only)

    def test_the_guard_gets_the_step(self):
        for attempts in (1, 2):
            with self.subTest(attempts=attempts):
                world, result = self.plays(attempts)
                self.assertStop(result, OK, "", 3 * attempts)
                self.assertEqual([call[1] for call in world.of("guard")], ["open", "go"] * attempts)

    def test_a_guard_stop_at_a_guarded_step(self):
        world = World(CARD)
        result = play(world, route_of("open", change=guarded_only), guard=lambda *_: (DATA, "none left"))
        self.assertStop(result, DATA, "open", 0)
        self.assertEqual((result.reason, world.inputs, world.calls[-1]), ("none left", [], ("guard", "open", 0)))

    def test_a_guard_stop_at_the_guarded_step_of_the_second_pass(self):
        asked = []

        def guard(step, battles):
            asked.append(step.id)
            return (DATA, "none left") if len(asked) >= 3 else None
        world, result = self.plays(2, guard=guard)
        self.assertStop(result, DATA, "open", 3)
        self.assertEqual((result.reason, result.battles), ("none left", 1))     # no note on an attempt

    def test_attempts_zero_taps_the_guarded_step_and_not_the_spending_one(self):
        world, result = self.plays(0)
        self.assertStop(result, OK, "go", 1)
        self.assertEqual(result.reason, "stopped before go as asked")
        self.assertEqual(([call[1] for call in world.of("guard")], world.inputs), (["open", "go"], [("tap", 40, 60)]))

    def test_the_screen_changes_while_the_guard_runs(self):
        for shown, code, reason in (
                (ENDED, SCREEN, "the screen changed before the tap of open: none of card shows"),
                ({**CARD, **SHOP}, PURCHASE, "forbidden: shop"), ({**CARD, **EMPTY}, SCREEN, "halt: empty"),
                ({**CARD, **MAIN}, SCREEN, "main already shows before the tap of open")):
            with self.subTest(reason=reason):
                world = World(CARD)
                world.during["guard"] = [becomes(shown)]
                result = play(world, route_of("open", change=guarded_only))
                self.assertStop(result, code, "open", 0)
                self.assertEqual((result.reason, self.kinds(world)), (reason, ["look", "guard", "look"]))

    def test_match_taps_the_point_of_the_look_after_the_guard(self):
        world = World(CARD, reactions=[becomes(MAIN)])
        world.during["guard"] = [becomes({"card": (41, 99)})]
        self.assertStop(play(world, route_of("open", change=guarded_only)), OK, "", 1)
        self.assertEqual(world.inputs, [("tap", 41, 99)])

    def test_the_age_is_that_of_the_look_after_the_guard(self):
        world = World(CARD, reactions=[becomes(MAIN)])
        world.cost["guard"] = 60
        self.assertStop(play(world, route_of("open", change=guarded_only)), OK, "", 1)
        world = World(CARD)
        world.during["guard"] = [lambda world: world.cost.update(look=3.1)]
        result = play(world, route_of("open", change=guarded_only))
        self.assertStop(result, DEVICE, "open", 0)
        self.assertIn("is 3.1 s old; the limit is 3 s", result.reason)
        self.assertEqual(world.inputs, [])

    def test_a_guarded_step_never_seen_does_not_ask(self):
        world = World()
        self.assertStop(play(world, route_of("open", change=guarded_only)), SCREEN, "open", 0)
        self.assertEqual(world.of("guard", "tap"), [])

    def test_no_guard_given(self):
        world = World(CARD, reactions=[becomes(MAIN)])
        result = macro.run(route_of("open", change=guarded_only), world, world, world, world, Limits())
        self.assertStop(result, OK, "", 1)
        self.assertEqual(self.kinds(world)[:2], ["look", "tap"])

    def test_a_halt_while_the_guard_runs(self):
        def halts(*_):
            raise Halt(130, "x")
        world = World(CARD)
        result = play(world, route_of("open", change=guarded_only), guard=halts)
        self.assertStop(result, 130, "open", 0)
        self.assertEqual((result.reason, world.inputs), ("x", []))


if __name__ == "__main__":
    unittest.main()
