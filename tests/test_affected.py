"""scripts/affected.py: each rule of its table on a hand-made tree, and the map, `--learn` and `--verify` on hand-made
records."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import affected

TREE = {
    "gamelab/__init__.py": "",
    "gamelab/wire.py": "def decode():\n    return 1\n",
    "gamelab/deep.py": "from gamelab import wire\n",
    "gamelab/web/ui.py": "",
    "tools/__init__.py": "",
    "tools/one.py": "from gamelab import deep\n",
    "tools/two.py": "def main():\n    import tools.one\n",
    "tools/lonely.py": "X = 1\n",
    "tools/holds.py": "ALLOWED = ['tools.lonely']\n",
    "tools/starts.py": "import subprocess, sys\nsubprocess.run([sys.executable, '-m', 'tools.lonely'])\n",
    "tools/reads.py": "from pathlib import Path\nTEXT = Path('docs/rules.md')\n",
    "tools/says.py": '"""See docs/rules.md and tools.lonely."""\n',
    "scripts/__init__.py": "",
    "scripts/rel.py": "from . import helper\n",
    "scripts/helper.py": "",
    "scripts/bare.py": "import sys\nsys.path.insert(0, 'scripts')\nimport helper\n",
    "scripts/loaded.py": "",
    "tools/sentence.py": "HELP = 'see loaded.py for more'\nEXEMPT = 'tests/test_wire.py'\n",
    "gamelab/readings/__init__.py": "import importlib\nALL = [importlib.import_module(n) for n in NAMES]\n",
    "gamelab/readings/one.py": "",
    "tests/test_bare.py": "from scripts import bare\n",
    "tests/test_bypath.py": "PATH = ROOT / 'scripts' / 'loaded.py'\n",
    "tests/test_sentence.py": "from tools import sentence\n",
    "tests/test_readings.py": "from gamelab import readings\n",
    "tests/__init__.py": "",
    "tests/conftest.py": "",
    "tests/test_wire.py": "from gamelab import wire\n",
    "tests/test_page.py": "from gamelab.web import ui\n",
    "tests/test_one.py": "from tools import one\n",
    "tests/test_two.py": "import tools.two\n",
    "tests/test_patch.py": "TARGET = 'tools.lonely.X'\n",
    "tests/test_child.py": "CMD = ['python', 'scripts/helper.py']\n",
    "tests/test_holds.py": "from tools import holds\n",
    "tests/test_starts.py": "from tools import starts\n",
    "tests/test_reads.py": "from tools import reads\n",
    "tests/test_says.py": "from tools import says\n",
    "tests/test_rel.py": "from scripts import rel\n",
    "tests/test_links.py": "import pathlib\nFILES = pathlib.Path('docs').glob('*.md')\n",
    "tests/test_node.py": "FOLDER = 'hosting'\n",
    "tests/test_audit.py": "X = 1\n",
    "tests/helpers.py": "from gamelab import wire\n",
    "tests/test_helped.py": "from tests import helpers\n",
}
WALKS = {"tests/test_audit.py": ("tools/",)}


@pytest.fixture
def graph(tmp_path):
    for name, text in TREE.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return affected.Graph(tmp_path, walks=WALKS)


def chosen(graph, *changed):
    tests, everything, unread = graph.affected(changed)
    return [t[len("tests/test_"):-3] for t in tests], everything, unread


@pytest.mark.parametrize("changed, tests", [
    ("gamelab/wire.py", ["helped", "one", "two", "wire"]),          # import, reach: through deep, one and two
    ("tools/one.py", ["audit", "one", "two"]),                      # an import inside a function; the walker of tools/
    ("tools/lonely.py", ["audit", "patch", "starts"]),              # a test's string; code that starts it; not a list held
    ("scripts/helper.py", ["bare", "child", "rel"]),                # a bare import; a path in a test's string; a relative import
    ("scripts/loaded.py", ["bypath"]),                              # a file name that is a whole string; not one in a sentence
    ("gamelab/readings/one.py", ["readings"]),                      # a package that imports its modules by a computed name
    ("tests/test_wire.py", ["wire"]),                               # a test file is its own test
    ("tests/helpers.py", ["helped"]),                               # a helper beside the tests
    ("docs/rules.md", ["links", "reads"]),                          # data: named in code; folder and pattern in a test
    ("docs/other.md", ["links"]),
    ("hosting/worker/index.js", ["node"]),                          # folder
    ("webui/src/pages/Today.jsx", ["page"]),                        # a React page: what draws with ui.py
])
def test_each_rule_chooses_its_tests(graph, changed, tests):
    assert chosen(graph, changed) == (tests, None, [])


def test_code_that_names_a_test_file_does_not_lead_to_it(graph):
    assert graph.deps["tools/sentence.py"] == set()
    assert "sentence" not in chosen(graph, "gamelab/wire.py")[0]


def test_a_docstring_connects_nothing(graph):
    assert "says" not in chosen(graph, "docs/rules.md")[0] and "says" not in chosen(graph, "tools/lonely.py")[0]


@pytest.mark.parametrize("changed", ["pyproject.toml", "uv.lock", "tests/conftest.py", "tests/__init__.py",
                                     "tools/removed.py"])
def test_these_changes_choose_every_test(graph, changed):
    tests, everything, _ = graph.affected([changed, "gamelab/wire.py"])
    assert tests == graph.tests and everything


def test_a_file_that_nothing_reads_is_named(graph):
    assert chosen(graph, "LICENSE", "tools/holds.py") == (["audit", "holds"], None, ["LICENSE"])
    assert chosen(graph, "scripts/rel.py", "notes.txt")[2] == ["notes.txt"]


def test_verify_counts_the_processes_that_the_rules_explain(graph, tmp_path):
    records = {
        1: {"tests": ["tests/test_one.py"], "modules": ["tools/one.py", "gamelab/deep.py", "tests/conftest.py"],
            "opened": ["gamelab/wire.py", "pyproject.toml"]},
        2: {"tests": ["tests/test_wire.py"], "modules": ["gamelab/wire.py", "tools/lonely.py"], "opened": ["docs/rules.md"]},
        3: {"tests": ["tests/test_links.py"], "modules": [], "opened": ["docs/rules.md"]},
        4: {"tests": ["tests/test_audit.py"], "modules": [], "opened": ["tools/two.py"]},
        5: {"tests": [], "modules": ["tools/lonely.py"], "opened": []},  # a child process: not counted
    }
    folder = tmp_path / "run"
    folder.mkdir()
    for pid, record in records.items():
        (folder / f"loaded-{pid}.json").write_text(json.dumps({"argv": [], **record}), encoding="utf-8")
    assert affected.verify(graph, folder) == (3, 4, {"tests/test_wire.py": ["docs/rules.md", "tools/lonely.py"]})


def test_the_command_reads_git_and_prints_one_count(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args], cwd=tmp_path, check=True,
                       capture_output=True)
    git("init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("1", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "c")
    (tmp_path / "a.txt").write_text("2", encoding="utf-8")
    (tmp_path / "new.txt").write_text("n", encoding="utf-8")
    (tmp_path / "gone.txt").write_text("g", encoding="utf-8")
    assert affected.changed_files(tmp_path, "HEAD") == ["a.txt", "gone.txt", "new.txt"]
    with pytest.raises(RuntimeError):
        affected.changed_files(tmp_path, "no-such-commit")


USED = {  # what a recorded run saw: test_two never ran the import inside tools.two's function
    "tests/test_wire.py": {"tests/test_wire.py", "gamelab/wire.py", "tests/conftest.py"},
    "tests/test_one.py": {"tests/test_one.py", "tools/one.py", "gamelab/deep.py", "gamelab/wire.py", "docs/rules.md"},
    "tests/test_two.py": {"tests/test_two.py", "tools/two.py"},
}


def mapped(graph, *changed, added=()):
    tests, everything, unread = graph.mapped(changed, USED, added)
    return [t[len("tests/test_"):-3] for t in tests], everything, unread


def test_with_a_map_a_test_is_chosen_by_what_it_used(graph):
    assert chosen(graph, "tools/one.py")[0] == ["audit", "one", "two"]          # the rules: two could import it
    assert mapped(graph, "tools/one.py")[0] == ["audit", "one"]                 # the map: two never did; audit has no record
    assert mapped(graph, "gamelab/wire.py")[0] == ["helped", "one", "wire"]     # helped has no record: the rules
    assert mapped(graph, "docs/rules.md")[0] == ["links", "one", "reads"]       # a file that a test opened
    assert mapped(graph, "tests/test_two.py")[0] == ["two"]
    assert graph.mapped(["tools/one.py"], {**USED, "tests/test_audit.py": {"tests/test_audit.py"}})[0] == [
        "tests/test_audit.py", "tests/test_one.py"]                             # WALKS holds for a test with a record too
    assert mapped(graph, "tests/test_patch.py")[0] == ["patch"]                 # a test file with no record is its own test
    assert mapped(graph, "pyproject.toml", "tools/one.py")[:2] == ([t[11:-3] for t in graph.tests], "pyproject.toml")
    assert mapped(graph, "LICENSE", "tools/one.py")[2] == ["LICENSE"]


def test_a_react_page_counts_as_a_change_of_the_renderer_with_a_map_too(graph):
    used = {**USED, "tests/test_page.py": {"tests/test_page.py", "gamelab/web/ui.py"}}  # the Node child left no record
    assert graph.mapped(["webui/src/Shell.jsx"], used)[0] == ["tests/test_page.py"]


def test_a_file_the_map_cannot_know_goes_by_the_rules(graph, tmp_path):
    (tmp_path / "docs").mkdir()
    assert mapped(graph, "docs/new.md", added=["docs/new.md"])[0] == ["links"]            # folder and pattern
    # a new data file that code names: that code counts as changed, and the map says who uses that code
    (tmp_path / "tools/two.py").write_text("TEXT = 'docs/fresh.txt'\n", encoding="utf-8")
    again = affected.Graph(tmp_path, walks=WALKS)
    assert [t[11:-3] for t in again.mapped(["docs/fresh.txt"], USED, ["docs/fresh.txt"])[0]] == ["audit", "links", "two"]


def test_learn_reads_the_processes_below_a_test_and_what_they_started(graph, tmp_path):
    records = {
        1: {"tests": ["tests/test_one.py"], "child": False, "modules": ["tools/one.py"], "opened": ["docs/rules.md"],
            "started": ["tools/two.py", "tools/starts.py"]},
        2: {"tests": ["tests/test_one.py"], "child": True, "modules": ["tools/two.py", "tools/lonely.py"], "opened": [],
            "started": []},                                                  # the record of tools/two.py as a program
        3: {"tests": ["tests/test_wire.py"], "modules": ["gamelab/wire.py"], "opened": []},   # a record of the old kind
        4: {"tests": [], "modules": ["tools/holds.py"], "opened": []},      # below no test: not read
        5: {"tests": ["tests/test_gone.py"], "modules": ["tools/holds.py"], "opened": []},
    }
    folder = tmp_path / "run"
    folder.mkdir()
    for pid, record in records.items():
        (folder / f"loaded-{pid}.json").write_text(json.dumps({"argv": [], **record}), encoding="utf-8")
    used, count, unseen = affected.learn(graph, folder)
    assert (count, unseen) == (3, 1)
    # tools/starts.py left no record, so the rules say what it leads to: the program it starts
    assert used == {"tests/test_one.py": {"tools/one.py", "docs/rules.md", "tools/two.py", "tools/lonely.py",
                                          "tools/starts.py", "tools/__init__.py"},
                    "tests/test_wire.py": {"gamelab/wire.py"}}


def test_select_counts_what_changed_since_the_map(tmp_path):
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args], cwd=tmp_path,
                              check=True, capture_output=True, text=True).stdout.strip()
    for name, text in TREE.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "the map is of this one")
    first = git("rev-parse", "HEAD")
    place = tmp_path / "map.json"
    place.write_text(json.dumps({"commit": first, "tests": {t: sorted(f) for t, f in USED.items()}}), encoding="utf-8")
    (tmp_path / "tools/two.py").write_text("X = 2\n", encoding="utf-8")
    git("commit", "-q", "-am", "main moved on")
    (tmp_path / "gamelab/wire.py").write_text("X = 3\n", encoding="utf-8")
    (tmp_path / "tests/test_new.py").write_text("X = 4\n", encoding="utf-8")

    def names(**kw):
        kw.setdefault("path", place)
        tests, _, _, changed, source, _ = affected.select(tmp_path, graph=affected.Graph(tmp_path, walks=WALKS), **kw)
        return [t[11:-3] for t in tests], changed, source
    # the step changed wire.py and added a test; two.py changed since the map, so its test runs too
    assert names(base="HEAD") == (["audit", "helped", "new", "one", "two", "wire"],
                                  ["gamelab/wire.py", "map.json", "tests/test_new.py", "tools/two.py"], f"map of {first[:9]}")
    assert names(files=["tools/one.py"]) == (["audit", "one"], ["tools/one.py"], f"map of {first[:9]}")
    assert names(files=["tools/one.py"], static=True) == (["audit", "one"], ["tools/one.py"], "rules only (asked for)")
    place.write_text(json.dumps({"commit": "0" * 40, "tests": {}}), encoding="utf-8")
    assert names(files=["tools/one.py"])[2] == "rules only (the map is of a commit this checkout does not have)"
    place.write_text("{", encoding="utf-8")
    assert names(files=["tools/one.py"])[2] == "rules only (the map cannot be read)"
    assert names(files=["tools/one.py"], path=tmp_path / "none.json")[2] == "rules only (no map)"


def test_the_command_learns_a_map_and_then_uses_it(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "run"
    folder.mkdir()
    (folder / "loaded-1.json").write_text(json.dumps({"tests": ["tests/test_affected.py"], "modules": ["scripts/affected.py"],
                                                      "opened": [], "started": []}), encoding="utf-8")
    monkeypatch.setattr(affected, "map_path", lambda: tmp_path / "kept" / "map.json")
    assert affected.main(["--learn", str(folder)]) == 0
    assert capsys.readouterr().out.startswith("learned: 1 of ")
    assert json.loads((tmp_path / "kept" / "map.json").read_text(encoding="utf-8"))["tests"] == {
        "tests/test_affected.py": ["scripts/affected.py"]}
    assert affected.main(["--files", "scripts/affected.py", "--list"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "tests/test_affected.py" in out and "; map of " in out[-1]   # the test files with no record go by the rules
    monkeypatch.setattr(affected, "map_path", lambda: None)
    assert affected.main(["--learn", str(folder)]) == 2


def test_the_real_tree_reads_and_a_test_file_chooses_itself():
    out = subprocess.run([sys.executable, str(Path(affected.__file__)), "--static", "--files", "tests/test_affected.py", "--list"],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    # the tests of the personal check and of the notes folder's name read every file of the tree: they come with any change
    assert out[:-1] == ["tests/test_affected.py", "tests/test_check_personal.py", "tests/test_notes_names.py"]
    assert out[-1].startswith("affected: 3 of ")
    assert "tests/test_affected.py" in subprocess.run(
        [sys.executable, str(Path(affected.__file__)), "--static", "--files", "tools/names.py", "--list"],
        capture_output=True, text=True, check=True).stdout.splitlines()     # and this file reads every source file
