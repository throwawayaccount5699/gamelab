"""The template matcher of a game route (ENV-4 part 3, step 12b): a child process that matches PNG files.

    <AdbAutoPlayer's python> tools/macro_runner.py      # started by tools.macro.Matcher, never by hand

Why a child: a route (gamelab/macro.py) waits for screens, and a screen shows when one of its template images is
found in a screenshot. AdbAutoPlayer (AAP, vendored unchanged in third_party/adb_auto_player/) already does that
matching for its own commands, with OpenCV, and OpenCV is not in the project's venv. So this file runs under AAP's
interpreter (`tools.autoplay.interpreter()`, with `PYTHONPATH=third_party`), and calls AAP's own function instead of
copying it: `TemplateMatcher.find_template_match` (READ IN CODE,
third_party/adb_auto_player/template_matching/template_matcher.py:67-99: `cv2.matchTemplate` with
`TM_CCOEFF_NORMED`, the best match, returned when it is at or above the threshold, else None). MEASURED (1 run,
on a Mac): the import below works under the bundled interpreter (Python 3.13.9, OpenCV 5.0.0) with no
device, and loads no module of `adb_auto_player.device`, `.games` or `.game`
(tests/test_macro_check.py, `test_the_child_imports_no_device_or_game_module`).

What it does not do: it takes no screenshot and sends no input. It reads the PNG files it is
handed and nothing else; the screenshot and the taps have one path, `tools.emu`, in the parent.

Protocol: one JSON object per line on stdin, one per line on stdout. The first line out is `{"ready": true}`.

    request  {"op": "find", "image": PATH, "templates": [{"name", "path", "threshold", "region"}]}
    answer   {"ok": true, "size": [w, h], "hits": {name: {"x", "y", "confidence"} | null}}
             {"ok": false, "error": TEXT}

`x`, `y` are the centre of the match in pixels of the whole image; `threshold` is 0 to 1; `region` is null or
`[x0, y0, x1, y1]` as fractions of the image. The region is cut from the image before matching and its offset is
added back, so a template at a fixed place costs a small match (a whole 1080x1920 match costs about
0.3 s). The cut is rounded outwards to whole pixels. An image or a template that cannot be read, a template
larger than its region, a request that breaks the format, an unknown `op` and a line that is not JSON each answer
`ok: false`, and the child goes on. End of input ends it with exit 0.

Templates are cached by path and modification time (a crop made again with `tools.macro crop --force` is read
again). They are decoded as AAP decodes its own (`IO.load_image`, image_manipulation/io.py:46-49: `cv2.imdecode`,
`IMREAD_COLOR`), so a screenshot with an alpha channel and a template without one have the same three channels.

A template needs a shape. MEASURED (1 run each, pictures drawn for it): a one-colour 120x60 template hits
a 1080x1920 picture whose corner is one other colour, at the corner, with confidence 1.0; a one-colour 30x20 template
hits neither that picture nor any of 20 recorded shots. `TM_CCOEFF_NORMED` divides by the template's variance, so
with none the score is noise. Nothing here refuses such a template: `tools.macro check` shows it as wrong hits.

Two details of the vendored code that this file works around without changing it:
- `ConfidenceValue(1)` reads a whole number as a percentage (models/confidence_value.py, `_normalize_numeric_value`),
  so the threshold is passed as a float.
- `_validate_template_size` writes both images to `debug/` under the current folder before it raises
  (template_matcher.py:268-283). The size is checked here first, so that write is never reached; the parent also
  starts the child in a folder outside the repository.
"""
import json
import math
import os
import sys


def libs():
    """OpenCV, numpy and the vendored matcher. Imported on demand: this file compiles in the venv, which has none."""
    import cv2
    import numpy
    from adb_auto_player.models import ConfidenceValue
    from adb_auto_player.template_matching import TemplateMatcher
    return cv2, numpy, ConfidenceValue, TemplateMatcher


