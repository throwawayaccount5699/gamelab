"""ENV-4 part 3, step 12b: `tools.macro` (`Matcher`, `crop`, `check`) and the matcher child `tools/macro_runner.py`.

Synthetic only: the routes use invented screen names, the labels files are written here, and every image is drawn
here with Pillow in a temporary folder outside the repository (flat colours and plain shapes; nothing of the game).
Three groups:
- `crop` and `check` with a fake `Matcher` (no child, no OpenCV): every usage case and every count;
- `Matcher` over a stand-in child (this interpreter running a few lines written here): the protocol's failures;
- the real child under AdbAutoPlayer's interpreter, skipped when that interpreter is missing: a template cut with
  `crop` is found at its centre, a region and a threshold exclude it, and each bad request answers `ok: false`.
The last class reads the labelled screenshots of the work folder and asserts counts; it skips without them."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from gamelab import macro as routes
from tools import autoplay, capture_coverage, macro

REPO = Path(macro.REPO)
SMALL = (40, 60)    # the size of the made-up route's screenshots
REAL_INTERPRETER = autoplay.interpreter    # CheckBase puts a stand-in in its place

ROUTE = """\
route = "r"
mode = 94
size = [40, 60]
forbidden = ["shop"]
HALT

[screen.list]
any = ["own/list", "own/list_b"]
[screen.card]
any = ["own/card"]
[screen.team]
any = ["own/team"]
threshold = 0.8
region = [0.0, 0.0, 0.5, 0.25]
[screen.shop]
any = ["own/shop"]
MORE
[[step]]
id = "open"
expect = ["list"]
need = ["team"]
tap = "match"
then = ["card"]
"""


def route_text(more="", halt=""):
    return ROUTE.replace("MORE\n", more).replace("HALT\n", halt)


def png(path, size=SMALL, colour=(10, 20, 30)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path)
    return path


def interpreter_path():
    """AdbAutoPlayer's interpreter as `tools.autoplay.interpreter` picks it, or None when it is not there."""
    chosen = os.environ.get("GAMELAB_AUTOPLAY_PYTHON")
    return next((py for py in ((chosen,) if chosen else autoplay.BUNDLED_PYTHON) if Path(py).is_file()), None)


class FakeMatcher:
    """Stands in for `macro.Matcher`: shows what `shows` says for each file name, and records what it was asked."""
    shows = {}
    asked = []
    fail_at = None

    def __init__(self, templates=None, python=None):
        type(self).made = (templates, python)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def find(self, image_path, screens):
        name = Path(image_path).name
        type(self).asked.append((name, tuple(screen.name for screen in screens)))
        if name == self.fail_at:
            raise macro.MatcherError("the matcher child ended (exit 1)")
        return SMALL, {screen: (1, 2) for screen in self.shows.get(name, ())}


class NoMatcher:
    def __init__(self, *args, **kwargs):
        raise AssertionError("a usage problem must not start the matcher child")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.templates = self.dir / "templates"
        self.shots = self.dir / "shots"
        for target, value in ((macro, "templates_dir"), (macro, "shots_dir")):
            folder = self.templates if value == "templates_dir" else self.shots
            patch = mock.patch.object(target, value, lambda folder=folder: folder)
            patch.start()
            self.addCleanup(patch.stop)

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = macro.main([str(word) for word in argv])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()


# ------------------------------------------------------------------------------------------------------------ crop

