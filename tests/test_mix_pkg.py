"""tools.mix_pkg on hand-written packs (SIM-11)."""
import hashlib
import json
from pathlib import Path

import pytest

from tools import mix_pkg


def make_pack(root, files, build="b", extra=None):
    root.mkdir(parents=True)
    rows = []
    for name, data in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        rows.append({"name": name, "size": len(data), "payload": 1, "sha256": hashlib.sha256(data).hexdigest()})
    (root / "manifest.json").write_text(json.dumps({"build": build, "index_unknown_field": 7, "entries": rows}))
    for name, data in (extra or {}).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    return root


@pytest.fixture
def packs(tmp_path):
    base = make_pack(tmp_path / "base", {"a": b"a0", "b": b"b0", "d/c": b"c0"}, "B",
                     extra={"jsone/x.json": b"j", ".hidden": b"h"})
    src = make_pack(tmp_path / "src", {"a": b"a1", "b": b"b1", "d/c": b"c0", "n": b"n1"}, "S")
    return base, src, tmp_path


def run(base, src, out, *entries):
    argv = ["--base", str(base), "--from", str(src), "--out", str(out)]
    for e in entries:
        argv += ["--entry", e]
    return mix_pkg.main(argv)


def manifest(out):
    return json.loads((out / "manifest.json").read_text())


def test_one_entry(packs, capsys):
    base, src, tmp = packs
    out = tmp / "o" / "igame"
    assert run(base, src, out, "a") == 0
    assert (out / "a").read_bytes() == b"a1" and (out / "b").read_bytes() == b"b0"
    m = manifest(out)
    assert [r["name"] for r in m["entries"]] == ["a", "b", "d/c"]
    assert m["entries"][0]["sha256"] == hashlib.sha256(b"a1").hexdigest()
    assert m["build"] == "B+S:1" and m["mixed"]["entries"] == ["a"] and m["index_unknown_field"] == 7
    line = capsys.readouterr().out
    assert "3 entries" in line and "changed 1, added 0" in line
    assert hashlib.sha256((out / "manifest.json").read_bytes()).hexdigest()[:16] in line


def test_several_and_duplicate_and_added(packs):
    base, src, tmp = packs
    out = tmp / "o"
    assert run(base, src, out, "b", "a", "n", "a") == 0
    m = manifest(out)
    assert m["mixed"]["entries"] == ["a", "b", "n"] and m["build"] == "B+S:3"
    assert [r["name"] for r in m["entries"]] == ["a", "b", "d/c", "n"]
    assert (out / "n").read_bytes() == b"n1"


def test_deterministic_and_no_path_or_time(packs):
    base, src, tmp = packs
    assert run(base, src, tmp / "o1", "a") == 0 and run(base, src, tmp / "o2", "a") == 0
    b1 = (tmp / "o1" / "manifest.json").read_bytes()
    assert b1 == (tmp / "o2" / "manifest.json").read_bytes()
    assert str(tmp).encode() not in b1


def test_unlisted_copied_dotfile_not(packs):
    base, src, tmp = packs
    out = tmp / "o"
    assert run(base, src, out, "a") == 0
    assert (out / "jsone" / "x.json").read_bytes() == b"j"
    assert not (out / ".hidden").exists()


def test_reject_no_entry(packs, capsys):
    base, src, tmp = packs
    assert run(base, src, tmp / "o") == 1
    assert not (tmp / "o").exists() and not (tmp / "o.partial").exists()
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_reject_absent_entry(packs):
    base, src, tmp = packs
    assert run(base, src, tmp / "o", "zzz") == 1 and not (tmp / "o.partial").exists()


def test_reject_missing_file(packs):
    base, src, tmp = packs
    (src / "a").unlink()
    assert run(base, src, tmp / "o", "a") == 1 and not (tmp / "o.partial").exists()


def test_reject_null_sha(packs):
    base, src, tmp = packs
    m = manifest(src)
    m["entries"][0]["sha256"] = None
    (src / "manifest.json").write_text(json.dumps(m))
    assert run(base, src, tmp / "o", "a") == 1 and not (tmp / "o.partial").exists()


def test_reject_same_sha(packs):
    base, src, tmp = packs
    assert run(base, src, tmp / "o", "d/c") == 1 and not (tmp / "o.partial").exists()


def test_reject_same_folder(packs):
    base, src, tmp = packs
    assert run(base, base, tmp / "o", "a") == 1


def test_reject_bad_manifest(packs):
    base, src, tmp = packs
    (src / "manifest.json").write_text("not json")
    assert run(base, src, tmp / "o", "a") == 1
    (src / "manifest.json").unlink()
    assert run(base, src, tmp / "o", "a") == 1
    (src / "manifest.json").write_text("{}")
    assert run(base, src, tmp / "o", "a") == 1
    assert run(src, base, tmp / "o", "a") == 1  # the other side broken
    (base / "manifest.json").unlink()
    assert run(base, src, tmp / "o", "a") == 1


def test_reject_out_exists_even_empty(packs):
    base, src, tmp = packs
    (tmp / "o").mkdir()
    assert run(base, src, tmp / "o", "a") == 1
    assert list((tmp / "o").iterdir()) == []


def test_reject_partial_exists(packs):
    base, src, tmp = packs
    (tmp / "o.partial").mkdir()
    assert run(base, src, tmp / "o", "a") == 1
    assert not (tmp / "o").exists() and (tmp / "o.partial").exists()


def test_reject_out_in_repo(packs):
    base, src, tmp = packs
    out = Path(mix_pkg.__file__).resolve().parent.parent / "never_built"
    assert run(base, src, out, "a") == 1 and not out.exists()


def test_reject_out_inside_pack(packs):
    base, src, tmp = packs
    assert run(base, src, base / "sub", "a") == 1 and not (base / "sub").exists()
    assert run(base, src, src / "sub", "a") == 1 and not (src / "sub").exists()


def test_failure_mid_copy_removes_partial_only(packs, monkeypatch):
    base, src, tmp = packs
    (tmp / "keep").mkdir()
    real = mix_pkg.shutil.copyfile
    calls = []

    def boom(a, b):
        calls.append(a)
        if len(calls) == 2:
            raise OSError("disk")
        return real(a, b)

    monkeypatch.setattr(mix_pkg.shutil, "copyfile", boom)
    with pytest.raises(OSError):
        run(base, src, tmp / "o", "a")
    assert not (tmp / "o").exists() and not (tmp / "o.partial").exists()
    assert (tmp / "keep").exists() and (base / "a").exists()


def test_partial_created_after_check_is_left_alone(packs, monkeypatch):
    base, src, tmp = packs
    real = Path.mkdir

    def racing(self, *a, **k):
        if self.name == "o.partial":
            real(self)  # another run creates it between the check and the mkdir
            (self / "theirs").write_text("x")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "mkdir", racing)
    with pytest.raises(FileExistsError):
        run(base, src, tmp / "o", "a")
    assert (tmp / "o.partial" / "theirs").exists() and not (tmp / "o").exists()
