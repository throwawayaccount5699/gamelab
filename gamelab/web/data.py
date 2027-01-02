"""The read model of the stage browser: saved results, best winner, match to stored battles (WEB-1 step 6).

Why: a page needs, for one stage, what was searched (`<work>/lineup/*.json`), which team is best, whether that team can
be replayed from the battle history store, and what it wins on the current engine. Nothing here plays a battle or
writes: the history store is opened `mode=ro`, the result files and recheck reports are only read.

Sources, all READ IN CODE: `tools.recheck.saved_entries` (one entry per stage of each file), `tools.stage_pngs.winners`
(the stage document's winning teams), `tools.recheck.runs_by_file`, `template_artifact` and `team_rows` (the match of a
saved team to its stored battles, OPT-41), the recheck reports `tools.recheck --json` writes (`engine_digest`,
`pack_hash`, per team `verdict` and `new_wins`) and the `replays` table of `site.db` (gamelab/web/store.py).

Rules (ours):
- Candidates of a stage: every (entry, winner) of `winners(doc, 1)` over every file that holds the stage.
- The other search shown under the best (`other_search`, WEB-13): another file's first team, when it is a different
  team (order, slots, artifact, level; `_same_search`) and its file is dated before or after the best one's. A file's date is
  `runs.started_at` of its run (`Site.searched_at`); wins and damage play no part.
- "Now" wins: from the newest recheck report whose engine and pack are the current ones, for the same file, stage, order,
  slots, artifact and level with a verdict kept, fewer, lost or more; else from `replays` when every battle key of the
  matched team has a row on the current engine and pack; else None. Saved wins are never shown as "now".
- Best: highest rate (now wins when known, else saved wins, over the team's seeds), then one that held on fresh seeds
  (`confirm`, `search_key.held`, OPT-82), then a candidate saved with its
  battle time (`ms`, OPT-65) before one saved without, then the lower time of a won battle (`search_key.secs`: `ms` over the saved wins it was summed over, never the "now" wins), then more
  saved damage, then the file name. A check confirms a rate; that a team has one lifts it over no other. Within one file the order is `search_key.row_key`'s (`winners`).
- Match verdicts other than `matched` (and a file with no finished run, and a missing store) give a reason text and no
  replay.
The server process must not load lupa or the host (WEB-1 design), and `tools.recheck`, `tools.stage_pngs` and
`tools.lineup` import them. So the pure parts this module needs are copies, each marked with its original, and
tests/test_web_data.py compares every copy with its original (`saved_entries`, `winners`, `_take`, `runs_by_file`,
`template_artifact`, `team_rows`, `pack_hash`). If an original changes, that test fails: change the copy too.
Thread use: every public method takes one lock; open `db` with `check_same_thread=False` when serving threads.
"""
import contextlib
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

from gamelab import accounts as accounts_registry
from gamelab.accounts import result_is_of
from gamelab.sim import search_key
from gamelab.web import levels

_COLS = "battle_key, input_hash, pack_hash, result, damage, battle_secs, error, data_blob, team_blob, ults"
_SELECT = f"SELECT {_COLS}, seed, units, artifact_id, artifact_level FROM battles"

NOW_VERDICTS = ("kept", "fewer", "lost", "more")
REASONS = {
    "no run": "saved before the history store: no stored battles to replay",
    "missing": "a seed of this team has no battle in the history store",
    "ambiguous": "a seed of this team matches several stored battles",
    "stored outcome differs": "the stored battles' wins or damage differ from the saved ones",
    "no store": "no history store: replay is off",
}


# ---- pure copies (no lupa, no host); each equals the original named, checked by tests/test_web_data.py
def _same_team(a, b):  # tools/stage_pngs.py
    return sorted(a) == sorted(b)


def _take(w, row, **more):
    """Copy of tools.stage_pngs._take: `w` gets the score of a saved row, with `ms` only when the row has it."""
    w.pop("ms", None)
    w.pop("confirm", None)
    w.update(more, wins=row["wins"], damage=row["damage"], **{k: row[k] for k in ("ms", "confirm") if k in row})


def _pets(row):
    """{"pets": [{tid, slot, row}]} of a saved row that has them (WEB-14), else {}."""
    return {"pets": row["pets"]} if "pets" in row else {}


