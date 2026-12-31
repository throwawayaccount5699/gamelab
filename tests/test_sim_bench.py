"""scripts/sim_bench.py on hand-made trees: a small `gamelab.sim.host` stands in for the engine, so no game file is needed."""
import re
import subprocess

import pytest

from scripts import sim_bench

HOST = '''
import os, time
from google.protobuf import descriptor_pb2, descriptor_pool
def pool():
    f = descriptor_pb2.FileDescriptorProto(name="m.proto", package="msg")
    f.message_type.add(name="BtMsg").field.add(name="n", number=1, type=5, label=1)
    p = descriptor_pool.DescriptorPool()
    p.Add(f)
    return p
def new_runtime(): return {}
def load(lua): pass
def lua_shape(m): return m.n
def run(lua, n):
    with open(os.environ["TURNS"], "a") as f: f.write(NAME + str(n) + " ")
    print("SECRET on stdout")
    if n in FAILS: raise RuntimeError("SECRET in an error")
    end = time.process_time() + MS / 1000
    while time.process_time() < end: pass
    return {"SECRET": n * FACTOR}
'''


def tree(folder, name, ms=2, factor=1, fails=()):
    sim = folder / name / "gamelab" / "sim"
    sim.mkdir(parents=True)
    (sim / "host.py").write_text(f"NAME, MS, FACTOR, FAILS = {name!r}, {ms}, {factor}, {tuple(fails)}\n" + HOST)
    return folder / name


@pytest.fixture
def bench(tmp_path, monkeypatch, capfd):
    battles = tmp_path / "work" / "battles" / "x"
    battles.mkdir(parents=True)
    for n in (1, 2, 3):
        (battles / f"{n}.pb").write_bytes(bytes([8, n]))
    monkeypatch.setenv("GAMELAB_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("TURNS", str(tmp_path / "turns"))

    def run(new, *argv):
        monkeypatch.setattr(sim_bench, "ROOT", new)
        code = sim_bench.main([str(a) for a in argv])
        said = capfd.readouterr()
        assert "SECRET" not in said.out + said.err
        return code, said.out + said.err
    return run


def test_the_trees_take_turns_and_the_faster_one_has_the_higher_ratio(tmp_path, bench):
    old, new = tree(tmp_path, "a", ms=30), tree(tmp_path, "b", ms=10)
    code, out = bench(new, "engine", "--battles", 2, "--base", old)
    assert code == 0, out
    # each battle: once each unmeasured, then base, new, new, base
    assert (tmp_path / "turns").read_text().split() == ["a1", "b1", "a1", "b1", "b1", "a1", "a2", "b2", "a2", "b2", "b2", "a2"]
    median, low, high = map(float, re.search(r"ratio base/new: median ([\d.]+), quartiles ([\d.]+) to ([\d.]+)", out).groups())
    assert 2 < low <= median <= high < 4
    assert len(set(re.findall(r"digest (\w+)", out))) == 1


def test_battles_that_differ_are_refused_without_a_ratio(tmp_path, bench):
    code, out = bench(tree(tmp_path, "b", factor=2), "engine", "--base", tree(tmp_path, "a"))
    assert code == 1
    assert "DIFFERENT" in out and "3 of 3 battles" in out and "ratio" not in out
    assert len(set(re.findall(r"digest (\w+)", out))) == 2


def test_a_battle_that_only_one_tree_can_play_differs(tmp_path, bench):
    code, out = bench(tree(tmp_path, "b", fails=[2]), "engine", "--base", tree(tmp_path, "a"))
    assert code == 1 and "1 of 3 battles" in out


def test_battles_that_fail_are_counted_and_when_all_fail_nothing_was_measured(tmp_path, bench):
    code, out = bench(tree(tmp_path, "b", fails=[2]), "engine", "--base", tree(tmp_path, "a", fails=[2]))
    assert code == 0 and "2 of 3 battles played" in out
    code, out = bench(tree(tmp_path, "d", fails=[1, 2, 3]), "engine", "--base", tree(tmp_path, "c", fails=[1, 2, 3]))
    assert code == 2 and "ratio" not in out


def test_the_two_engines_of_one_tree_are_compared(tmp_path, bench):
    new = tree(tmp_path, "b")
    host = new / "gamelab" / "sim" / "host.py"
    host.write_text(host.read_text() + "NAME = os.environ.get('GAMELAB_SIM_ENGINE', 'none')[-3:]\nMS = {'jit': 10}.get(NAME, 30)\n")
    code, out = bench(new, "engine", "--luajit", "--battles", 1)
    assert code == 0, out
    assert (tmp_path / "turns").read_text().split() == ["a541", "jit1", "a541", "jit1", "jit1", "a541"]
    assert 2 < float(re.search(r"ratio base/new: median ([\d.]+)", out)[1]) < 4


@pytest.mark.parametrize("code", ["raise SystemExit(3)\n", "import os\nos._exit(3)\n"])
@pytest.mark.parametrize("broken", ["a", "b"])
def test_a_tree_that_cannot_start_means_nothing_was_measured(tmp_path, bench, broken, code):
    trees = {name: tree(tmp_path, name, ms=200) for name in "ab"}
    (trees[broken] / "gamelab" / "sim" / "host.py").write_text(code)
    code, out = bench(trees["b"], "engine", "--base", trees["a"])
    assert code == 2 and "ended early" in out and "DIFFERENT" not in out, out


def test_a_tree_that_plays_one_battle_in_two_ways_is_refused(tmp_path, bench):
    new = tree(tmp_path, "b")
    host = new / "gamelab" / "sim" / "host.py"
    host.write_text(host.read_text() + """
PLAYS = []
def run(lua, n):  # the first play is right, a later one is not
    PLAYS.append(n)
    return {"SECRET": n * FACTOR + (n == 2 and PLAYS.count(2) == 3)}
""")
    code, out = bench(new, "engine", "--base", tree(tmp_path, "a"))
    assert code == 2 and "new" in out and "1 of 3 battles" in out and "ratio" not in out, out
    code, out = bench(new, "engine")
    assert code == 2 and "1 of 3 battles" in out, out


def test_without_a_base_one_tree_is_measured(tmp_path, bench):
    code, out = bench(tree(tmp_path, "b"), "engine")
    assert code == 0 and "ms a battle" in out and "ratio" not in out


def test_a_base_can_be_a_revision(tmp_path, bench):
    new = tree(tmp_path, "b", ms=10)

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=new, check=True,
                       capture_output=True)
    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "old")
    host = new / "gamelab" / "sim" / "host.py"
    host.write_text(host.read_text().replace("FACTOR, FAILS = 'b', 10, 1", "FACTOR, FAILS = 'b', 10, 2"))
    code, out = bench(new, "engine", "--base", "HEAD")
    assert code == 1, out
    code, out = bench(new, "engine", "--base", "no-such-revision")
    assert code == 2 and "no-such-revision" in out


