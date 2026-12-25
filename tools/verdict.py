"""Count the captured starts of client-played battles and what followed each of them (SIM-21).

    .venv/bin/python -m tools.verdict list [--root DIR]
    .venv/bin/python -m tools.verdict levels [--root DIR]
    .venv/bin/python -m tools.verdict check --run NAME | --rows FILE [--wrong]
    python -m tools.verdict check --play  # on the machine that plays: scripts/pc.py start NAME ... -- tools.verdict check --play
    GAMELAB_WORK_DIR=<the pack's work folder> python -m tools.verdict play --pack NAME [--main DIR] [--root DIR]

Why: `gamelab.verdict` says what the sequel of a start is good for; this command finds the starts. Nothing is sent
and nothing is written. `list` and `levels` only decode; `levels` counts the influence levels of the same starts (LD-15,
`gamelab.verdict.level_lines`), which `tools.check_stage` does for the stage module alone.

Starts are found by message type and not by a list of modules, so a mode captured later is counted with no new code
(READ IN CODE, the schemas of `cs_common` and of the modules that wrap them): a start request is a `cs.Up` that holds a
`cs_common.Up_StartBattle` or `Up_StartBattleRound`, a start reply a `cs.Dn` that holds a `Dn_StartBattle` or
`Dn_StartBattleRound`, an end a `cs.Dn` that holds a `Dn_EndBattle`, and a refused end an error reply to a request that
holds an `Up_EndBattle`. The module is the set `req` or `reply` field. Request and reply are paired by `cliSeq`.

Only the official gate streams of `tools.replay_battles.capture_streams` are read, never a stream of our own server. Frames
are numbered as `replay_battles.battles_in` numbers them: a push and a frame that does not parse are skipped and counted.
A start that two folders hold is counted once, by the server's time and the bytes of its reply; the copy that can be
compared is kept, else the first.

`--root DIR` reads the capture folders under DIR instead of the main work folder's. `list` and `levels` print counts only:
no folder, account, battle or seed. Exit code 0 with one start or more; 1 with no start, no key, no decoded pack, no such
folder or a damaged official stream; 2 for a wrong command line.

`play` plays battles, so it is for the machine that plays them, as the child of one pack. It takes the starts that have a
request, a BtData and a version label that `gamelab.packs` maps to NAME, whatever followed them, and builds each from the
start reply and the request: the group's one field, the request's first team, the client's auto button
(`ults="auto"`), on a runtime in the hotfix mode of the label. A start with an influence level is played again without it,
one without a level again with the level an earlier start of the same battle in its stream had. `influenceID` is the only
thing that changes; that this is the whole effect of a level is ASSUMED outside the stage module.

The enemy is the battle group's only in the modules that are known to fight it (`gamelab.verdict.GROUP_ENEMY`). In the maze
it is the monster that the request names (`arg.mazeObjectID`), with its wave, scene and field skill, in the latest room that
the stream has sent before the start; `confirmBattle` replaces a monster of the room, as the client does (READ IN CODE,
hu_game_common3 65197-65225). A start whose enemy is not known gets a row with the reason and is not played: another module
(`enemy not known`), a monster that is not in the room (`monster not found`), is there twice (`monster found twice`) or has
lost health already (`monster damaged`: how the battle takes that over is not read), or a maze start whose end was refused
(`monster not confirmed`: no accepted end shows whom it fought).

It prints one line of JSON per row (`gamelab.verdict.base_row`) and at the end `played P`, the number of rows. `right` is
only on a compared start, `outcome_equal` only with an accepted end. A start whose battle group has more than one field
(`multi-field`) or is not in the pack (`unknown group`) gets one row that says so in `unplayed` and no result; an engine
error gives a row with `error`, the class of the error and nothing of its text. No row holds a folder name, an account, a hero, a seed or a level's value. Exit code
0 when every start of the pack gave a row; 1 as above, and for a hotfix folder that is not whole; 2 for a wrong command
line, an unknown pack or a work folder that is not the pack's.

`check --play` starts one `play` for each pack that is there, one after another, and prints a head (the digest of the engine,
that of the code that builds and judges a start, and each pack's hash), the rows and an end line with their number and a
digest over the head and the rows, each on a line that begins with `verdict-head`,
`verdict-row` or `verdict-end`, then what the rows add up to. It writes no file: the rows are in the log of the run, which
`scripts/pc.py fetch` brings. `check --run NAME` reads that log and `check --rows FILE` any file like it, lays the rows
onto the starts of this machine by key and prints the same lines from the same count (`gamelab.verdict.tally`). A start is
not played (`not played Q`) when it has no row or lacks its what-if (`no row`), when the run had not its pack (`no pack`),
when the engine or a pack of the run is not shown to be this machine's (`other engine`), when the code is not (`other code`),
when the row says something else about the start than this machine's captures (`differs`), when the row has no play
(its `unplayed`) or when it was played against another enemy than the one in the server's accepted end (`other enemy`). A
compared start that is not played stays in M, so no row can make the count smaller; one that is apart stays apart, whatever
its row says. `--wrong` adds a line for each wrong start, known by its key.
Exit code 0 when every compared start is played and right; 1 when the count is not whole (a start not played, a row of
no start here, rows that cannot be read, no log, a child that failed) or empty; else 25 when a start is wrong; 2 usage.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import defaultdict, namedtuple
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import hotfix, packs, verdict  # noqa: E402
from gamelab.framing import Framing  # noqa: E402
from gamelab.paths import REPO_ROOT, work_dir  # noqa: E402
from gamelab.server import battle, codec  # noqa: E402

UP_STARTS = ("cs_common.Up_StartBattle", "cs_common.Up_StartBattleRound")
DN_STARTS = ("cs_common.Dn_StartBattle", "cs_common.Dn_StartBattleRound")
UP_END, DN_END = "cs_common.Up_EndBattle", "cs_common.Dn_EndBattle"

# What builds, plays and judges a start beside the engine of tools.history: a run of other code is not read as this one's.
CODE_FILES = ("gamelab/hotfix.py", "gamelab/server/battle.py", "gamelab/verdict.py", "tools/replay_battles.py",
              "tools/verdict.py")

# starts: verdict.Start of every distinct start; errors: error replies to a start; again: starts seen in another folder
# too; orphans: ends with no start; damaged: how many official streams are damaged (then nothing else is read);
# messages: the Messages of a start by its place.
Captured = namedtuple("Captured", "starts errors again orphans damaged messages")
# The reply's BtData, the request, the accepted Dn_EndBattle and the monster of a maze start; None if none.
Messages = namedtuple("Messages", "data up end monster")


def _first(m, names):
    from tools.lineup import _find
    return next((x for n in names for x in _find(m, n)), None)


def _frames(path, cls, key):
    """(frame number, message) of one direction of a gate stream; a push or a frame that does not open or parse is
    skipped, and counted in the numbering."""
    from google.protobuf.message import DecodeError
    from tools.replay_battles import PUSH
    if not path.is_file():
        return
    for i, (_, body) in enumerate(Framing("len:u32be").feed(path.read_bytes())):
        try:
            flag, _, data = codec.open_body(body, key)
            if flag & PUSH != PUSH:
                yield i, cls.FromString(data)
        except (codec.CodecError, DecodeError):
            continue


def _line(module, up):
    """The tower (season type and race) or the trial that the request `up` names, else the module: starts of one line are
    steps of one ladder."""
    arg = up.arg if up is not None else None
    if arg is not None and arg.HasField("tower"):
        return f"tower {arg.tower.seasonType} {arg.tower.race}"
    if arg is not None and arg.HasField("idolTower"):
        return f"trial {arg.idolTower.trialID}"
    return module


def _data(reply):
    name = "roundData" if reply.DESCRIPTOR.name == "Dn_StartBattleRound" else "data"
    return getattr(reply, name) if reply.HasField(name) else None


def _room(reply, room):
    """The monsters of the current maze room after the maze reply `reply`; `room` are those before it."""
    kind = reply.WhichOneof(reply.DESCRIPTOR.oneofs[0].name)
    x = getattr(reply, kind) if kind else None
    fields = getattr(getattr(x, "DESCRIPTOR", None), "fields_by_name", ())
    if kind == "confirmBattle":
        return [x.monster if m.id == x.monster.id else m for m in room]
    if "maze" in fields:
        x, fields = x.maze, x.maze.DESCRIPTOR.fields_by_name
    return list(x.room.monsters) if "room" in fields else room


def _enemy(module, data, up, room):
    """(monster, reason): the maze monster that a start fights, or why its enemy is not known; (None, None) for the group's."""
    if module in verdict.GROUP_ENEMY:
        return None, None
    if module not in verdict.ROOM_ENEMY:
        return None, verdict.UNKNOWN_ENEMY
    found = [m for m in room if data is not None and up is not None and m.battleMonsterID
             and (m.id, m.battleGroupID) == (up.arg.mazeObjectID, data.groupID)]
    if len(found) != 1:
        return None, verdict.SEVERAL if found else verdict.NO_MONSTER
    return found[0], verdict.DAMAGED if found[0].defeated or len(found[0].monsterDyns) else None


