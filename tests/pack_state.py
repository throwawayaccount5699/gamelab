"""The hot-update pack for one real-data test, with the hosted engine's per-process state put aside (OPT-48).

Why: `gamelab.sim.host` caches the schema pool once per process, not per work folder, and `tools.arena_odds` keeps one
runtime. A test that switches the pack in a process where an earlier test already read the schemas of another one plays
the new pack's Lua with the old pack's enums: every battle ends in a Lua error (MEASURED, 1 run: `RuntimeError`, a nil
field in `Src/game_module1.lua`). The commands switch once, before the first read, so only a test process meets this."""
import contextlib
import os
from unittest import mock


def _forget():
    from gamelab.sim import host
    from tools import arena_odds
    host._files.cache_clear()
    host.pool.cache_clear()
    arena_odds._LUA = None


@contextlib.contextmanager
def hot_update_pack():
    """GAMELAB_WORK_DIR as the commands set it, nothing cached before it, and nothing left after it."""
    from tools import mode_smoke
    with mock.patch.dict(os.environ):
        mode_smoke.use_hotupdate_pack()
        _forget()
        try:
            yield
        finally:
            _forget()