class Crop(Base):
    def setUp(self):
        super().setUp()
        self.shot = self.dir / "shots" / "play" / "a.png"
        self.shot.parent.mkdir(parents=True)
        image = Image.new("RGB", macro.SIZE, (40, 40, 40))
        ImageDraw.Draw(image).rectangle((100, 200, 149, 229), fill=(250, 10, 10))
        image.save(self.shot)
        self.out = self.templates / "gamelab" / "patch.png"

    def refused(self, *argv):
        code, out, err = self.run_main("crop", *argv)
        self.assertEqual((code, out), (2, ""), err)
        return err

    def test_writes_the_rectangle_and_prints_one_line(self):
        code, out, err = self.run_main("crop", self.shot, "patch", 90, 195, 70, 40)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"template gamelab/patch: 70x40 from {self.shot}\n")
        with Image.open(self.out) as piece, Image.open(self.shot) as shot:
            self.assertEqual(piece.size, (70, 40))
            self.assertEqual(piece.convert("RGB").tobytes(), shot.crop((90, 195, 160, 235)).tobytes())

    def test_the_whole_image_and_one_pixel_at_the_far_corner_are_inside(self):
        self.assertEqual(self.run_main("crop", self.shot, "all", 0, 0, 1080, 1920)[0], 0)
        self.assertEqual(self.run_main("crop", self.shot, "corner", 1079, 1919, 1, 1)[0], 0)

    def test_a_name_outside_the_pattern_is_refused(self):
        for name in ("Patch", "a-b", "a/b", "a.b", "", "a b", "../x"):
            self.assertIn("NAME must match", self.refused(self.shot, name, 0, 0, 5, 5), name)
        self.assertFalse(self.templates.exists())

    def test_a_rectangle_outside_the_image_or_of_zero_size_is_refused(self):
        for box in ((1031, 0, 50, 10), (0, 1911, 10, 10), (1080, 0, 1, 1), (-1, 0, 5, 5), (0, -1, 5, 5),
                    (0, 0, 1081, 5)):
            self.assertIn("outside", self.refused(self.shot, "patch", *box), box)
        for box in ((5, 5, 0, 5), (5, 5, 5, 0), (5, 5, -3, 5)):
            self.assertIn("no area", self.refused(self.shot, "patch", *box), box)
        self.assertFalse(self.out.exists())

    def test_a_rectangle_that_is_not_whole_numbers_is_refused(self):
        code, out, _ = self.run_main("crop", self.shot, "patch", "1.5", 0, 5, 5)
        self.assertEqual((code, out), (2, ""))

    def test_a_missing_shot_is_refused(self):
        self.assertIn("no such file", self.refused(self.dir / "shots" / "play" / "none.png", "patch", 0, 0, 5, 5))

    def test_a_shot_of_another_size_is_refused(self):
        for size in ((720, 1280), (1920, 1080), (1080, 1919)):
            other = png(self.dir / "shots" / "play" / "other.png", size)
            self.assertIn(f"{size[0]}x{size[1]}, not a 1080x1920", self.refused(other, "patch", 0, 0, 5, 5))
        self.assertFalse(self.out.exists())

    def test_a_shot_that_is_not_an_image_is_refused(self):
        other = self.dir / "shots" / "play" / "text.png"
        other.write_text("not a picture\n", encoding="utf-8", newline="\n")
        self.assertIn("cannot be read as an image", self.refused(other, "patch", 0, 0, 5, 5))

    def test_an_existing_template_needs_force_and_is_left_as_it_was(self):
        self.assertEqual(self.run_main("crop", self.shot, "patch", 90, 195, 70, 40)[0], 0)
        before = self.out.read_bytes()
        self.assertIn("--force", self.refused(self.shot, "patch", 0, 0, 5, 5))
        self.assertEqual(self.out.read_bytes(), before)
        code, out, _ = self.run_main("crop", self.shot, "patch", 0, 0, 5, 5, "--force")
        self.assertEqual((code, out), (0, f"template gamelab/patch: 5x5 from {self.shot}\n"))
        with Image.open(self.out) as piece:
            self.assertEqual(piece.size, (5, 5))

    def test_a_shot_inside_the_repository_is_refused(self):
        # any file of the repository: the refusal comes before the file is opened
        self.assertIn("inside the repository", self.refused(REPO / "pyproject.toml", "patch", 0, 0, 5, 5))
        self.assertFalse(self.templates.exists())

    def test_an_output_inside_the_repository_is_refused_and_nothing_is_made(self):
        inside = REPO / "tests" / "no-such-templates"
        with mock.patch.object(macro, "templates_dir", lambda: inside):
            self.assertIn("inside the repository", self.refused(self.shot, "patch", 0, 0, 5, 5))
        self.assertFalse(inside.exists())

    def test_work_prefix_is_the_main_work_folder(self):
        with mock.patch.object(capture_coverage, "main_work", lambda: self.dir):
            self.assertEqual(macro._work_arg("WORK/shots/play/a.png"), self.shot)
            self.assertEqual(macro._work_arg("shots/play/a.png"), Path("shots/play/a.png"))
            code, out, _ = self.run_main("crop", "WORK/shots/play/a.png", "patch", 0, 0, 5, 5)
        self.assertEqual((code, out), (0, "template gamelab/patch: 5x5 from WORK/shots/play/a.png\n"))


# ----------------------------------------------------------------------------------------------------------- check

class CheckBase(Base):
    """A route of four screens, its template files, five shots in one folder and their labels."""
    LABELS = ("# made up\n"
              "\n"
              "play/a.png list team\n"
              "play/b.png card   # a comment after the labels\n"
              "play/c.png none\n"
              "play/d.png list team\n"
              "play/note.png skip\n")
    SHOWS = {"a.png": {"list", "team"}, "b.png": {"card"}, "c.png": set(), "d.png": {"team", "list"}}

    def setUp(self):
        super().setUp()
        self.route = self.dir / "r.toml"
        self.route.write_text(route_text(), encoding="utf-8", newline="\n")
        for name in ("list", "list_b", "card", "team", "shop"):
            png(self.templates / "own" / (name + ".png"), (4, 4))
        for name in "abcd":
            png(self.shots / "play" / (name + ".png"))
            png(self.shots / "play" / (name + ".s.png"), (20, 30))    # the small copies are not shots
        (self.shots / "play" / "note.png").write_bytes(b"not a screenshot of the client")
        self.labels = self.shots / "r" / "labels.txt"
        self.labels.parent.mkdir(parents=True)
        self.write(self.LABELS)
        FakeMatcher.shows = {name: set(shows) for name, shows in self.SHOWS.items()}
        FakeMatcher.asked = []
        FakeMatcher.fail_at = None
        for target, name, value in ((macro, "Matcher", FakeMatcher), (autoplay, "interpreter", lambda: "py")):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, text):
        self.labels.write_text(text, encoding="utf-8", newline="\n")

    def check(self, *more):
        return self.run_main("check", self.route, *more)