def _enemies(rounds):
    """What `verdict.enemy_digest` takes, of `msg.BtInputRound` messages."""
    return [(r.oppo.monster.monsterWaveIDs, r.sceneID, r.fieldSkillID) for r in rounds]


def _input(data, up, monster):
    """A digest of what a start is built from: the reply's BtData, the request's first team and the monster it names. It is of
    the decoded messages alone, so a cleaned copy of the stream (tools.clean_streams) gives the same."""
    team = getattr(up.fields[0], "self") if up is not None and len(up.fields) else None
    parts = (b"-" if m is None else b"+" + m.SerializeToString(deterministic=True) for m in (data, team, monster))
    return hashlib.sha256(b"".join(hashlib.sha256(p).digest() for p in parts)).hexdigest()[:16]


def _start(place, module, data, up, monster, no_enemy, svr_ms):
    players = data.self.players if data is not None else ()
    return verdict.Start(
        place=place, module=module, svr_ms=svr_ms,
        mode=None if data is None else int(data.mode), group=None if data is None else int(data.groupID),
        uid=int(players[0].uid) if len(players) else None, level=None if data is None else int(data.influenceID),
        own_gs=sum(int(h.gs) for p in players for h in p.heroes),
        line=_line(module, up), attempt=None if up is None else int(up.attemptCnt),
        record=None if up is None else bool(up.isNoSaveFormation), fields=0 if up is None else len(up.fields),
        input=_input(data, up, monster), no_enemy=no_enemy)