def winners(stage_doc, min_wins=1):
    """Copy of tools.stage_pngs.winners: the stage document's winning teams, best first."""
    out = []
    for r in stage_doc["ranking"]:
        w = {"team": r["team"], "order": r["team"], "slots": r.get("slots"), "artifact": None, "level": None,
             "wins": r["wins"], "seeds": r["seeds"], "damage": r["damage"], **_pets(r)}
        _take(w, r)
        p = next((p for p in stage_doc.get("placed", []) if _same_team(p["team"], r["team"])), None)
        if p:
            w.pop("pets", None)
            _take(w, p, order=p["order"], slots=p.get("slots"), **_pets(p))
            a = next((a for a in stage_doc.get("artifacts", []) if a["order"] == p["order"]), None)
            for c in (a["ranking"] if a else []):
                if search_key.row_key(c) > search_key.row_key(w):
                    _take(w, c, artifact=c["artifact"], level=c["level"])
        if w["wins"] >= min_wins:
            out.append(w)
    out.sort(key=search_key.row_key, reverse=True)
    for i, w in enumerate(out, 1):
        w["rank"] = i
    return out


def saved_entries(folder):
    """Copy of tools.recheck.saved_entries: (entries, files, unreadable)."""
    entries, files, unreadable = [], 0, 0
    for path in sorted(Path(folder).glob("*.json"), key=lambda p: p.name):
        files += 1
        try:
            with open(path, encoding="utf-8") as f:
                top = json.load(f)
            stages = top["stages"]
            if not isinstance(stages, dict):
                raise TypeError("stages")
        except (OSError, ValueError, KeyError, TypeError):
            unreadable += 1
            continue
        inputs = top.get("inputs") if isinstance(top.get("inputs"), dict) else {}
        for k in sorted(stages, key=lambda s: (0, int(s)) if str(s).isdigit() else (1, str(s))):
            entries.append({"file": path.name, "stage": int(k) if str(k).isdigit() else k, "inputs": inputs,
                            "doc": stages[k]})
    return entries, files, unreadable


def partial_entries(folder):
    """[{stage, inputs, searched}] of the stages the files hold under `partial`: played in part, and no team wins every seed
    (`tools.lineup`). For the stage page alone: such a stage is no result, so `saved_entries` leaves it out."""
    out = []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            top = json.loads(path.read_bytes())
            out += [{"stage": int(k), "inputs": top.get("inputs"), "searched": {n: int(doc["searched"][n]) for n in ("played", "of")}}
                    for k, doc in top.get("partial", {}).items()]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            continue
    return out


def runs_by_file(db):
    """Copy of tools.recheck.runs_by_file: file name -> (run_id, engine_digest) of the newest finished lineup run."""
    out = {}
    cur = db.execute("SELECT run_id, engine_digest, argv FROM runs WHERE tool = 'lineup' AND finished_at IS NOT NULL "
                     "ORDER BY started_at, run_id")
    for run_id, digest, argv in cur:
        try:
            argv = json.loads(argv)
        except (TypeError, ValueError):
            continue
        if not isinstance(argv, list) or "--json" not in argv:
            continue
        i = len(argv) - 1 - argv[::-1].index("--json")
        if i + 1 < len(argv) and isinstance(argv[i + 1], str):
            out[re.split(r"[\\/]", argv[i + 1])[-1]] = (run_id, digest)
    return out


def _run_battles(db, run_id, where="", params=(), stage=None):
    sub, sp = "SELECT battle_key FROM sightings WHERE run_id = ?", (run_id,)
    if stage is not None:
        sub, sp = sub + " AND stage = ?", (run_id, str(stage))
    return db.execute(f"{_SELECT} WHERE battle_key IN ({sub}) {where}", (*sp, *params))


def template_artifact(db, run_id):
    """Copy of tools.recheck.template_artifact."""
    pairs = db.execute("SELECT DISTINCT artifact_id, artifact_level FROM battles WHERE artifact_swap IS NOT 1 "
                       "AND battle_key IN (SELECT battle_key FROM sightings WHERE run_id = ?)", (run_id,)).fetchall()
    return tuple(pairs[0]) if len(pairs) == 1 else None


