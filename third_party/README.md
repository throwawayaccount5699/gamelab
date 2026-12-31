# Third-party code

## adb_auto_player

- **What:** the Python package of AdbAutoPlayer, a template-matching automation for AFK Journey (and other games)
  over adb. Used by `tools/autoplay.py` to walk the Android client through its screens in emulator tests (SRV-9).
- **Source:** github.com/AdbAutoPlayer/AdbAutoPlayer, version **12.13.9** (the package inside the maintainer's local
  AdbAutoPlayer.app; upstream's latest tag at the time). Authors: yulesxoxo, Vale.
- **License:** MIT, `adb_auto_player/LICENSE` (copyright 2024 AdbAutoPlayer). Ported with the maintainer's approval
  (2026-12-01).
- **Changes:** two, each marked `gamelab:` in the code. (1) `device/adb/xiaomi_input.py` had a pasted
  `getevent -p` keycode listing in a docstring, which `scripts/check_no_game_data.py` reads as a possible embedded
  dump; the listing was removed. (2) `device/adb/adb_controller.py` `start_game` launches with `monkey`, which
  MuMuPlayer's Android 12 image lacks (MEASURED: `monkey: inaccessible or not found`, and the game silently did not
  start); it now falls back to `am start` on the resolved launcher activity. Nothing else is changed, so a newer
  upstream version can be dropped in the same way and these two re-applied.
- **Not here:** its template images (`games/<game>/templates/*.png`) are crops of the game's screen, which the data
  policy keeps out of the repository. Copy them, with the app's `data/` folder, into the work folder:
  `WORK/adbautoplayer/games/afk_journey/` and `WORK/adbautoplayer/data/`, and its settings (`ADB.toml`,
  `AFKJourney.toml`) into `WORK/adbautoplayer/config/`. Set `streaming = false` in that ADB.toml unless the
  interpreter has PyAV.
- **Dependencies:** not in pyproject.toml (opencv, numpy, pydantic, adbutils, pillow, psutil, anyio, rapidocr,
  onnxruntime, ...). The CI suite does not import this package. Run it with a Python that has them; by default
  `tools/autoplay.py` uses the one bundled with AdbAutoPlayer.app.

## The npm packages of the website (`webui/`)

- **What:** the six packages that draw the site's pages on the server, allowed by the maintainer for this machine and CI, pinned
  in `webui/package.json`: `@astryxdesign/core` and `@astryxdesign/theme-neutral` 0.7.36, `react` and `react-dom` 19.3.1,
  `@stylexjs/stylex` 0.19.2, `esbuild` 0.28.2. A seventh needs the maintainer's yes. The lock file adds what they need:
  `scheduler`, `styleq`, `lucide-react` and esbuild's program for the machine.
- **Source:** registry.npmjs.org, fetched by `scripts/webui_build.py --install` (`npm ci --ignore-scripts`: no install script
  runs). Nothing of them is committed.
- **License:** MIT for all but `lucide-react` (ISC). The two style files of Astryx carry no licence text, so the build puts a
  line at the top of the copies in `gamelab/web/static/` (git-ignored).
- **Changes:** none.

## LuaJIT and lupa (nothing of them is stored here, except the lines of the patches)

- **What:** the optional engine of the simulator (`gamelab/luajit`, SIM-23). `tools/luajit_build.py` takes the source of **lupa 2.8**,
  the version and hash in `uv.lock`, from PyPI. LuaJIT 2.1 lies in it. Both are compiled into the work folder.
- **License of LuaJIT:** MIT, copyright 2005 to 2026 Mike Pall; it holds code of Lua, MIT, copyright 1994 to 2012 Lua.org, PUC-Rio.
  The text is in `gamelab/luajit/patches/COPYRIGHT`, because the patches quote LuaJIT's lines. Our changes in them are under the same license.
- **Lua 5.4** (MIT, copyright 1994 to 2025 Lua.org, PUC-Rio): patches 0006 to 0009 and the sort in `gamelab/luajit/rt.lua` follow its
  `ltable.c`, `lstring.c` and `ltablib.c` step by step. Its notice is in the same `COPYRIGHT`.
- **License of lupa:** MIT, copyright 2010 to 2017 Stefan Behnel, `LICENSE.txt` in its source.
- A build holds all three. Whoever passes one on must add these texts; a build with a cache must not be passed on at all: the cache is
  translated game code ([data policy](../docs/data-policy.md)).