def _read_stream(folder, num, dn, up_cls, dn_cls, key):
    """([(start, key of the start, its Messages)], error replies, ends with no start, version labels) of one gate stream."""
    from tools.replay_battles import battle_digest, find_battles
    begun, ended = {}, {}  # cliSeq -> the start request; cliSeq -> (module, end request)
    for _, m in _frames(dn.with_name(dn.name.replace("_dn.bin", "_up.bin")), up_cls, key):
        start, end = _first(m, UP_STARTS), _first(m, (UP_END,))
        if start is not None:
            begun[m.cliSeq] = start
        elif end is not None:
            ended[m.cliSeq] = (m.WhichOneof("req"), end)
    events, keys, errors, labels = [], [], 0, set()
    sent, ends, room = [], {}, []  # (BtData, request, monster) of each start; frame number -> accepted end; maze monsters
    for i, m in _frames(dn, dn_cls, key):
        if m.HasField("error"):
            if m.cliSeq in begun:
                errors += 1
            elif m.cliSeq in ended:
                module, end = ended[m.cliSeq]
                events.append(verdict.End(module, i, None, int(end.output.control)))
            continue
        labels.update(int(o.btSvrVersion) for path, _, o in find_battles(m)
                      if o.btSvrVersion and "btrecord" not in path.lower())
        module, start, end = m.WhichOneof("reply"), _first(m, DN_STARTS), _first(m, (DN_END,))
        if start is not None:
            data, up = _data(start), begun.get(m.cliSeq)
            monster, no_enemy = _enemy(module, data, up, room)
            sent.append((data, up, monster))
            events.append(_start((folder, num, i), module, *sent[-1], no_enemy, m.svrMs))
            keys.append((module, m.svrMs, hashlib.sha256(start.SerializeToString(deterministic=True)).digest()))
        elif end is not None:
            o, ends[i] = end.output, end
            events.append(verdict.End(module, i, int(end.result), int(o.control), int(o.btSvrVersion),
                                      sum(int(r.Input.oppoGs) for r in o.rounds), battle_digest(end.data, o),
                                      verdict.enemy_digest(module, _enemies([r.Input for r in o.rounds]))))
        elif module == "maze":
            room = _room(m.maze, room)
    starts, orphans = verdict.pair(events)
    messages = [Messages(data, up, ends.get(s.sequel_frame), monster) for s, (data, up, monster) in zip(starts, sent)]
    return list(zip(starts, keys, messages)), errors, orphans, labels