class CheckUsage(CheckBase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(macro, "Matcher", NoMatcher)
        patch.start()
        self.addCleanup(patch.stop)

    def refused(self, *more):
        code, out, err = self.check(*more)
        self.assertEqual((code, out), (2, ""), err)
        return err

    def test_every_missing_template_is_named(self):
        (self.templates / "own" / "list_b.png").unlink()
        (self.templates / "own" / "shop.png").unlink()
        err = self.refused()
        self.assertIn("template file missing", err)
        self.assertIn("own/list_b, own/shop", err)
        self.assertNotIn("own/card", err)

    def test_no_labels_file(self):
        self.labels.unlink()
        self.assertIn("no labels file", self.refused())
        self.assertIn("no labels file", self.refused("--labels", self.dir / "elsewhere.txt"))

    def test_an_empty_labels_file(self):
        for text in ("", "\n\n", "# only a comment\n   \n"):
            self.write(text)
            self.assertIn("lists no shot", self.refused())

    def test_a_line_with_an_unknown_screen(self):
        self.write(self.LABELS + "play/d2.png list cart\n")
        self.assertIn("line 8: 'cart' is not a screen of the route r", self.refused())

    def test_a_path_twice(self):
        self.write(self.LABELS + "play/a.png list team\n")
        self.assertIn("play/a.png is listed twice", self.refused())
        self.write(self.LABELS + "play/../play/a.png none\n")    # the same file, written another way
        self.assertIn("is listed twice", self.refused())

    def test_none_or_skip_beside_another_label(self):
        for labels, word in (("none list", "none"), ("list none", "none"), ("skip card", "skip"),
                             ("none skip", "none")):
            self.write(f"play/a.png {labels}\n")
            self.assertIn(f"{word} stands alone", self.refused(), labels)

    def test_a_path_with_no_label(self):
        self.write("play/a.png\n")
        self.assertIn("play/a.png has no label", self.refused())

    def test_a_path_outside_the_shots_folder(self):
        outside = png(self.dir / "outside.png")
        for path in ("../outside.png", str(outside), "play/../../outside.png", "."):
            self.write(f"{path} none\n")
            self.assertIn("is outside", self.refused(), path)

    def test_a_listed_file_that_does_not_exist(self):
        for label in ("list", "none", "skip"):
            self.write(f"play/zz.png {label}\n")
            self.assertIn("play/zz.png does not exist", self.refused(), label)

    def test_a_shot_of_another_size_that_is_not_skip(self):
        png(self.shots / "play" / "wide.png", (60, 40))
        self.write(self.LABELS + "play/wide.png none\n")
        self.assertIn("play/wide.png is 60x40, not 40x60, and not skip", self.refused())
        self.write(self.LABELS + "play/a.s.png list\n")
        self.assertIn("play/a.s.png is 20x30, not 40x60", self.refused())
        self.write("play/note.png none\n")
        self.assertIn("play/note.png is not an image, not 40x60", self.refused())

    def test_the_interpreter_missing_gives_its_own_message(self):
        gone = str(self.dir / "no-python")
        with mock.patch.object(autoplay, "interpreter", REAL_INTERPRETER), \
                mock.patch.dict(os.environ, {"GAMELAB_AUTOPLAY_PYTHON": gone}):
            err = self.refused()
        self.assertIn("no Python with AdbAutoPlayer's dependencies: set GAMELAB_AUTOPLAY_PYTHON", err)

    def test_a_route_that_is_missing_or_does_not_load(self):
        code, out, err = self.run_main("check", "no_such_route")
        self.assertEqual((code, out), (2, ""))
        self.assertIn(str(Path("tools", "macros", "no_such_route.toml")), err)
        self.route.write_text(route_text().replace('need = ["team"]', 'need = ["shop"]'), encoding="utf-8",
                              newline="\n")
        self.assertIn("r.toml: step 'open': need names 'shop'", self.refused())

    def test_a_screen_named_like_a_label_word(self):
        for word in ("none", "skip"):
            png(self.templates / "own" / (word + ".png"), (4, 4))
            self.route.write_text(route_text(more=f'[screen.{word}]\nany = ["own/{word}"]\n'), encoding="utf-8",
                                  newline="\n")
            self.assertIn(f"a screen is called '{word}'", self.refused())

    def test_no_route_argument(self):
        code, out, _ = self.run_main("check")
        self.assertEqual((code, out), (2, ""))


class CheckCounts(CheckBase):
    def test_all_shots_as_labelled(self):
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ""))
        # the forbidden screen has no shot: printed, and it does not fail
        self.assertEqual(out, "recognised: 4 of 4 labelled shots; wrong hits: 0; missed: 0\n"
                              "screens with no shot: 1 (shop)\n")
        # one find per shot that is not skip, each with every screen of the route; the .s.png copies are not shots
        self.assertEqual(FakeMatcher.asked, [(name + ".png", ("list", "card", "team", "shop")) for name in "abcd"])
        self.assertEqual(FakeMatcher.made, (self.templates, "py"))

    def test_every_screen_with_a_shot_prints_one_line(self):
        png(self.shots / "play" / "e.png")
        self.write(self.LABELS + "play/e.png shop\n")
        FakeMatcher.shows["e.png"] = {"shop"}
        self.assertEqual(self.check(), (0, "recognised: 5 of 5 labelled shots; wrong hits: 0; missed: 0\n", ""))

    def test_the_labels_option_and_its_work_prefix(self):
        other = self.dir / "other" / "labels.txt"
        other.parent.mkdir()
        other.write_text("play/c.png none\n", encoding="utf-8", newline="\n")
        with mock.patch.object(capture_coverage, "main_work", lambda: self.dir):
            code, out, _ = self.check("--labels", "WORK/other/labels.txt")
        self.assertEqual(code, 1)    # one shot, and no screen has one
        self.assertEqual(out.splitlines()[0], "recognised: 1 of 1 labelled shots; wrong hits: 0; missed: 0")
        self.assertEqual(out.splitlines()[1], "screens with no shot: 4 (list, card, team, shop)")

    def test_one_extra_screen_on_one_shot(self):
        FakeMatcher.shows["a.png"].add("card")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out, "recognised: 3 of 4 labelled shots; wrong hits: 1; missed: 0\n"
                              "screens with no shot: 1 (shop)\n"
                              "  play/a.png: shows list, card, team; labelled list, team\n")

    def test_one_labelled_screen_not_showing(self):
        FakeMatcher.shows["d.png"].discard("team")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out, "recognised: 3 of 4 labelled shots; wrong hits: 0; missed: 1\n"
                              "screens with no shot: 1 (shop)\n"
                              "  play/d.png: shows list; labelled list, team\n")

    def test_a_none_shot_with_a_hit_is_a_wrong_hit(self):
        FakeMatcher.shows["c.png"] = {"shop"}
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        # the forbidden screen shows, but on no shot labelled with it: it still has no shot
        self.assertEqual(out, "recognised: 3 of 4 labelled shots; wrong hits: 1; missed: 0\n"
                              "screens with no shot: 1 (shop)\n"
                              "  play/c.png: shows shop; labelled none\n")

    def test_a_shot_that_shows_nothing_and_one_that_shows_another_screen(self):
        FakeMatcher.shows["b.png"] = set()
        FakeMatcher.shows["a.png"] = {"card"}
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out, "recognised: 2 of 4 labelled shots; wrong hits: 1; missed: 3\n"
                              "screens with no shot: 2 (card, shop)\n"
                              "  play/a.png: shows card; labelled list, team\n"
                              "  play/b.png: shows nothing; labelled card\n")

    def test_a_screen_of_a_step_with_no_shot(self):
        # `card` is the step's `then`: every shot is as labelled, and still the check fails
        self.write(self.LABELS.replace("play/b.png card", "play/b.png none"))
        FakeMatcher.shows["b.png"] = set()
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out, "recognised: 4 of 4 labelled shots; wrong hits: 0; missed: 0\n"
                              "screens with no shot: 2 (card, shop)\n")

    def test_a_need_screen_with_no_shot(self):
        # [C1]: `team` is only the step's `need`
        self.write(self.LABELS.replace(" team", ""))
        for name in "ad":
            FakeMatcher.shows[name + ".png"] = {"list"}
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out, "recognised: 4 of 4 labelled shots; wrong hits: 0; missed: 0\n"
                              "screens with no shot: 2 (team, shop)\n")

    def test_a_halt_screen_and_a_screen_no_step_names_with_no_shot(self):
        for word, halt in (("stop", 'halt = ["stop"]\n'), ("spare", "")):
            png(self.templates / "own" / (word + ".png"), (4, 4))
            self.route.write_text(route_text(more=f'[screen.{word}]\nany = ["own/{word}"]\n', halt=halt),
                                  encoding="utf-8", newline="\n")
            code, out, _ = self.check()
            self.assertEqual(code, 1, word)
            self.assertEqual(out.splitlines()[1], f"screens with no shot: 2 (shop, {word})")

    def test_an_unlabelled_png_beside_a_labelled_one(self):
        png(self.shots / "play" / "new.png")
        png(self.shots / "play" / "new.s.png", (20, 30))
        png(self.shots / "play" / ".hidden.png")
        png(self.shots / "elsewhere" / "far.png")    # not a labelled folder
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(out, "recognised: 4 of 4 labelled shots; wrong hits: 0; missed: 0\n"
                              "screens with no shot: 1 (shop)\n"
                              "unlabelled shots in the labelled folders: 1\n")

    def test_eleven_failing_shots_print_ten_lines_and_one_more(self):
        lines = []
        for number in range(11):
            png(self.shots / "play" / f"x{number:02}.png")
            lines.append(f"play/x{number:02}.png list\n")
            FakeMatcher.shows[f"x{number:02}.png"] = {"card"}
        self.write(self.LABELS + "".join(lines))
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        printed = out.splitlines()
        self.assertEqual(printed[0], "recognised: 4 of 15 labelled shots; wrong hits: 11; missed: 11")
        self.assertEqual(printed[2:12], [f"  play/x{number:02}.png: shows card; labelled list" for number in range(10)])
        self.assertEqual(printed[12:], ["+1 more"])

    def test_ten_failing_shots_print_no_more_line(self):
        for name in "abcd":
            FakeMatcher.shows[name + ".png"] = {"shop"}
        self.write(self.LABELS + "".join(f"play/y{number}.png none\n" for number in range(6)))
        for number in range(6):
            png(self.shots / "play" / f"y{number}.png")
            FakeMatcher.shows[f"y{number}.png"] = {"list"}
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(len(out.splitlines()), 2 + 10)
        self.assertNotIn("more", out)

    def test_a_matcher_failure_stops_with_the_shot(self):
        FakeMatcher.fail_at = "b.png"
        code, out, err = self.check()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("matcher at play/b.png: the matcher child ended (exit 1)", err)
        self.assertEqual([name for name, _ in FakeMatcher.asked], ["a.png", "b.png"])