def team_rows(db, run_id, winner, seed_list, template, stage=None):
    """Copy of tools.recheck.team_rows: (verdict, rows)."""
    order = list(winner["order"])
    key = "-".join(str(t) for t in sorted(order))
    if winner["artifact"] is None:
        pair = template
    else:
        pair = (winner["artifact"], winner["level"])
    cur = _run_battles(db, run_id, "AND team_key = ?", (key,), stage)
    names = [c[0] for c in cur.description]
    cands = [dict(zip(names, r)) for r in cur]
    chosen, missing, ambiguous = [], False, False
    for seed in seed_list:
        hashes = {}
        for c in sorted(cands, key=lambda c: c["battle_key"]):
            units = json.loads(c["units"])
            hs = [u[2] for u in units if u[0] in ("hero", "sub")]
            if (c["seed"] != seed or [u[1] for u in units if u[0] == "hero"] != order
                    or pair is None or (c["artifact_id"], c["artifact_level"]) != tuple(pair)
                    or (winner["slots"] is not None and list(winner["slots"]) not in (hs, [u[2] for u in units]))):
                continue
            hashes.setdefault(c["input_hash"], c)
        if not hashes:
            missing = True
        elif len(hashes) > 1:
            ambiguous = True
        else:
            chosen.append(next(iter(hashes.values())))
    if pair is None:
        return "ambiguous", []
    if missing:
        return "missing", []
    if ambiguous:
        return "ambiguous", []
    wins = sum(c["result"] == 1 for c in chosen)
    damage = sum(c["damage"] or 0 for c in chosen)
    if (wins, damage) != (winner["wins"], winner["damage"]):
        return "stored outcome differs", []
    return "matched", [{k: c[k] for k in (*_COLS.replace(" ", "").split(","), "seed")} for c in chosen]


def pack_hash():
    """Copy of tools.lineup.pack_hash: short hash of the decoded pack's manifest, or ''."""
    import hashlib
    from gamelab.paths import work_dir
    m = work_dir("igame") / "manifest.json"
    return hashlib.sha256(m.read_bytes()).hexdigest()[:16] if m.is_file() else ""


def _sig(folder, pattern):
    files = list(Path(folder).glob(pattern)) if Path(folder).is_dir() else []
    return len(files), max((p.stat().st_mtime_ns for p in files), default=0)


def _key(w):
    return (tuple(w["order"]), None if w["slots"] is None else tuple(w["slots"]), w["artifact"], w["level"])


def _default_squares(c):
    """Whether a candidate stands on its template's squares: a team that was not placed, or in a file saved before WEB-14
    (no `start`) one without squares. A later file's row without squares was played on a record's own (`tools.lineup`)."""
    doc, w = c["entry"]["doc"], c["winner"]
    if w["slots"] is None:
        return "start" not in doc
    return not any(_same_team(p["team"], w["team"]) for p in doc.get("placed", []))


def _same_search(a, b):
    """Whether two candidates are the same team for `other_search`: the same `_key`, or the same but for the squares, which
    one of them does not name, both on their template's (WEB-14: a file saved before it names none)."""
    (*one, art, lvl), (*two, art2, lvl2) = _key(a["winner"]), _key(b["winner"])
    if (one[0], art, lvl) != (two[0], art2, lvl2):
        return False
    return one[1] == two[1] or (None in (one[1], two[1]) and _default_squares(a) and _default_squares(b))


def other_search(cands, top, searched):
    """The other search's team to show under `top`: {"cand", "relation": `earlier` or `later`, "at"} or None. `cands` are a
    stage's candidates in the read model's order, `searched` {file: seconds or None}. Each other file is represented by its
    first candidate, unless that is the same team as `top`'s. A dated file is later than an undated one; two undated or two
    equal times give neither. The newest earlier one (a dated one first), else the oldest later one; ties: the better-ranked."""
    mine = searched.get(top["file"])
    seen, earlier, later = {top["file"]}, [], []
    for c in cands:
        if c["file"] in seen:
            continue
        seen.add(c["file"])
        at = searched.get(c["file"])
        if at == mine or _same_search(c, top):
            continue
        older = at is None or (mine is not None and at < mine)
        (earlier if older else later).append({"cand": c, "relation": "earlier" if older else "later", "at": at})
    if earlier:  # max and min keep the first of equals: the better-ranked
        return max(earlier, key=lambda o: o["at"] or 0)
    # no earlier one: a later one is always dated (an undated file is never later)
    return min(later, key=lambda o: o["at"]) if later else None