def read_starts(root, pool, key):
    """`Captured` of every official gate stream in the capture folders under `root`."""
    from google.protobuf import message_factory
    from tools.replay_battles import capture_streams
    up_cls, dn_cls = (message_factory.GetMessageClass(pool.FindMessageTypeByName(n)) for n in ("cs.Up", "cs.Dn"))
    streams, _, _, damaged = capture_streams(root, key)
    if damaged:
        return Captured([], 0, 0, 0, len(damaged), {})
    found, errors, orphans, labels = [], 0, 0, defaultdict(set)
    for folder, num, dn in streams:
        rows, e, o, seen = _read_stream(folder, num, dn, up_cls, dn_cls, key)
        found += rows
        errors, orphans = errors + e, orphans + o
        labels[folder] |= seen
    kept = {}
    for start, same, _ in found:
        start = verdict.with_version(start, labels[start.place[0]])
        if same not in kept or (verdict.classify(kept[same])[1] and not verdict.classify(start)[1]):
            kept[same] = start
    return Captured(list(kept.values()), errors, len(found) - len(kept), orphans, 0,
                    {start.place: messages for start, _, messages in found})


def _load(root):
    """`Captured` of `root` (None: the main work folder's captures), or a text that says why there is none."""
    from tools.check_stage import _switch_to_hotupdate
    _switch_to_hotupdate()
    from gamelab.sim import host
    from tools.capture_coverage import main_work
    if not host.available():
        return "no decoded pack in the work folder: run tools.decode_pkg (or set GAMELAB_WORK_DIR)"
    key = codec.request_key()
    if key is None:
        return "no request key in the work folder's keys/ (LD-9)"
    root = root if root is not None else main_work() / "captures" / "streams"
    if not root.is_dir():
        return "the root is not a folder of capture folders"
    try:
        got = read_starts(root, host.pool(), key)
    except SystemExit:  # capture_streams names the folder in its message, which is not printed here
        return "a capture folder could not be read: python -m tools.replay_battles --captures names it"
    if got.damaged:
        return f"damaged official streams: {got.damaged} (python -m tools.replay_battles --captures names them)"
    return got if got.starts else "no captured start"


class Engines:
    """The hosted engine, one runtime for each hotfix mode: the config lookup and the battle of `play_rows`."""

    def __init__(self):
        self._by_mode = {}

    def _engine(self, mode):
        if mode not in self._by_mode:
            self._by_mode[mode] = battle.Engine(hotfix=mode)
        return self._by_mode[mode]

    def cls(self, name):
        return self._engine("off").cls(name)  # the pool is the pack's, whatever the mode; no runtime starts

    def field(self, mode, group):
        return self._engine(mode).field(group)

    def play(self, mode, msg):
        from gamelab.sim import host
        eng = self._engine(mode)
        try:
            return host.run(eng._runtime(), host.lua_shape(msg), ults="auto")
        except Exception as e:  # a Lua error leaves the engine mid-battle: the next battle starts a new runtime
            eng._lua = None
            raise battle.EngineError(str(e)) from e


def _error(e):
    """The class of an engine error, of what it was raised from when there is one. Its text can name a hero or a script."""
    return type(e.__cause__ or e).__name__


def play_rows(got, pack, main_dir, mode_of, engines):
    """The rows of `play`: every playable start of `got` (a Captured) with a version label of `pack`.
    `mode_of(label)` is the hotfix mode; `engines` has `cls`, `field(mode, group)` and `play(mode, msg)` as `Engines`."""
    from tools import replay_battles
    cls = engines.cls
    for s in got.starts:
        if not verdict.playable(s) or packs.pack_of(s.version, main_dir) != pack:
            continue
        data, up, end, monster = got.messages[s.place]
        mode = mode_of(s.version)
        row = verdict.base_row(s, pack, mode)
        if s.no_enemy:
            yield {**row, "unplayed": s.no_enemy}
            continue
        try:
            look = engines.field(mode, s.group)
        except battle.EngineError as e:
            yield {**row, "error": _error(e)}
            continue
        if look is None or look[0] != 1:
            yield {**row, "unplayed": verdict.NO_GROUP if look is None else verdict.MULTI_FIELD}
            continue
        _, tid, scene, waves = look
        if monster is not None:  # a scene of 0 leaves the field's (READ IN CODE, hu_game_module1 93936-93941)
            scene, waves = monster.battleSceneID or scene, [monster.battleMonsterID]
        team = battle.input_round(cls, cls("msg.BtInputRound")(roundID=1), up.fields[0].self, tid, scene, waves)
        if monster is not None and monster.battleFieldSkillID:
            team.fieldSkillID = monster.battleFieldSkillID
        row["enemy"] = verdict.enemy_digest(s.module, _enemies([team]))
        plays, second = [("start", None)], verdict.what_if(s)
        if second:
            plays.append(second)
        for kind, level in plays:
            msg = battle.bt_msg(cls, data, [team])
            if level is not None:
                msg.data.influenceID = level
            row = {**row, "kind": kind}
            try:
                out = engines.play(mode, msg)
            except battle.EngineError as e:
                yield {**row, "error": _error(e)}
                continue
            outcome = replay_battles.outcome_of_engine(out)
            more = {}
            if kind == "start":
                more = verdict.judged(s, outcome[0])
                if end is not None:
                    more["outcome_equal"] = outcome == replay_battles.outcome_of_proto(end.output)
            yield {**row, "result": outcome[0], "damage": outcome[1], "seconds": outcome[2], **more}


