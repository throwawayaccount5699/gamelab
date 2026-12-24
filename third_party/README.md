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