# -------------------------------------------------------------------------------------- Matcher, a stand-in child

STAND_IN = """\
import json, os, sys
mode = os.environ["STAND_IN"]
if mode == "dies_first":
    sys.exit(3)
print("hello" if mode == "garbage" else json.dumps({"ready": mode != "not_ready"}), flush=True)
for line in sys.stdin:
    request = json.loads(line)
    with open(os.environ["STAND_IN_LOG"], "a", encoding="utf-8", newline="\\n") as log:
        log.write(line)
    if mode == "dies_on_request":
        sys.exit(4)
    if mode == "refuses" and request["image"].endswith("bad.png"):
        answer = {"ok": False, "error": "image bad.png: not an image"}
    else:
        hits = {t["name"]: None for t in request["templates"]}
        for number, name in enumerate(n for n in hits if not n.startswith("card ")):
            hits[name] = {"x": 10 + number, "y": 20 + number, "confidence": 0.9 + number / 100}
        answer = {"ok": True, "size": [40, 60], "hits": hits}
    print(json.dumps(answer), flush=True)
"""


class MatcherOverAStandIn(unittest.TestCase):
    """`Matcher` with this interpreter running the lines above in place of tools/macro_runner.py."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        script = self.dir / "stand_in.py"
        script.write_text(STAND_IN, encoding="utf-8", newline="\n")
        self.log = self.dir / "requests.txt"
        patch = mock.patch.object(macro, "RUNNER", script)
        patch.start()
        self.addCleanup(patch.stop)
        self.route = routes.loads(route_text(), "r")

    def matcher(self, mode):
        with mock.patch.dict(os.environ, {"STAND_IN": mode, "STAND_IN_LOG": str(self.log)}):
            made = macro.Matcher(self.dir / "templates", sys.executable)
        self.addCleanup(made.close)
        return made

    def test_find_sends_every_template_and_returns_the_best_one_per_screen(self):
        made = self.matcher("good")
        size, shown = made.find(self.dir / "shot.png", self.route.screens)
        self.assertEqual(size, (40, 60))
        # list has two templates that hit: the second has the higher confidence; card's template does not hit
        self.assertEqual(shown, {"list": (11, 21), "team": (12, 22), "shop": (13, 23)})
        request = json.loads(self.log.read_text(encoding="utf-8"))
        self.assertEqual(request["op"], "find")
        self.assertEqual(request["image"], str(self.dir / "shot.png"))
        self.assertEqual(request["templates"], [
            {"name": "list own/list", "path": str(self.dir / "templates" / "own" / "list.png"), "threshold": 0.9,
             "region": None},
            {"name": "list own/list_b", "path": str(self.dir / "templates" / "own" / "list_b.png"),
             "threshold": 0.9, "region": None},
            {"name": "card own/card", "path": str(self.dir / "templates" / "own" / "card.png"), "threshold": 0.9,
             "region": None},
            {"name": "team own/team", "path": str(self.dir / "templates" / "own" / "team.png"), "threshold": 0.8,
             "region": [0.0, 0.0, 0.5, 0.25]},
            {"name": "shop own/shop", "path": str(self.dir / "templates" / "own" / "shop.png"), "threshold": 0.9,
             "region": None}])
        self.assertEqual(made.close(), 0)

    def test_a_screen_asked_twice_is_sent_once(self):
        made = self.matcher("good")
        screen = self.route.screens[1]
        self.assertEqual(made.find(self.dir / "shot.png", [screen, screen]), ((40, 60), {}))
        self.assertEqual(len(json.loads(self.log.read_text(encoding="utf-8"))["templates"]), 1)

    def test_a_child_that_dies_before_ready_raises(self):
        with self.assertRaisesRegex(macro.MatcherError, "the matcher child ended"):
            self.matcher("dies_first")

    def test_a_child_that_does_not_say_ready_raises(self):
        with self.assertRaisesRegex(macro.MatcherError, "did not say ready"):
            self.matcher("not_ready")
        with self.assertRaisesRegex(macro.MatcherError, "not JSON"):
            self.matcher("garbage")

    def test_a_child_that_dies_on_a_request_raises_and_so_does_the_next_find(self):
        made = self.matcher("dies_on_request")
        with self.assertRaisesRegex(macro.MatcherError, "the matcher child ended"):
            made.find(self.dir / "shot.png", self.route.screens)
        made.child.wait(timeout=10)
        with self.assertRaisesRegex(macro.MatcherError, r"the matcher child ended \(exit 4\)"):
            made.find(self.dir / "shot.png", self.route.screens)

    def test_an_answer_that_is_not_ok_raises_with_its_text(self):
        made = self.matcher("refuses")
        with self.assertRaisesRegex(macro.MatcherError, "image bad.png: not an image"):
            made.find(self.dir / "bad.png", self.route.screens)
        self.assertEqual(made.find(self.dir / "shot.png", self.route.screens[1:2]), ((40, 60), {}))

    def test_the_child_gets_the_vendored_package_and_no_user_site_and_starts_outside_the_repository(self):
        script = self.dir / "env.py"
        script.write_text("import json, os\n"
                          "print(json.dumps({'ready': True}), flush=True)\n"
                          "input()\n"
                          "print(json.dumps({'ok': True, 'size': [1, 1], 'hits': {}, 'env': [os.environ['PYTHONPATH'], "
                          "os.environ['PYTHONNOUSERSITE'], os.getcwd()]}), flush=True)\n",
                          encoding="utf-8", newline="\n")
        with mock.patch.object(macro, "RUNNER", script):
            made = macro.Matcher(self.dir, sys.executable)
        self.addCleanup(made.close)
        pythonpath, no_user_site, cwd = made.ask({"op": "find"})["env"]
        self.assertEqual((pythonpath, no_user_site), (str(REPO / "third_party"), "1"))
        self.assertNotIn(REPO, (Path(cwd).resolve(), *Path(cwd).resolve().parents))

    def test_the_default_templates_folder_and_file_names(self):
        with mock.patch.object(capture_coverage, "main_work", lambda: self.dir), \
                mock.patch.dict(os.environ, {"STAND_IN": "good", "STAND_IN_LOG": str(self.log)}):
            made = macro.Matcher(python=sys.executable)
            self.addCleanup(made.close)
            folder = self.dir / "adbautoplayer" / "games" / "afk_journey" / "templates"
            self.assertEqual(macro.templates_dir(), folder)
            self.assertEqual(made.template_path("gamelab/some_name"), folder / "gamelab" / "some_name.png")
            self.assertEqual(macro.shots_dir(), self.dir / "macros" / "shots")
            self.assertEqual(macro.missing_templates(self.route, folder),
                             ["own/list", "own/list_b", "own/card", "own/team", "own/shop"])


# ------------------------------------------------------------------------------------------------- the real child

def drawn_shot(path, lined=False):
    """A 1080x1920 picture with one distinct patch around (600, 1300), and other shapes elsewhere."""
    image = Image.new("RGB", macro.SIZE, (60, 70, 80))
    draw = ImageDraw.Draw(image)
    draw.rectangle((100, 150, 400, 300), fill=(200, 200, 40))
    draw.ellipse((700, 400, 900, 700), fill=(30, 160, 220))
    draw.rectangle((200, 800, 900, 1000), fill=(120, 40, 160))
    draw.rectangle((560, 1270, 640, 1330), fill=(240, 240, 240))    # the patch: a light box,
    draw.ellipse((575, 1280, 605, 1320), fill=(220, 30, 30))        # a red ellipse
    draw.polygon(((615, 1320), (635, 1320), (625, 1280)), fill=(20, 120, 40))    # and a green triangle
    if lined:
        draw.line((560, 1300, 640, 1300), fill=(0, 0, 0), width=4)
    image.save(path)
    return path


PATCH = (550, 1260, 100, 80)          # x, y, w, h of the crop: the patch and a margin
CENTRE = (600, 1300)
DOT_SHAPE = (200, 900, 300, 1000)     # the ellipse of the second picture
DOT = (190, 890, 120, 120)            # its crop
DOT_CENTRE = (250, 950)


class RealChild(Base):
    """The child under AdbAutoPlayer's interpreter, on pictures drawn here. Skipped when the interpreter is missing."""

    def setUp(self):
        super().setUp()
        self.python = interpreter_path()
        if self.python is None:
            self.skipTest("needs AdbAutoPlayer's interpreter (GAMELAB_AUTOPLAY_PYTHON)")
        (self.dir / "shots" / "play").mkdir(parents=True)
        self.shot = drawn_shot(self.dir / "shots" / "play" / "drawn.png")
        code, _, err = self.run_main("crop", self.shot, "patch", *PATCH)
        self.assertEqual(code, 0, err)
        self.matcher = macro.Matcher(self.templates, self.python)
        self.addCleanup(self.matcher.close)

    def screen(self, region=None, threshold=0.9, template="gamelab/patch"):
        return routes.Screen("patch", (template,), threshold, region)

    def entry(self, **changes):
        return {"name": "t", "path": str(self.templates / "gamelab" / "patch.png"), "threshold": 0.9, "region": None,
                **changes}

    def plain_shot(self):
        """A second picture: the patch painted over, and a yellow dot elsewhere."""
        other = drawn_shot(self.dir / "shots" / "play" / "plain.png")
        with Image.open(other) as image:
            ImageDraw.Draw(image).rectangle((540, 1250, 660, 1350), fill=(60, 70, 80))
            ImageDraw.Draw(image).ellipse(DOT_SHAPE, fill=(250, 250, 0))
            image.save(other)
        return other

    def say(self, line):
        """One raw line to the child, and its answer."""
        self.matcher.child.stdin.write(line + "\n")
        self.matcher.child.stdin.flush()
        return json.loads(self.matcher.child.stdout.readline())

    def refusal(self, request):
        answer = self.say(json.dumps(request))
        self.assertIs(answer["ok"], False, answer)
        self.assertEqual(sorted(answer), ["error", "ok"])
        return answer["error"]

    def test_a_template_cut_with_crop_is_found_at_the_patch_centre(self):
        self.assertEqual(self.matcher.find(self.shot, [self.screen()]), (macro.SIZE, {"patch": CENTRE}))
        answer = self.matcher.ask({"op": "find", "image": str(self.shot), "templates": [self.entry()]})
        self.assertEqual(answer["size"], [1080, 1920])
        self.assertEqual((answer["hits"]["t"]["x"], answer["hits"]["t"]["y"]), CENTRE)
        self.assertGreater(answer["hits"]["t"]["confidence"], 0.99)
        self.assertLessEqual(answer["hits"]["t"]["confidence"], 1.0)

    def test_a_region_that_holds_the_patch_gives_the_same_centre(self):
        for region in ((0.5, 0.6, 1.0, 0.75), (0.25, 0.5, 0.75, 1.0), (0.0, 0.0, 1.0, 1.0),
                       (550 / 1080, 1260 / 1920, 650 / 1080, 1340 / 1920)):    # the last: exactly the template
            self.assertEqual(self.matcher.find(self.shot, [self.screen(region)])[1], {"patch": CENTRE}, region)

    def test_a_region_that_excludes_the_patch_returns_null(self):
        for region in ([0.0, 0.0, 1.0, 0.5], [0.0, 0.0, 0.5, 1.0], [0.0, 0.7, 1.0, 1.0]):
            answer = self.matcher.ask({"op": "find", "image": str(self.shot),
                                       "templates": [self.entry(region=region)]})
            self.assertEqual(answer, {"ok": True, "size": [1080, 1920], "hits": {"t": None}}, region)
            self.assertEqual(self.matcher.find(self.shot, [self.screen(tuple(region))])[1], {})

    def test_a_region_smaller_than_the_template_answers_not_ok(self):
        for region in ([0.5, 0.6, 0.55, 0.75], [0.5, 0.65, 1.0, 0.68]):
            error = self.refusal({"op": "find", "image": str(self.shot), "templates": [self.entry(region=region)]})
            self.assertIn("100x80 is larger than its region", error)
        with self.assertRaisesRegex(macro.MatcherError, "larger than its region"):
            self.matcher.find(self.shot, [self.screen((0.5, 0.6, 0.55, 0.75))])
        # and so does a template larger than the image, with no region
        tiny = png(self.dir / "shots" / "tiny.png", (50, 50))
        self.assertIn("larger than its region, 50x50",
                      self.refusal({"op": "find", "image": str(tiny), "templates": [self.entry()]}))
        self.assertEqual(sorted(Path(tempfile.gettempdir(), "debug").glob("validate_template_size*")), [])

    def test_the_best_match_counts_only_at_or_above_the_threshold(self):
        lined = drawn_shot(self.dir / "shots" / "lined.png", lined=True)
        low = self.matcher.ask({"op": "find", "image": str(lined), "templates": [self.entry(threshold=0.5)]})
        hit = low["hits"]["t"]
        self.assertEqual((hit["x"], hit["y"]), CENTRE)
        self.assertTrue(0.5 < hit["confidence"] < 0.99, hit)
        for threshold, shows in ((hit["confidence"] - 0.005, True), (hit["confidence"] + 0.005, False)):
            answer = self.matcher.ask({"op": "find", "image": str(lined),
                                       "templates": [self.entry(threshold=threshold)]})
            self.assertEqual(answer["hits"]["t"] is not None, shows, threshold)
        # a whole-number threshold of 1 is 100%, not AdbAutoPlayer's 1%
        answer = self.matcher.ask({"op": "find", "image": str(lined), "templates": [self.entry(threshold=1)]})
        self.assertIsNone(answer["hits"]["t"])

    def test_a_screen_shows_when_any_of_its_templates_hits(self):
        other = self.plain_shot()
        self.assertEqual(self.run_main("crop", other, "dot", *DOT)[0], 0)
        screen = routes.Screen("either", ("gamelab/dot", "gamelab/patch"), 0.9, None)
        self.assertEqual(self.matcher.find(self.shot, [screen])[1], {"either": CENTRE})
        self.assertEqual(self.matcher.find(other, [screen])[1], {"either": DOT_CENTRE})
        both = drawn_shot(self.dir / "shots" / "play" / "both.png")
        with Image.open(both) as image:
            ImageDraw.Draw(image).ellipse(DOT_SHAPE, fill=(250, 250, 0))
            image.save(both)
        screens = [routes.Screen("dot", ("gamelab/dot",)), routes.Screen("patch", ("gamelab/patch",))]
        self.assertEqual(self.matcher.find(both, screens)[1], {"dot": DOT_CENTRE, "patch": CENTRE})

    def test_a_template_made_again_is_read_again(self):
        self.assertEqual(self.matcher.find(self.shot, [self.screen()])[1], {"patch": CENTRE})
        file = self.templates / "gamelab" / "patch.png"
        before = file.stat().st_mtime_ns
        self.assertEqual(self.run_main("crop", self.shot, "patch", 650, 380, 300, 340, "--force")[0], 0)
        os.utime(file, ns=(before + 2_000_000_000, before + 2_000_000_000))
        self.assertEqual(self.matcher.find(self.shot, [self.screen()])[1], {"patch": (800, 550)})

    def test_an_image_or_a_template_that_cannot_be_read_answers_not_ok(self):
        text = self.dir / "shots" / "text.png"
        text.write_text("not a picture\n", encoding="utf-8", newline="\n")
        empty = self.dir / "shots" / "empty.png"
        empty.write_bytes(b"")
        for image in (self.dir / "shots" / "none.png", text, empty, self.dir):
            error = self.refusal({"op": "find", "image": str(image), "templates": [self.entry()]})
            self.assertTrue(error.startswith("image "), error)
        for path in (self.templates / "gamelab" / "none.png", text, empty):
            error = self.refusal({"op": "find", "image": str(self.shot), "templates": [self.entry(path=str(path))]})
            self.assertTrue(error.startswith("template "), error)
        # the child is still there
        self.assertEqual(self.matcher.find(self.shot, [self.screen()])[1], {"patch": CENTRE})

    def test_an_unknown_op_a_line_that_is_not_json_and_a_bad_request_answer_not_ok(self):
        self.assertIn("unknown op 'tap'", self.refusal({"op": "tap", "x": 1, "y": 2}))
        self.assertIn("unknown op 'screenshot'", self.refusal({"op": "screenshot"}))
        self.assertIn("unknown op None", self.refusal({"image": str(self.shot)}))
        for line in ("find", "{", "", "[1, 2]", '"find"'):
            answer = self.say(line)
            self.assertIs(answer["ok"], False, line)
            self.assertIn("not JSON" if line in ("find", "{", "") else "not a JSON object", answer["error"])
        good = {"op": "find", "image": str(self.shot)}
        for templates in ("x", [1], [self.entry(name=5)], [self.entry(path=None)], [self.entry(), self.entry()],
                          [self.entry(threshold="0.9")], [self.entry(threshold=0)], [self.entry(threshold=1.5)],
                          [self.entry(threshold=True)], [self.entry(region=[0, 0, 1])],
                          [self.entry(region=[0.5, 0, 0.5, 1])], [self.entry(region=[0, 0, 1, 1.5])],
                          [self.entry(region="all")]):
            self.refusal({**good, "templates": templates})
        self.refusal({"op": "find", "templates": [self.entry()]})
        self.assertEqual(self.matcher.find(self.shot, [self.screen()])[1], {"patch": CENTRE})

    def test_no_templates_still_answers_the_size(self):
        self.assertEqual(self.matcher.find(self.shot, []), (macro.SIZE, {}))

    def test_end_of_input_ends_the_child_with_exit_0(self):
        self.assertEqual(self.matcher.close(), 0)

    def test_the_child_imports_no_device_or_game_module(self):
        code = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport macro_runner\nmacro_runner.Runner()\n"
                "print(' '.join(sorted(name for name in sys.modules if name.startswith('adb_auto_player'))))\n")
        env = {**os.environ, "PYTHONPATH": str(REPO / "third_party"), "PYTHONNOUSERSITE": "1"}
        run = subprocess.run([self.python, "-c", code, str(REPO / "tools")], env=env, capture_output=True, text=True,
                             timeout=120, cwd=tempfile.gettempdir())
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        loaded = run.stdout.split()
        self.assertIn("adb_auto_player.template_matching.template_matcher", loaded)
        for package in ("device", "games", "game"):
            prefix = "adb_auto_player." + package
            self.assertEqual([name for name in loaded if name == prefix or name.startswith(prefix + ".")], [])

    def test_check_with_the_real_child(self):
        """`check` end to end: two drawn screens, each shot shows its own."""
        other = self.plain_shot()
        self.assertEqual(self.run_main("crop", other, "dot", *DOT)[0], 0)
        route = self.dir / "two.toml"
        route.write_text('route = "two"\nmode = 94\nsize = [1080, 1920]\nforbidden = []\n'
                         '[screen.patch]\nany = ["gamelab/patch"]\nregion = [0.4, 0.6, 0.7, 0.75]\n'
                         '[screen.dot]\nany = ["gamelab/dot"]\n'
                         '[[step]]\nid = "wait"\nexpect = ["patch"]\n', encoding="utf-8", newline="\n")
        labels = self.dir / "shots" / "two" / "labels.txt"
        labels.parent.mkdir()
        labels.write_text("play/drawn.png patch\nplay/plain.png dot\n", encoding="utf-8", newline="\n")
        self.assertEqual(self.run_main("check", route),
                         (0, "recognised: 2 of 2 labelled shots; wrong hits: 0; missed: 0\n", ""))
        labels.write_text("play/drawn.png patch dot\nplay/plain.png none\n", encoding="utf-8", newline="\n")
        code, out, _ = self.run_main("check", route)
        self.assertEqual(code, 1)
        self.assertEqual(out, "recognised: 0 of 2 labelled shots; wrong hits: 1; missed: 1\n"
                              "screens with no shot: 1 (dot)\n"
                              "  play/drawn.png: shows patch; labelled patch, dot\n"
                              "  play/plain.png: shows dot; labelled none\n")