def _play(ap, args):
    """The command `play`."""
    from tools.capture_coverage import main_work
    from tools.check_stage import _switch_to_hotupdate
    from tools.replay_all import scrub
    main_dir = args.main if args.main is not None else main_work()
    if args.pack not in packs.names(main_dir):
        ap.error(f"unknown pack; known: {', '.join(packs.names(main_dir))}")
    _switch_to_hotupdate()
    folder = packs.folder(args.pack, main_dir)
    if not (folder.is_dir() and work_dir().is_dir() and os.path.samefile(folder, work_dir())):
        ap.error(f"GAMELAB_WORK_DIR is not the work folder of pack {args.pack}")
    got = _load(args.root if args.root is not None else main_dir / "captures" / "streams")
    if isinstance(got, str):
        print(got, file=sys.stderr)
        return 1
    try:
        with_file = hotfix.versions(folder)
    except hotfix.HotfixError as e:
        print(scrub(str(e)), file=sys.stderr)
        return 1
    n = 0
    for row in play_rows(got, args.pack, main_dir, with_file.mode, Engines()):
        _say(json.dumps(row))
        n += 1
    print(f"played {n}")
    return 0


def run_child(name, folder, root, work):
    """`play` of one pack: (returncode, stdout, stderr)."""
    p = subprocess.run([sys.executable, "-m", "tools.verdict", "play", "--pack", name, "--main", str(work), "--root", str(root)],
                       cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=dict(os.environ, GAMELAB_WORK_DIR=str(folder)))
    return p.returncode, p.stdout, p.stderr


def _quiet(text, root):
    """The last line of `text` without a path, a capture folder's name or a number: it goes into a run's log."""
    from tools.replay_all import scrub
    line = next((x for x in reversed(text.splitlines()) if x.strip()), "no message")
    line = re.sub(r"[A-Za-z]:\\[^\s'\"]*\\", "", scrub(line))
    for folder in sorted((p.name for p in root.iterdir()), key=len, reverse=True) if root.is_dir() else ():
        line = line.replace(folder, "#")
    return re.sub(r"\d+", "#", line).encode("ascii", "replace").decode()[:200]


def _head(folders):
    """The head line's content for the packs in `folders` ({name: work folder}) on this machine."""
    from tools import history
    code = hashlib.sha256(b"\0".join((REPO_ROOT / f).read_bytes() for f in CODE_FILES)).hexdigest()[:16]
    return {"version": verdict.VERSION, "engine": history.engine_digest(), "code": code,
            "packs": {n: {"hash": hotfix.pack_hash(d), "label": hotfix.versions(d).label} for n, d in folders.items()}}


def _say(line):
    """One line to stdout in one write, so that no other output of the run can break it."""
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _child_rows(name, result, keys, root):
    """Prints the rows of one child and yields their texts. verdict.BadRows says what is wrong with the child."""
    code, out, err = result
    lines, plays = out.splitlines(), set()
    try:
        for text in lines:
            if not text.startswith("{"):
                continue
            row = verdict.parse_row(text)
            if not text.isascii() or row.get("pack") != name or row["key"] not in keys:
                raise verdict.BadRows("a row of a start that is not in the list")
            if (row["key"], row["kind"]) in plays:
                raise verdict.BadRows("two rows of one play")
            plays.add((row["key"], row["kind"]))
            _say(f"{verdict.ROW} {text}")
            yield text
        if not code and (not lines or lines[-1] != f"played {len(plays)}"):
            raise verdict.BadRows("its last line does not say how many rows it printed")
    except verdict.BadRows as e:
        if not code:
            raise
        err = err or str(e)
    if code:
        how = f"was ended by signal {-code}" if code < 0 else f"ended with exit {code}"
        raise verdict.BadRows(f"{how}: {_quiet(err, root)}")