LINEUP = """
import json, os, sys, time
from tools import run_cost
def main(argv):
    with open(os.environ["TURNS"], "a") as f: f.write(NAME + " ")
    assert os.path.basename(argv[0]) == "CAPTURE" and argv[argv.index("--history") + 1] == "off"
    print("SECRET on stdout")
    cost = {"sites": {"team": {"battles": 4, "seconds": SECONDS}, "search": {"battles": 9, "seconds": 2 * SECONDS}}}
    run_cost.maybe_save(cost, 4, "rates.json", "host", True)
    with open(argv[argv.index("--json") + 1], "w") as f:
        json.dump({"inputs": {"cost": {"now": time.time_ns()}}, "stages": {"SECRET": RESULT}}, f)
"""


def search_tree(folder, name, seconds, result=1):
    tools = folder / name / "tools"
    tools.mkdir(parents=True)
    (tools / "run_cost.py").write_text("def maybe_save(*a): raise SystemExit('the measured rates were saved')\n")
    (tools / "lineup.py").write_text(f"NAME, SECONDS, RESULT = {name!r}, {seconds}, {result}\n" + LINEUP)
    return folder / name


def test_a_search_is_compared_site_by_site(tmp_path, bench):
    old, new = search_tree(tmp_path, "a", 3.0), search_tree(tmp_path, "b", 1.5)
    code, out = bench(new, "search", "CAPTURE", "--base", old)
    assert code == 0, out
    assert (tmp_path / "turns").read_text().split() == ["a", "b", "b", "a"]
    assert re.search(r"^team: base 3\.0 s, new 1\.5 s, ratio base/new 2\.000 \(pairs 2\.000, 2\.000\)$", out, re.M), out
    assert re.search(r"^search: base 6\.0 s, new 3\.0 s, ratio base/new 2\.000 \(pairs 2\.000, 2\.000\)$", out, re.M), out
    assert re.search(r"^all sites: base 9\.0 s, new 4\.5 s, ratio base/new 2\.000 \(pairs 2\.000, 2\.000\)$", out, re.M), out
    assert len(set(re.findall(r"sha256 (\w{64})", out))) == 1


def test_a_search_with_another_result_is_refused(tmp_path, bench):
    code, out = bench(search_tree(tmp_path, "b", 1.5, result=2), "search", "CAPTURE", "--base", search_tree(tmp_path, "a", 3.0))
    assert code == 1 and "DIFFERENT" in out and "ratio" not in out
    assert len(set(re.findall(r"sha256 (\w{64})", out))) == 2


def test_a_search_without_a_base(tmp_path, bench):
    code, out = bench(search_tree(tmp_path, "b", 1.5), "search", "CAPTURE")
    assert code == 0 and "team: new 1.5 s" in out and "ratio" not in out
