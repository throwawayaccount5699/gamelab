"""The guard of the process that runs the tests. pytest and unittest both load this before any test module; a file that is
run by itself loads it with `import tests`. tests/test_no_pc_config.py covers it, and
tests/test_kill_guard.py the last rule.

- **No PC config of this machine**: GAMELAB_PC_CONFIG names a file that is missing, whatever it named outside. Commands that
  the tests start inherit it. A test that needs a config names its own.
- **No exec in place of the tests**: os.execv and os.execve, which every other os.exec* calls, raise in this process unless a
  test patches them. A forked child may still exec.
- **No signal to process 1 or lower**: os.kill and os.killpg raise for such a number, whatever the signal, in a forked child too.
  On Linux os.killpg(1, s) is kill(-1): it ends every process of the user."""
import os
from pathlib import Path

NO_PC_CONFIG = Path(__file__).resolve().with_name("no-pc-config") / "pc.json"


def _guarded(real, tests=os.getpid()):
    def guarded(path, *args):
        if os.getpid() == tests:
            raise AssertionError(f"a test would start a program in place of the tests: {path}")
        return real(path, *args)
    return guarded


def _to_one_process(name, real):
    def guarded(number, s):
        if type(number) is not int or number <= 1:  # True is an int, and it is 1
            raise AssertionError(f"a test would signal process 1 or lower, or no number: os.{name}({number!r}, {s!r})")
        return real(number, s)
    return guarded


os.environ["GAMELAB_PC_CONFIG"] = str(NO_PC_CONFIG)
os.execv, os.execve = _guarded(os.execv), _guarded(os.execve)
for _name in ("kill", "killpg"):
    if hasattr(os, _name):  # Windows has no killpg
        setattr(os, _name, _to_one_process(_name, getattr(os, _name)))
