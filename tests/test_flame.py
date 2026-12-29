"""scripts/flame.py: a watched command leaves its stacks and its record, and the picture and the table are drawn from them."""
import json
import sys

from scripts import flame

BUSY = """
import sys, time
from pathlib import Path
sys.path.insert(0, {root!r})
import scripts.cmds
Path({root!r}, "AGENTS.md").read_text(encoding="utf-8")
def spin():
    end = time.perf_counter() + 0.4
    while time.perf_counter() < end:
        sum(range(2000))
spin()
"""


def test_a_watched_command_leaves_stacks_and_what_it_loaded(tmp_path):
    script = tmp_path / "busy.py"
    script.write_text(BUSY.format(root=str(flame.ROOT)), encoding="utf-8")
    code = flame.run(tmp_path / "out", [sys.executable, str(script), "tests/test_wire.py::A::b", "not/a/test.py"])
    assert code == 0
    (record,) = [json.loads(p.read_text(encoding="utf-8")) for p in (tmp_path / "out").glob("loaded-*.json")]
    assert record["tests"] == ["tests/test_wire.py"]
    assert "scripts/cmds.py" in record["modules"] and "AGENTS.md" in record["opened"]
    total = flame.read(tmp_path / "out")
    spin = sum(ms for stack, ms in total.items() if stack.endswith("busy.py:spin"))
    assert spin >= 200, total  # 0.4 s of work, seen for at least half of it
    assert flame.read(tmp_path / "out", only="no-such-function") == {}


def test_the_exit_code_is_the_commands(tmp_path):
    assert flame.run(tmp_path / "out", [sys.executable, "-c", "raise SystemExit(7)"]) == 7


def test_ids_come_from_the_file_that_pytest_is_given(tmp_path):
    ids = tmp_path / "ids"
    ids.write_text("tests/test_a.py::T::x\ntests/test_b.py::y\ntests/test_a.py::T::z\n", encoding="utf-8")
    assert flame.test_files(["python", "-m", "pytest", f"@{ids}", "@/no/such/file", "-q"]) == \
        ["tests/test_a.py", "tests/test_b.py"]


def test_the_picture_and_the_table_show_the_widest_stack(tmp_path):
    (tmp_path / "stacks-1.folded").write_text("a.py:main;a.py:slow 900\na.py:main;b.py:quick 100\n", encoding="utf-8")
    (tmp_path / "stacks-2.folded").write_text("a.py:main;a.py:slow 100\n", encoding="utf-8")
    total = flame.read(tmp_path)
    assert total == {"a.py:main;a.py:slow": 1000, "a.py:main;b.py:quick": 100}
    lines = flame.table(total)
    assert lines[0].startswith("1.1 s sampled") and lines[1].strip() == "90.9%  a.py:slow"
    picture = flame.svg(total, "t <1>")
    assert "a.py:slow 90.9% (1.0 s)" in picture and "t &lt;1&gt;" in picture and picture.count("<rect") == 4
    out = tmp_path / "p.svg"
    assert flame.main(["svg", str(tmp_path), str(out), "--only", "quick"]) == 0 and "b.py:quick" in out.read_text()
    assert flame.main(["top", str(tmp_path / "none")]) == 1



def test_a_process_below_a_test_run_knows_its_tests_and_starts_are_noted(tmp_path):
    child = tmp_path / "child.py"
    child.write_text(f"import sys\nsys.path.insert(0, {str(flame.ROOT)!r})\nimport scripts.cmds\n", encoding="utf-8")
    parent = tmp_path / "parent.py"
    parent.write_text("import subprocess, sys\n"
                      f"subprocess.run([sys.executable, {str(child)!r}], check=True)\n"
                      f"subprocess.run([sys.executable, '-I', {str(flame.ROOT / 'scripts' / 'cmds.py')!r}, 'no-such-word'])\n",
                      encoding="utf-8")
    assert flame.run(tmp_path / "out", [sys.executable, str(parent), "tests/test_wire.py"], samples=False) == 0
    records = [json.loads(p.read_text(encoding="utf-8")) for p in (tmp_path / "out").glob("loaded-*.json")]
    assert not list((tmp_path / "out").glob("stacks-*"))                     # no samples were asked for
    (above,) = [r for r in records if not r["child"]]
    (below,) = [r for r in records if r["child"]]                            # the one started with -I left nothing
    assert above["tests"] == below["tests"] == ["tests/test_wire.py"]
    assert above["started"] == ["scripts/cmds.py"] and "scripts/cmds.py" in below["modules"]


def test_programs_are_read_from_a_command_line(tmp_path):
    (tmp_path / "repo" / "tools" / "pack").mkdir(parents=True)
    (tmp_path / "repo" / "tools" / "one.py").write_text("", encoding="utf-8")
    (tmp_path / "repo" / "tools" / "pack" / "__main__.py").write_text("", encoding="utf-8")
    root = (tmp_path / "repo").resolve()
    run = lambda *command, cwd=root: flame.programs(command, root, cwd)  # noqa: E731
    assert run(["python", "-m", "tools.one", "--x", "tools/pack/__main__.py"]) == {"tools/one.py"}
    assert run(["/usr/bin/python3.12", "-I", "-X", "utf8", str(root / "tools" / "one.py"), "tools/none.py"]) == {"tools/one.py"}
    assert run("python -m tools.pack && .venv/bin/python -u tools/one.py; python -c pass tools/one.py") == {
        "tools/pack/__main__.py", "tools/one.py"}
    assert run(["tools/one.py", "--flag"]) == {"tools/one.py"}                         # a script that is the command
    assert run(["python", "-m", "json.tool", "tools/one.py"]) == set()                  # a module of no file here
    assert run(["git", "diff", "--", "tools/one.py", "tools/pack/__main__.py"]) == set()  # files as arguments only
    assert run(["python", "-c", "pass", "tools/one.py"], ["python", b"x"], {"env": "tools/one.py"}, 3) == set()
    assert run(["python", "one.py"], cwd=root / "tools") == {"tools/one.py"}
    # the same words started in another tree are that tree's files, not this repository's
    other = tmp_path / "elsewhere"
    (other / "tools").mkdir(parents=True)
    (other / "tools" / "one.py").write_text("", encoding="utf-8")
    assert run(["python", "-m", "tools.one"], cwd=other) == run(["python", "tools/one.py"], cwd=other) == set()