# ------------------------------------------------------------------------------------- the recorded plays (WORK)

LABEL_WORDS = ("none", "skip")
PLAY_ROUTE = "dream-hunt-replay"


class RecordedPlays(unittest.TestCase):
    """The labelled screenshots of the work folder: counts only. Skipped without them."""

    def setUp(self):
        self.shots = macro.shots_dir()
        self.labels = self.shots / PLAY_ROUTE / "labels.txt"
        if not self.labels.is_file():
            self.skipTest(f"needs the labelled screenshots of the work folder ({self.labels})")
        words = []
        for line in self.labels.read_text(encoding="utf-8").splitlines():
            words += line.split("#", 1)[0].split()[1:]
        names = [word for word in dict.fromkeys(words) if word not in LABEL_WORDS]
        # a route made here whose screens are the label words of the file; the real route comes with step 12c
        self.route = routes.loads(
            'route = "labels"\nmode = 94\nsize = [1080, 1920]\nforbidden = []\n'
            + "".join(f'[screen.{name}]\nany = ["own/{name}"]\n' for name in names)
            + f'[[step]]\nid = "wait"\nexpect = ["{names[0]}"]\n', "labels")

    def test_every_shot_of_the_labelled_folders_has_one_line(self):
        rows = macro.read_labels(self.labels, self.route, self.shots)    # every listed shot exists and has the size
        self.assertEqual(macro.unlabelled(rows), 0)
        files = [path for folder in dict.fromkeys(file.parent for _, file, _ in rows)
                 for path in folder.glob("*.png") if not path.name.endswith(".s.png")
                 and not path.name.startswith(".")]
        self.assertEqual(len(rows), len(files))
        self.assertGreater(sum(1 for _, _, labels in rows if labels is not None), 0)

    def test_the_buttons_of_the_formation_screen_are_told_apart_on_a_sample(self):
        """AdbAutoPlayer's own `next` and `battle/battle` on the first shots labelled with each button."""
        python = interpreter_path()
        templates = macro.templates_dir()
        pair = {"prepare_next": "next", "prepare_battle": "battle/battle"}
        if python is None or any(not Path(templates, name + ".png").is_file() for name in pair.values()):
            self.skipTest("needs AdbAutoPlayer's interpreter and its templates in the work folder")
        rows = macro.read_labels(self.labels, self.route, self.shots)
        sample = []
        for screen in pair:
            sample += [(file, screen) for _, file, labels in rows if labels is not None and screen in labels][:3]
        if len(sample) < 2 * 3:
            self.skipTest("needs three shots labelled with each button")
        screens = [routes.Screen(screen, (template,), 0.8, None) for screen, template in pair.items()]
        with macro.Matcher(templates, python) as matcher:
            right = sum(1 for file, screen in sample if set(matcher.find(file, screens)[1]) == {screen})
        self.assertEqual(right, len(sample), f"recognised {right} of {len(sample)} sampled shots")


if __name__ == "__main__":
    unittest.main()