def resolve_account(meta):
    """(name, uid, unlabelled uid) of the account a cache holds, from its `account_name` meta and the registry, at run
    time (the cache keeps the name, never a uid). A cache with no `account_name` belongs to the `unlabelled` account.
    No registry, or a name it does not hold: (None, None, None), no filter and the flat share folder."""
    from gamelab import accounts
    try:
        table, conf = accounts.load(), accounts.settings()
    except accounts.AccountError:
        return None, None, None
    if not table:
        return None, None, None
    unl = next((n for n, e in sorted(conf.items()) if e.get("unlabelled")), None)
    name = meta.get("account_name") or unl
    if name not in table:
        return None, None, table.get(unl)
    return name, table[name], table.get(unl)


class Site:
    """`recheck_dir` is one folder or a list of them (the pack's and the main work folder's `recheck/`). `ttl` is how
    many seconds the folder signatures of the saved results and the reports are trusted between checks (0: every call)."""

    def __init__(self, db, lineup_dir, history_dir, recheck_dir, share_dir, engine=None, pack=None, ttl=0,
                 name=None, uid=None, unlabelled=None):
        """`uid` (with `unlabelled`) keeps only the saved results of that account (`result_is_of`); None keeps all."""
        self.db, self.lineup_dir, self.history_dir = db, Path(lineup_dir), Path(history_dir)
        self.name, self.uid, self.unlabelled = name, uid, unlabelled
        dirs = recheck_dir if isinstance(recheck_dir, (list, tuple)) else [recheck_dir]
        self.recheck_dirs = [Path(d) for d in dirs]
        self.recheck_dir = self.recheck_dirs[0]
        self.share_dir = Path(share_dir)
        self._engine, self._pack, self.ttl = engine, pack, ttl
        self._lock = threading.RLock()
        self._build_lock = threading.Lock()  # one status build at a time; `_lock` is only taken in short pieces
        self._gen = 0
        self._saved_sig = self._saved = None
        self._checked = {}
        self._store = self._store_sig = None
        self._runs = {}
        self._templates = {}
        self._matches = {}
        self._base_cache = {}
        self._cands = {}
        self._statuses = None
        self._replay_map = None
        self._report_sig = self._report = None

    @classmethod
    def from_work(cls, db=None, **kw):
        """The site over the work folder in use (`GAMELAB_WORK_DIR`) and the history folder `tools.history` finds. The
        recheck reports are read from the pack's work folder and from the main work folder (OPT-41 writes there)."""
        from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
        from gamelab.web import store
        from tools import accounts, history
        meta = store.get_meta(db) if db is not None else {}
        name, uid, unlabelled = resolve_account(meta)
        accounts_registry.require_adopted(work_dir())  # AccountError: the one-account layout is not moved yet
        kw.setdefault("name", name)
        kw.setdefault("uid", uid)
        kw.setdefault("unlabelled", unlabelled)
        dirs = [work_dir("recheck")]
        main = main_checkout().parent / WORK_DIR_NAME / "recheck"
        if main.resolve() != dirs[0].resolve():
            dirs.append(main)
        kw.setdefault("ttl", 2.0)
        return cls(db, work_dir("lineup"), history.history_dir(cli=True), dirs, accounts.area(name, "share"), **kw)

    # ---- current engine and pack
    @property
    def engine(self):
        if self._engine is None:
            from tools import history
            self._engine = history.engine_digest()
        return self._engine

    @property
    def pack(self):
        if self._pack is None:
            self._pack = pack_hash()
        return self._pack

    # ---- saved index (cached; checked again after `ttl` seconds)
    def _due(self, what):
        now = time.monotonic()
        if self.ttl and what in self._checked and now - self._checked[what] < self.ttl:
            return False
        self._checked[what] = now
        return True

    def _index(self):
        if self._saved is None or self._due("saved"):
            sig = _sig(self.lineup_dir, "*.json")
            if self._saved is None or sig != self._saved_sig:
                entries, files, unreadable = saved_entries(self.lineup_dir) if self.lineup_dir.is_dir() else ([], 0, 0)
                parts = partial_entries(self.lineup_dir)
                if self.uid is not None:  # the saved results of the account the cache holds (ENV-2)
                    entries, parts = ([e for e in es if result_is_of(
                        (e["inputs"] if isinstance(e["inputs"], dict) else {}).get("account"), self.uid, self.unlabelled)] for es in (entries, parts))
                by, partial = {}, {}
                for e in sorted(parts, key=lambda e: e["searched"]["played"]):  # of several the one that played the most teams
                    partial[e["stage"]] = e["searched"]
                for e in entries:
                    by.setdefault(e["stage"], []).append(e)
                self._saved = {"by_stage": by, "partial": partial, "files": files, "unreadable": unreadable}
                self._saved_sig = sig
                self._reset_layers(True)
        return self._saved

    @contextlib.contextmanager
    def held(self):
        """Inside the block the saved results and the recheck reports stay as listed at its start: one fresh listing at
        entry, none inside. A file saved meanwhile is seen after the block, by the rule of the old `ttl`.
        Not for nested or overlapping use: an inner hold lists again, and two that overlap can leave the listing frozen."""
        with self._lock:
            old = self.ttl
        try:
            with self._lock:
                self.ttl = 0
                self._index()
                self._merged_reports()
                self._checked["saved"] = self._checked["reports"] = time.monotonic()  # a first listing sets no time
                self.ttl = float("inf")
            yield self
        finally:
            with self._lock:
                self.ttl = old

    def saved(self, stages):
        """The saved entries (`saved_entries`) of these stages of the account."""
        with self._lock:
            by = self._index()["by_stage"]
            return [x for s in stages for x in by.get(s, ())]

    def _reset_layers(self, saved):
        """Drop what is computed from the saved files (`saved`) and from the reports and replays."""
        self._gen += 1
        self._cands.clear()
        self._replay_map = None
        if saved:
            self._base_cache.clear()
            self._matches.clear()
            self._statuses = None

    def stages_saved(self):
        """Sorted stage keys that have a saved entry."""
        with self._lock:
            return sorted(self._index()["by_stage"], key=lambda s: (isinstance(s, str), str(s) if isinstance(s, str) else s))

    # ---- history store
    def _open_store(self):
        """(db or None, reason or None). Re-opened when the file changes; `mode=ro`."""
        path = self.history_dir / "battles.db"
        if not path.is_file():
            return None, REASONS["no store"] + f" ({path} is missing)"
        sig = path.stat().st_mtime_ns
        if self._store is None or sig != self._store_sig:
            if self._store is not None:
                self._store.close()
            self._store = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, check_same_thread=False)
            self._store_sig = sig
            self._runs, self._templates = {}, {}
            self._matches.clear()
            self._cands.clear()
        return self._store, None

    def invalidate(self):
        """Forget the "now" layer (the cached candidates and the replay rows) after new rows reached `replays`. The saved
        files are re-read on their own when their folder changes, not here: a replay does not change them."""
        with self._lock:
            self._reset_layers(False)

    def now_report(self):
        """The merged recheck reports of the current engine and pack as {(file, stage, team key): team}, or None."""
        with self._lock:
            return self._merged_reports()

    def replay_off(self):
        """The reason replay is off, or None."""
        with self._lock:
            return self._open_store()[1]

    def close(self):
        with self._lock:
            if self._store is not None:
                self._store.close()
                self._store = None

    # ---- recheck reports
    def _merged_reports(self):
        """Every report of the current engine and pack, oldest first, so that per (file, stage, team) the newest report
        that covers the team wins (a report that covers other stages only hides nothing). A team counts as covered
        when its verdict is kept, fewer, lost or more with a new win count. None when no report gives a team."""
        if self._report_sig is not None and not self._due("reports"):
            return self._report
        sig = tuple(_sig(d, "*.json") for d in self.recheck_dirs)
        if sig != self._report_sig:
            files = sorted(((p.stat().st_mtime_ns, str(p)) for d in self.recheck_dirs if d.is_dir() for p in d.glob("*.json")))
            merged = {}
            for _, name in files:
                try:
                    doc = json.loads(Path(name).read_text(encoding="utf-8"))
                    if doc["engine_digest"] != self.engine or doc["pack_hash"] != self.pack:
                        continue
                    for r in doc["results"]:
                        for t in r["teams"]:
                            if t.get("verdict") in NOW_VERDICTS and t.get("new_wins") is not None:
                                merged[(r["file"], r["stage"], _key(t))] = t
                except (OSError, ValueError, KeyError, TypeError):
                    continue
            self._report_sig, self._report = sig, merged or None
            self._reset_layers(False)
        return self._report

    # ---- match
    def match(self, entry, w):
        """{verdict, reason, rows, units, run_id, replay}: the saved team's match to stored battles, cached per
        (file, stage). `replay` is True only for `matched`. `units`: [[kind, tid, square]] from the first matched
        battle, else from the order and slots (square None when the template's)."""
        with self._lock:
            self._index()
            ck = (entry["file"], entry["stage"], _key(w))
            if ck not in self._matches:
                self._matches[ck] = self._match(entry, w)
            return self._matches[ck]

    def _match(self, entry, w):
        out = {"verdict": None, "reason": None, "rows": [], "units": None, "run_id": None, "run_engine": None,
               "replay": False, "template": None, "hero_blobs": None}
        out["units"] = [["hero", t, None if w["slots"] is None else w["slots"][i]] for i, t in enumerate(w["order"])]
        db, why = self._open_store()
        if db is None:
            out.update(verdict="no store", reason=why)
            return out
        if "file_runs" not in self._runs:
            self._runs["file_runs"] = runs_by_file(db)
        run = self._runs["file_runs"].get(entry["file"])
        if run is None:
            out.update(verdict="no run", reason=REASONS["no run"])
            return out
        run_id = run[0]
        out["run_engine"] = run[1]
        if run_id not in self._templates:
            self._templates[run_id] = template_artifact(db, run_id)
        verdict, rows = team_rows(db, run_id, w, entry["inputs"].get("seed_list") or [],
                                          self._templates[run_id], entry["stage"])
        out["template"] = self._templates[run_id]  # the run's artifact pair (id, level) or None
        out.update(verdict=verdict, rows=rows, run_id=run_id, replay=verdict == "matched",
                   reason=None if verdict == "matched" else REASONS[verdict])
        if rows:
            u = db.execute("SELECT units FROM battles WHERE battle_key=?", (rows[0]["battle_key"],)).fetchone()
            if u:
                out["units"] = json.loads(u[0])
            out["hero_blobs"] = levels.stored_blobs(db, rows[0]["battle_key"])  # the hero records the engine played (WEB-10)
        return out

    def searched_at(self, file):
        """When the search that wrote `file` started, in seconds since 1970 UTC: `runs.started_at` of the run `runs_by_file`
        names for it. None without a history store or such a run, or when the value is not a positive integer."""
        with self._lock:
            db, _ = self._open_store()
            if db is None:
                return None
            if "file_runs" not in self._runs:
                self._runs["file_runs"] = runs_by_file(db)
            if "started" not in self._runs:
                self._runs["started"] = dict(db.execute("SELECT run_id, started_at FROM runs"))
            run = self._runs["file_runs"].get(file)
            at = self._runs["started"].get(run[0]) if run else None
            return at if type(at) is int and at > 0 else None

    # ---- now wins
    def _replays(self):
        """{battle_key: result} of the `replays` rows of the current engine and pack, one query for every candidate;
        the newest row of a key wins."""
        if self._replay_map is None:
            self._replay_map = {} if self.db is None else dict(self.db.execute(
                "SELECT battle_key, result FROM replays WHERE engine_digest=? AND pack_hash=? ORDER BY at",
                (self.engine, self.pack)))
        return self._replay_map

    def _now(self, entry, w):
        report = self._merged_reports()
        if report is not None:
            t = report.get((entry["file"], entry["stage"], _key(w)))
            if t is not None:
                return {"wins": t["new_wins"], "source": "recheck"}
        got = self._replays()
        if got:
            keys = [r["battle_key"] for r in self.match(entry, w)["rows"]]
            if keys and all(k in got for k in keys):
                return {"wins": sum(got[k] == 1 for k in keys), "source": "replays"}
        return None

    # ---- candidates and best
    def _base(self, stage):
        """(entries, candidates) of a stage from the saved files only, without "now" figures."""
        self._index()
        if stage not in self._base_cache:
            entries, cands = [], []
            for e in self._saved["by_stage"].get(stage, []):
                n = len(e["inputs"].get("seed_list") or [])
                info = {"file": e["file"], "seeds": n,
                        "phase1": e["doc"].get("phase1") if isinstance(e["doc"], dict) else None,
                        "bad_doc": False, "winners": 0}
                try:
                    wins = winners(e["doc"], 1)
                except (KeyError, TypeError, AttributeError):
                    info["bad_doc"] = True
                    wins = []
                info["winners"] = len(wins)
                entries.append(info)
                for w in wins:
                    cands.append({"file": e["file"], "entry": e, "winner": w, "saved_wins": w["wins"],
                                  "seeds": w["seeds"], "damage": w["damage"], "ms": w.get("ms")})
            self._base_cache[stage] = (entries, cands)
        return self._base_cache[stage]

    def _candidates(self, stage):
        self._index()
        self._merged_reports()  # drops the cached candidates when the reports change
        if stage not in self._cands:
            entries, base = self._base(stage)
            cands = [dict(c, now=self._now(c["entry"], c["winner"])) for c in base]
            for c in cands:
                c["rate"] = (c["now"]["wins"] if c["now"] else c["saved_wins"]) / (c["seeds"] or 1)
            cands.sort(key=lambda c: (-c["rate"], not search_key.held(c["winner"]), c["ms"] is None,
                                      search_key.secs(c["winner"]) or 0, -c["damage"], c["file"]))
            self._cands[stage] = (entries, cands)
        return self._cands[stage]

    def stage(self, stage):
        """Page data of one stage: {stage, status, entries, partial, candidates, best, searched, other, replay_off}. status: `none` (no saved
        file), `no winner`, `some seeds` (best saved wins below its seeds) or `every seed`. `entries` lists each file
        with its seed count, `phase1` ({battles, wins, host_errors}), whether its document was unusable and its winner
        count. `best` carries `match` (see `match`) and `card_order`. `searched` is {file: `searched_at`} for the files
        of `entries`; `other` is `other_search` against the best, None without one. `partial` is
        the {played, of} of a search in part without a winner (`partial_entries`), None when there is none or any of `entries` counts."""
        with self._lock:
            entries, cands = self._candidates(stage)
            out = {"stage": stage, "entries": entries, "candidates": cands, "best": None,
                   "partial": None if entries else self._saved["partial"].get(stage),
                   "replay_off": self._open_store()[1], "other": None,
                   "searched": {x["file"]: self.searched_at(x["file"]) for x in entries}}
            out["status"] = self._status(entries, cands)
            if cands:
                best = dict(cands[0])
                best["match"] = self.match(best["entry"], best["winner"])
                best["card_order"] = list(best["winner"]["order"])
                out["best"] = best
                out["other"] = other_search(cands, best, out["searched"])
            return out

    @staticmethod
    def _status(entries, cands):
        if not entries:
            return "none"
        if not cands:
            return "no winner"
        top = max(cands, key=lambda c: c["saved_wins"] / (c["seeds"] or 1))
        return "every seed" if top["saved_wins"] >= top["seeds"] else "some seeds"

    def statuses(self):
        """{stage: status} of every saved stage, from the saved files only (no store, no reports), computed once and
        cached. The lock is taken stage by stage, so a stage page or a job poll never waits for the whole build."""
        with self._build_lock:
            while True:
                with self._lock:
                    self._index()
                    if self._statuses is not None:
                        return self._statuses
                    gen, stages = self._gen, self.stages_saved()
                out = {}
                for s in stages:
                    with self._lock:
                        if gen != self._gen:
                            break
                        out[s] = self._status(*self._base(s))
                else:
                    with self._lock:
                        if gen == self._gen:
                            self._statuses = out
                            return out

    def card(self, stage, winner):
        """The share PNG of `share_dir/<stage>/` named for this winner, or None. tools/stage_pngs.py writes
        `<rank>-<wins>of<seeds>-<order>.png` (READ IN CODE, `png_name`), so the whole name must match: the hero order alone
        also fits another file's team of the same heroes."""
        name = f"{winner['rank']}-{winner['wins']}of{winner['seeds']}-{'-'.join(str(t) for t in winner['order'])}.png"
        path = self.share_dir / str(stage) / name
        return path if path.is_file() else None

    def summary(self):
        """Counts of the check lines: files, unreadable, stages, with_winner, every_seed, replayable, with_now."""
        with self._lock:
            idx = self._index()
            stages = self.stages_saved()
            with_winner = every = replayable = with_now = 0
            for s in stages:
                d = self.stage(s)
                if d["best"] is not None:
                    with_winner += 1
                    every += d["status"] == "every seed"
                    replayable += d["best"]["match"]["replay"]
                    with_now += d["best"]["now"] is not None
            return {"files": idx["files"], "unreadable": idx["unreadable"], "stages": len(stages),
                    "with_winner": with_winner, "every_seed": every, "replayable": replayable, "with_now": with_now,
                    "replay_off": self.replay_off()}

    def summary_lines(self):
        s = self.summary()
        return [f"saved results: {s['files']} files, {s['stages']} stages; a winner for {s['with_winner']} stages; "
                f"every seed for {s['every_seed']}",
                f"replayable best winners: {s['replayable']} of {s['with_winner']}"]