def _check(ap, args):
    """The command `check`."""
    from tools.capture_coverage import main_work
    if sum(x is not None for x in (args.play, args.run, args.rows)) != 1:
        ap.error("check needs exactly one of --play, --run NAME and --rows FILE; the battles are played on the PC: "
                 "scripts/pc.py start NAME --tree TREE --audit -- tools.verdict check --play")
    if args.wrong and args.play:
        ap.error("--wrong goes with --run or --rows")
    if args.run is not None and (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.run) or ".." in args.run):
        ap.error("--run takes the name of a run")

    def fail(text):
        print(f"verdict check: {text}", file=sys.stderr)
        return 1
    if not args.play:
        # the folder of scripts/pc.py, read before _load() may choose the hot-update work folder
        file = args.rows if args.rows is not None else work_dir("pc-runs") / args.run / "log.txt"
        try:
            head, rows = verdict.parse_log(file.read_bytes())
        except OSError:
            return fail("no such file" if args.run is None else f"no log of this run: scripts/pc.py fetch {args.run}")
        except verdict.BadRows as e:
            return fail(f"the rows cannot be read: {e}")
    main_dir = main_work()
    root = main_dir / "captures" / "streams"
    folders = {n: packs.folder(n, main_dir) for n in packs.names(main_dir)}
    folders = {n: d for n, d in folders.items() if packs.available(d)}
    if not folders:
        return fail("no pack is available")
    got = _load(root)
    if isinstance(got, str):
        return fail(got)
    try:
        here = _head(folders)
    except hotfix.HotfixError as e:
        return fail(_quiet(str(e), root))
    if args.play:
        head, texts = here, []
        text = json.dumps(head)
        _say(f"{verdict.HEAD} {text}")
        keys = {verdict.key_of(s.place) for s in got.starts}
        for name, folder in folders.items():
            try:
                texts.extend(_child_rows(name, run_child(name, folder, root, main_dir), keys, root))
            except verdict.BadRows as e:
                return fail(f"pack {name}: {e}")
        _say(verdict.end_line(text, texts))
        rows = [json.loads(t) for t in texts]
    t = verdict.tally(got.starts, rows, head, here, lambda label: packs.pack_of(label, main_dir))
    for line in verdict.tally_lines(t) + (t.wrong if args.wrong else []):
        _say(line)
    if not t.total:
        fail("nothing to count")
    return verdict.tally_code(t)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.verdict", description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = ap.add_subparsers(dest="command", required=True)
    for name, text in (("list", "the captured starts and what followed them"),
                       ("levels", "how many starts carry an influence level, and which")):
        p = sub.add_parser(name, help=text, allow_abbrev=False)
        p.add_argument("--root", type=Path, metavar="DIR",
                       help="the folder of capture folders (default: captures/streams of the main work folder)")
    p = sub.add_parser("play", help="play the starts of one pack in the engine: the child of a check", allow_abbrev=False)
    p.add_argument("--pack", required=True, metavar="NAME", help="the pack of gamelab.packs; GAMELAB_WORK_DIR is its folder")
    p.add_argument("--main", type=Path, metavar="DIR", help="the main work folder (default: beside the checkout)")
    p.add_argument("--root", type=Path, metavar="DIR",
                   help="the folder of capture folders (default: captures/streams of the main work folder)")
    p = sub.add_parser("check", help="the engine's results against what followed the starts", allow_abbrev=False)
    p.add_argument("--play", action="store_true", default=None, help="play them (on the PC) and print the rows")
    p.add_argument("--run", metavar="NAME", help="read the rows from the log of this run, which scripts/pc.py fetch brought")
    p.add_argument("--rows", type=Path, metavar="FILE", help="read the rows from this file")
    p.add_argument("--wrong", action="store_true", help="with --run or --rows: a line for each wrong start")
    args = ap.parse_args(argv)
    if args.command in ("play", "check"):
        return {"play": _play, "check": _check}[args.command](ap, args)
    got = _load(args.root)
    if isinstance(got, str):
        print(got, file=sys.stderr)
        return 1
    lines = (verdict.level_lines(got.starts) if args.command == "levels"
             else verdict.list_lines(got.starts, got.errors, got.again, got.orphans))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
