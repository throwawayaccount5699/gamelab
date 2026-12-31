"""gamelab/web/ui.py: a document in, a whole page or an error out, whatever happens to the Node child."""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from gamelab.web import server, ui

ROOT = Path(__file__).resolve().parent.parent
SHELL = {"audience": "site", "hosted": False, "current": "/", "section": "/", "banners": []}


def doc(message="No such page.", **more):
    return {"page": "NotFound", "title": "Not found", "props": {"message": message}, **more}


class Request(unittest.TestCase):
    """What a page is told about the request. Needs no Node."""

    def shell(self, app, path):
        with ui.request(app, path), mock.patch.object(ui._RENDERER, "render", side_effect=lambda d: d["shell"]):
            return ui.render(doc())

    def test_the_shell_follows_from_the_app_and_the_path(self):
        site = types.SimpleNamespace(banners=["Old cache."])
        self.assertEqual(self.shell(site, "/lore"), {"audience": "site", "hosted": False, "current": "/lore", "section": "/lore", "banners": ["Old cache."]})
        public = types.SimpleNamespace(banners=(), hosted="2026-12-31", public=True)
        self.assertEqual(self.shell(public, "/"), {"audience": "public", "hosted": True, "current": "/", "section": "/", "banners": []})

    def test_every_page_belongs_to_one_entry_of_the_navigation(self):
        for entry, paths in {"/": ("/",), "/lines": ("/lines", "/line/1", "/stage/2"), "/today": ("/today",), "/upgrades": ("/upgrades",), "/account": ("/account",),
                             "/modes": ("/modes", "/modes/one/two"), "/heroes": ("/heroes", "/hero/1"), "/stats": ("/stats",),
                             "/synergy": ("/synergy",), "/guide": ("/guide",), "/glossary": ("/glossary",),
                             "/lore": ("/lore", "/lore/cases", "/lore/unlisted/1"),
                             "": ("", "/search", "/404", "/nothing-here", "/heroesx", "/lines-of-old")}.items():
            for path in paths:
                self.assertEqual(ui.section(path), entry, path)

    def test_a_document_may_name_its_own_banners(self):
        with ui.request(types.SimpleNamespace(banners=["Old cache."]), "/x"), \
                mock.patch.object(ui._RENDERER, "render", side_effect=lambda d: (d["shell"]["banners"], "banners" in d)):
            self.assertEqual(ui.render(doc(banners=("Mine.",))), (["Mine."], False))
            self.assertEqual(ui.render(doc()), (["Old cache."], False))

    def test_the_request_ends_with_its_block_and_belongs_to_one_thread(self):
        seen = []
        with mock.patch.object(ui._RENDERER, "render", side_effect=lambda d: seen.append(d["shell"]["audience"])):
            with ui.request(types.SimpleNamespace(banners=(), public=True), "/lore"):
                other = threading.Thread(target=ui.render, args=(doc(),))
                other.start()
                other.join()
                ui.render(doc())
            ui.render(doc())
        self.assertEqual(seen, ["site", "public", "site"])


class Unsendable(unittest.TestCase):
    """A value that is no JSON is named by its path before anything is sent. Needs no Node."""

    def test_the_error_names_the_page_and_the_path(self):
        for value, path in (({"a": [1, {"b": Path("x")}]}, r"doc\.props\.message\.a\[1\]\.b: PosixPath"),
                            (float("nan"), r"doc\.props\.message: nan"), ({(1, 2): 3}, r"doc\.props\.message: a key that is no text")):
            with self.assertRaisesRegex(ui.RenderError, rf"^NotFound: {path}"):
                ui.render(doc(value))


class Built(unittest.TestCase):
    def test_a_machine_without_the_packages_gives_the_reason_at_once(self):
        with mock.patch.dict(os.environ, {"PATH": ""}):
            with self.assertRaisesRegex(ui.Missing, "^node is not installed$"):
                ui.built()
            with self.assertRaisesRegex(ui.Missing, "^node is not installed$"):
                ui.Renderer().render(doc(shell=SHELL))


