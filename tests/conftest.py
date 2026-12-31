"""Keeps one test from changing what the tests after it see (OPT-21, ENV-5).

- **Battle history** (OPT-21): GAMELAB_HISTORY_DIR points at a temporary folder for the whole session, so no test
  reaches `tools.history.history_dir`'s work-folder default.
- **`GAMELAB_*` variables and the handlers of SIGINT, SIGTERM and SIGHUP** (ENV-5) are put back after every test,
  every class and every module: a variable the test added is deleted, one it changed or deleted gets its old value,
  and a handler it replaced is installed again. Nothing else in `os.environ` is touched (pytest itself changes
  `PYTEST_CURRENT_TEST` during a test). The class and module fixtures start before unittest's `setUpClass` and
  `setUpModule`, so a value set there stays for the class or the module and is gone after it.
- **The keep-awake switch is off** (ENV-5): GAMELAB_KEEP_AWAKE is "0" for the whole session, so no test and no
  child a test starts runs the real `caffeinate` (`tools.run_cost.keep_awake_off`).
- **No private file of this machine** (ENV-7): GAMELAB_PERSONAL_LIST, GAMELAB_ACCOUNT_VALUES, GAMELAB_REPLY_VALUES and
  GAMELAB_NOTES_DIR name nothing for the whole session, so no test, and no command a test starts, reads the real list,
  values files or notes folder. GAMELAB_TEST_WORK_DIR holds the sentence with which `scripts/check_personal.py` accepts a
  made-up GAMELAB_WORK_DIR on a machine with account data (its `misled`). With malformed ones at the default places, 11 tests of 2 files failed (MEASURED, 1 run,
  2026-12-23).
- **Without the React bundle, tests that draw a page skip**: on a machine without Node or its packages a test that asked
  for a page and failed, however the failure looked, is reported as skipped with the reason that `ui.Missing` gives. A test
  that passes stays passed; one that draws in a child process says so (`can_draw`). `scripts/pr_gate.py` fails on its `web ui` line then, so such a run is no pass.

Why. A command owns its process, so it may set process-wide state and leave it; a test that calls the command
in-process passes that state to every later test. Two measurements on the Mac workstation, 2026-12-22, before this
file restored anything:

- 20 places in `tools/` and `gamelab/` set GAMELAB_WORK_DIR to the hot-update folder when it is unset. That folder
  has no `captures/`, so 9 real-data tests skipped in the full run and passed when run alone (MEASURED, 9 of 9; 30
  tests in the first 7 files looked at left the variable changed, 23 of them in `tests/test_nearby.py`).
- `tools.capture_run.main` ends by ignoring SIGTERM, SIGHUP and SIGINT. After `tests/test_capture_run.py` the pytest
  process ignored all three (MEASURED, 1 run), and so did every child started later: an ignored signal is inherited.
  `caffeinate` then never ended on SIGTERM and `tools.run_cost.keep_awake` waited its full 5 s each time, about 40
  times a run: `tests/test_capture_run.py tests/test_winprob.py` took 207 to 213 s together (MEASURED, 5 runs).

A handler that `signal.getsignal` reports as None was installed from C and cannot be installed again from Python: it
is left alone."""
import os
import signal

import pytest

from gamelab.web import ui

_SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))


def _snapshot():
    return ({k: v for k, v in os.environ.items() if k.startswith("GAMELAB_")},
            {s: signal.getsignal(s) for s in _SIGNALS})


def _restore(snap):
    env, handlers = snap
    for k in [k for k in os.environ if k.startswith("GAMELAB_") and k not in env]:
        del os.environ[k]
    for k, v in env.items():
        if os.environ.get(k) != v:
            os.environ[k] = v
    for s, saved in handlers.items():
        if saved is not None and signal.getsignal(s) is not saved:
            signal.signal(s, saved)


@pytest.fixture(scope="session", autouse=True)
def _history_dir(tmp_path_factory):
    old = os.environ.get("GAMELAB_HISTORY_DIR")
    os.environ["GAMELAB_HISTORY_DIR"] = str(tmp_path_factory.mktemp("history"))
    yield
    if old is None:
        os.environ.pop("GAMELAB_HISTORY_DIR", None)
    else:
        os.environ["GAMELAB_HISTORY_DIR"] = old


@pytest.fixture(scope="session", autouse=True)
def _keep_awake_off():
    old = os.environ.get("GAMELAB_KEEP_AWAKE")
    os.environ["GAMELAB_KEEP_AWAKE"] = "0"
    yield
    if old is None:
        os.environ.pop("GAMELAB_KEEP_AWAKE", None)
    else:
        os.environ["GAMELAB_KEEP_AWAKE"] = old


@pytest.fixture(scope="session", autouse=True)
def _no_private_files(tmp_path_factory):
    """The personal check's list, values file and notes folder of this machine are out of reach."""
    empty = tmp_path_factory.mktemp("private")
    names = {"GAMELAB_PERSONAL_LIST": "personal.list", "GAMELAB_ACCOUNT_VALUES": "account-values.txt",
             "GAMELAB_REPLY_VALUES": "reply-values.txt", "GAMELAB_NOTES_DIR": "no-notes"}
    old = {name: os.environ.get(name) for name in (*names, "GAMELAB_TEST_WORK_DIR")}
    os.environ.update({name: str(empty / file) for name, file in names.items()})
    os.environ["GAMELAB_TEST_WORK_DIR"] = "a test planted this work folder and its data is made up"
    yield
    for name, value in old.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


@pytest.fixture(scope="module", autouse=True)
def _process_state_of_the_module():
    snap = _snapshot()
    yield
    _restore(snap)


@pytest.fixture(scope="class", autouse=True)
def _process_state_of_the_class():
    snap = _snapshot()
    yield
    _restore(snap)


@pytest.fixture(autouse=True)
def _process_state_of_the_test():
    snap = _snapshot()
    yield
    _restore(snap)


_built, _undrawn = ui.built, []  # the pages asked for in vain since the test began


_answers = {}  # {PATH: the reason}: the build script takes a moment to say it, and some tests ask for thousands of pages


def _noted_built():
    path = os.environ.get("PATH")
    if path not in _answers:
        try:
            return _built()
        except ui.Missing as e:
            _answers[path] = str(e)
    _undrawn.append(_answers[path])
    raise ui.Missing(_answers[path])


ui.built = _noted_built


def _no_bundle():
    """Why this machine cannot draw, or None. Asked again: a test may hide Node from itself."""
    try:
        _built()
    except ui.Missing as e:
        return str(e)
    except ui.RenderError:
        pass
    return None


def _skipped(why):
    return f"no page can be drawn: {why}"


@pytest.fixture
def can_draw():
    """For a test that draws in a process of its own, where the rule below cannot see it."""
    why = _no_bundle()
    if why:
        pytest.skip(_skipped(why))


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    _undrawn.clear()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.failed and (_undrawn or call.excinfo and isinstance(call.excinfo.value, ui.Missing)):
        why = _no_bundle()
        if why:
            report.outcome, report.longrepr = "skipped", (str(item.path), item.location[1] or 0, f"Skipped: {_skipped(why)}")
    return report
