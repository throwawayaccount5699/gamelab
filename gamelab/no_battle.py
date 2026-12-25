"""Refuses battles in the processes of `scripts/gate.py` on this machine (ENV-12).

Why: battles are played on the PC, and the gate's part here runs the tests that the PC skipped, for want of files that only
this machine has. Nothing kept such a test from playing battles here. `scripts/gate.py` sets GAMELAB_NO_BATTLE to a file
for its child, and every process below it inherits that. There `gamelab.sim.host.run`, the only function that plays a
battle, raises, after it wrote the test's name to the file: the gate fails for each name in it, also when the test
caught the error.

Still allowed: a runtime that is only started or read, and the probes of gamelab.web, which end a battle at its first
tick (PROBE_ON in probe.py, HERO_PROBE_ON in heroes.py).

It is not in `gamelab/sim`, and host.py does not know it: the text of those files is in the keys of the battle history and
of every saved result, so a line there would make all of them old. The variable is read when `gamelab` is imported, so
a test that changes the environment afterwards does not switch it off. A child that a test starts with an
environment without the GAMELAB_* variables is not covered.
"""
import importlib.machinery
import os
import sys

VARIABLE = "GAMELAB_NO_BATTLE"
HOST = "gamelab.sim.host"
PROBES = "rawget(_G, 'PROBE_ON') or rawget(_G, 'HERO_PROBE_ON')"


class Guard:
    """An import finder that replaces `run` of the host as soon as the module is loaded."""

    def __init__(self, file):
        self.file = file

    def find_spec(self, name, path=None, target=None):
        if name != HOST:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec:
            load = spec.loader.exec_module

            def exec_module(module):
                load(module)
                module.run = self.refusing(module.run)
            spec.loader.exec_module = exec_module
        return spec

    def refusing(self, play):
        def run(lua, *args, **kwargs):
            try:
                probe = lua.eval(PROBES)
            except Exception:  # what cannot be told is a battle
                probe = False
            if probe:
                return play(lua, *args, **kwargs)
            test = os.environ.get("PYTEST_CURRENT_TEST", "").rpartition(" (")[0] or "a process outside the tests"
            with open(self.file, "a", encoding="utf-8", newline="\n") as f:
                f.write(f"{test}\n")
            raise RuntimeError(f"{test} would play a battle on this machine: it belongs on the PC")
        return run


def install():
    file = os.environ.get(VARIABLE)
    if file:
        sys.meta_path.insert(0, Guard(file))