class Child(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.bundle = str(ui.built())
        except ui.Missing as e:
            raise unittest.SkipTest(str(e))

    def renderer(self, before="", **kw):
        """A renderer whose child runs the JavaScript `before` ahead of the real bundle."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        file = Path(tmp.name) / "before.cjs"
        file.write_text(before, encoding="utf-8")
        made = ui.Renderer(["node", "--require", str(file), self.bundle], **kw)
        self.addCleanup(made.close)
        return made, Path(tmp.name)

    def draws(self, made, message="again"):
        self.assertIn(f">{message}</p>", made.render(doc(message, shell=SHELL)))

    def test_a_page_is_whole(self):
        page = ui.render(doc())
        self.assertTrue(page.startswith("<!DOCTYPE html>\n<html "))
        self.assertTrue(page.endswith("</body></html>\n"))
        self.assertIn(">No such page.</p>", page)

    def test_every_character_arrives(self):
        text = "\u00e9 \u4e2d \U0001f600 \u2028 \u2029 line\nline \\ \x7f"
        self.assertIn(text, ui.render(doc(text)))

    def test_a_wrong_document_names_the_page_and_the_path_and_the_next_one_is_drawn(self):
        for wrong, message in ((doc(props={}), "NotFound: doc.props.message is missing"),
                               (doc("<b>x</b>"), "NotFound: doc.props.message: markup in a text"),
                               (doc("\ud800"), "NotFound: doc.props.message: not valid Unicode"),
                               (doc(page="Nothing"), "Nothing: no such page in webui/src/pages")):
            with self.assertRaises(ui.RenderError) as e:
                ui.render(wrong)
            self.assertEqual(str(e.exception), message)
        self.assertIn(">after</p>", ui.render(doc("after")))

    def test_two_threads_get_their_own_answers(self):
        wrong, start = [], threading.Barrier(2)

        def ask(name):
            start.wait()
            for i in range(200):
                if f">{name}-{i}</p>" not in ui.render(doc(f"{name}-{i}")):
                    wrong.append((name, i))
        threads = [threading.Thread(target=ask, args=(name,)) for name in ("one", "two")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(wrong, [])

    def test_a_very_large_page_arrives_whole(self):
        text = "0123456789abcdef" * (1 << 20)  # 16 MB, far over what a pipe holds
        page = ui.render(doc(text))
        self.assertIn(f">{text}</p>", page)
        self.assertTrue(page.endswith("</body></html>\n"))

    def test_what_a_child_writes_to_stdout_is_not_part_of_an_answer(self):
        made, _ = self.renderer("const parse = JSON.parse; JSON.parse = t => { console.log('{\"html\": \"noise\"}'); return parse(t) }")
        self.draws(made, "one")
        self.draws(made, "two")

    def test_a_child_that_died_is_started_again_once(self):
        made, _ = self.renderer()
        self.draws(made)
        first = made.child
        first.kill()
        first.wait()
        self.draws(made)
        self.assertNotEqual(made.child.pid, first.pid)

    def test_a_child_that_dies_on_a_page_is_an_error_after_two_starts(self):
        made, tmp = self.renderer("const fs = require('fs'); fs.appendFileSync(__dirname + '/starts', 'x');"
                                  "const parse = JSON.parse; JSON.parse = t => t.includes('crash') ? process.exit(7) : parse(t)")
        with self.assertRaisesRegex(ui.RenderError, "^NotFound: the renderer ended twice without an answer$"):
            made.render(doc("crash", shell=SHELL))
        self.assertEqual((tmp / "starts").read_text(), "xx")
        self.draws(made)

    def test_half_an_answer_is_no_page(self):
        made, _ = self.renderer("const fs = require('fs'), write = fs.writeFileSync;"
                                "fs.writeFileSync = (fd, s) => { write(fd, s.slice(0, 40)); process.exit(0) }")
        with self.assertRaisesRegex(ui.RenderError, "ended twice"):
            made.render(doc(shell=SHELL))

    def test_a_child_that_hangs_is_ended_at_the_limit_and_not_asked_twice(self):
        made, tmp = self.renderer("const fs = require('fs'); fs.appendFileSync(__dirname + '/starts', 'x');"
                                  "const parse = JSON.parse; JSON.parse = t => { while (t.includes('hang')); return parse(t) }", seconds=1.5)
        begin = time.monotonic()
        with self.assertRaisesRegex(ui.RenderError, r"^NotFound: no answer in 1\.5 s$"):
            made.render(doc("hang", shell=SHELL))
        self.assertLess(time.monotonic() - begin, ui.SECONDS / 2)
        self.assertEqual((tmp / "starts").read_text(), "x")
        made.seconds = ui.SECONDS  # a busy machine may need longer than the short limit to start Node
        self.draws(made)

    def test_an_interrupt_between_question_and_answer_leaves_no_answer_for_the_next_page(self):
        made, _ = self.renderer()
        self.draws(made)
        with mock.patch.object(made, "replies", mock.Mock(readline=mock.Mock(side_effect=KeyboardInterrupt), close=made.replies.close)):
            with self.assertRaises(KeyboardInterrupt):
                made.render(doc("of another visitor", shell=SHELL))
        self.draws(made, "mine")

    def test_the_child_ends_with_the_process_that_started_it(self):
        code = "import os, json, sys\nfrom gamelab.web import ui\nui.render(json.loads(sys.argv[1]))\nos._exit(0)\n"
        # the child holds this pipe too, so `run` returns only when both have ended
        out = subprocess.run([sys.executable, "-c", code, json.dumps(doc())], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual((out.returncode, out.stderr), (0, ""))


class Router(unittest.TestCase):
    """`server.route`: every page of the site goes through the renderer."""

    def test_the_router_draws_for_the_app_it_was_asked_with(self):
        site, public = types.SimpleNamespace(banners=["Old cache."]), types.SimpleNamespace(banners=(), hosted="4 Oct 2024", public=True)
        for app, nav in ((site, '<nav data-nav="site">'), (public, '<nav data-nav="public">')):
            status, ctype, body = server.route(app, "/nothing-here", {})
            page = body.decode()
            self.assertEqual((status, ctype, page.count("<nav"), page.count(nav)), (404, "text/html; charset=utf-8", 1, 1))
            self.assertIn(">No such page.</p>", page)
            self.assertNotIn("Old cache", page)

    def test_no_python_module_of_the_site_writes_a_tag(self):
        """Text with a tag stands only where a drawn page is read or sealed: the check, the export, and the client's own `<link=`."""
        found = {}
        for file in sorted((ROOT / "gamelab" / "web").glob("*.py")):
            tree = ast.parse(file.read_text(encoding="utf-8"))
            docs = {id(n.body[0].value) for n in ast.walk(tree)
                    if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and isinstance(n.body[0], ast.Expr)}
            n = sum(1 for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs
                    and re.search(r"</?[a-z][a-z0-9]*(\s[^<>]*)?/?>|<(a|p|li|b|h[1-6]|td|tr|div|span|section|img) ", n.value))
            if n:
                found[file.name] = n
        self.assertEqual(found.keys() - {"check.py", "export.py", "skills.py"}, set(), found)


class Skipping(unittest.TestCase):
    """The shared rule of tests/conftest.py for a machine without Node. Needs none."""

    def test_a_test_that_draws_skips_with_the_reason_and_the_others_run(self):
        ids = [f"tests/test_web_lore_pages.py::Pages::{t}" for t in ("test_no_text_in_a_group_says_so", "test_a_hero_with_no_story_row_or_an_empty_list")]
        out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *ids], cwd=ROOT, env={**os.environ, "PATH": ""},
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertRegex(out.stdout, r"SKIPPED .*: no page can be drawn: node is not installed\n1 passed, 1 skipped")


if __name__ == "__main__":
    unittest.main()