class Refused(Exception):
    """The text of an `ok: false` answer."""


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class Runner:
    def __init__(self):
        self.cv2, self.numpy, self.confidence, self.matcher = libs()
        self.cache = {}   # template path -> (modification time in ns, image)

    def read(self, path, what):
        try:
            data = self.numpy.fromfile(path, dtype=self.numpy.uint8)
            image = self.cv2.imdecode(data, self.cv2.IMREAD_COLOR) if data.size else None
        except (OSError, self.cv2.error) as exc:
            raise Refused(f"{what} {path}: cannot be read: {exc}") from None
        if image is None:
            raise Refused(f"{what} {path}: not an image")
        return image

    def template(self, path):
        try:
            stamp = os.stat(path).st_mtime_ns
        except OSError as exc:
            raise Refused(f"template {path}: cannot be read: {exc}") from None
        cached = self.cache.get(path)
        if cached is None or cached[0] != stamp:
            cached = self.cache[path] = (stamp, self.read(path, "template"))
        return cached[1]

    def find(self, request):
        image_path, templates = request.get("image"), request.get("templates")
        if not isinstance(image_path, str) or not isinstance(templates, list):
            raise Refused("find needs image, a path, and templates, a list")
        image = self.read(image_path, "image")
        height, width = image.shape[:2]
        hits = {}
        for entry in templates:
            if not isinstance(entry, dict):
                raise Refused("a template must be an object with name, path, threshold and region")
            name, path, threshold, region = (entry.get(key) for key in ("name", "path", "threshold", "region"))
            if not isinstance(name, str) or not isinstance(path, str):
                raise Refused("a template needs name and path, both text")
            if name in hits:
                raise Refused(f"template {name}: the name is used twice")
            if not _number(threshold) or not 0 < threshold <= 1:
                raise Refused(f"template {name}: threshold must be a number above 0 and at most 1")
            left, top, right, bottom = 0, 0, width, height
            if region is not None:
                if (not isinstance(region, list) or len(region) != 4 or not all(_number(v) for v in region)
                        or not (0 <= region[0] < region[2] <= 1 and 0 <= region[1] < region[3] <= 1)):
                    raise Refused(f"template {name}: region must be null or x0, y0, x1, y1 as fractions, "
                                  "with x0 < x1 and y0 < y1")
                # outwards to whole pixels; the 1e-9 keeps 0.1 * 1080 = 108.00000000000001 at 108
                left, top = math.floor(region[0] * width + 1e-9), math.floor(region[1] * height + 1e-9)
                right = min(width, math.ceil(region[2] * width - 1e-9))
                bottom = min(height, math.ceil(region[3] * height - 1e-9))
            template = self.template(path)
            template_height, template_width = template.shape[:2]
            if template_width > right - left or template_height > bottom - top:
                raise Refused(f"template {name}: {template_width}x{template_height} is larger than its region, "
                              f"{right - left}x{bottom - top}")
            match = self.matcher.find_template_match(image[top:bottom, left:right], template,
                                                     threshold=self.confidence(float(threshold)))
            hits[name] = None if match is None else {
                "x": left + int(match.box.x), "y": top + int(match.box.y), "confidence": float(match.confidence)}
        return {"ok": True, "size": [width, height], "hits": hits}

    def answer(self, line):
        try:
            request = json.loads(line)
        except ValueError:
            return {"ok": False, "error": "the line is not JSON"}
        if not isinstance(request, dict):
            return {"ok": False, "error": "the line is not a JSON object"}
        if request.get("op") != "find":
            return {"ok": False, "error": f"unknown op {request.get('op')!r}"}
        try:
            return self.find(request)
        except Refused as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:   # an error inside OpenCV or the vendored matcher: answer, and stay up
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def main():
    out = sys.stdout
    sys.stdout = sys.stderr   # the real stdout carries the protocol only, whatever a library prints

    def say(message):
        out.write(json.dumps(message) + "\n")
        out.flush()

    runner = Runner()
    say({"ready": True})
    for line in sys.stdin:
        say(runner.answer(line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
