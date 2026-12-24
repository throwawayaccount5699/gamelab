"""What the history store knows about the teams of the saved tower and stage results (WEB-12): how long their winning battles
took, and which squares, pet and artifact those battles used when the result file did not save a placement.

Why the run, not the floor: the winning battles of one floor in the store come from every search that
ever ran on it, in many arrangements. So only the battles of the run that made the result file are used.

The run: READ IN CODE (tools/history.py schema) `runs` holds `tool`, `finished_at`, `stages` ({group: kind}) and `seed_list`;
a result file is written when its run ends, so the run is the `lineup` run that names the floor's group, has the file's own
`inputs.seed_list`, and finished within `WINDOW` seconds of the file's modification time (a
run with no `finished_at` never counts). Its battles are `sightings` (index on `run_id`) joined to `battles` (primary key):
`result = 1`, the file's account uid and state. Nothing here scans `battles`; the store is opened read only, once per floor, in a
background thread, and the answers are folded into `<work>/web/battle_facts.json`, which the pages read.

Per (account, file, group) the file holds {"n", "avg", "arr", "art"}:
- a file that saved its placement (heroes' squares, pet, artifact): the winning battles of the shown team with exactly those
  squares, pet and artifact (a file that names no artifact: the template's own, the id and level of the run's battles with `artifact_swap` 0, whatever their own flag); `avg` is their mean `battle_secs`; `arr` and `art` are None (nothing is recovered);
- a file without a placement: its winning battles of the team, and only when they all agree on one arrangement and one
  artifact are `arr` (units [[kind, id, square]]) and `art` ([id, level]) given; otherwise there is no entry (no time either).
A floor whose run is not in the store (or whose answer is empty) is asked again after `RETRY` seconds; a floor whose result file is
newer than its answer is asked again at once.

`query(db_path, uid, grp, state, mtime, seeds)` -> rows (team_key, units, artifact_id, artifact_level, battle_secs, seed, artifact_swap) is injectable.
Only the battles with the file's own test seeds count, so the time is that of the battles the page's "won N of N" counts.
"""
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

FILE = "battle_facts.json"
MODES = ("legend-trial", "dura", "union-campaign")
WINDOW = 120   # seconds between a run's end and its result file
RETRY = 600    # seconds before a floor with no answer is asked again


def team_key(heroes):
    return "-".join(str(int(x)) for x in sorted(heroes))


def key(res, group):
    return f"{res.get('account')}|{res.get('file')}|{group}"


def default_query(db_path, uid, grp, state, mtime, seeds):
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    try:
        best = None
        for run_id, fin, stages, sl in db.execute(
                "SELECT run_id, finished_at, stages, seed_list FROM runs WHERE tool='lineup' AND finished_at IS NOT NULL"):
            try:
                if str(grp) not in json.loads(stages) or (seeds and json.loads(sl) != list(seeds)):
                    continue
            except (TypeError, ValueError):
                continue
            gap = abs(fin - mtime)
            if gap <= WINDOW and (best is None or gap < best[0]):
                best = (gap, run_id)
        if best is None:
            return []
        return db.execute(
            "SELECT b.team_key, b.units, b.artifact_id, b.artifact_level, b.battle_secs, b.seed, b.artifact_swap FROM sightings s "
            "JOIN battles b ON b.battle_key = s.battle_key WHERE s.run_id = ? AND s.stage = ? AND b.result = 1 "
            "AND b.uid = ? AND b.account_state = ? GROUP BY b.battle_key",  # a battle is sighted more than once: count it once
            (best[1], str(grp), uid, state)).fetchall()
    finally:
        db.close()


def _hero_squares(units):
    return {u[1]: u[2] for u in units if u[0] == "hero"}


def fold(rows, team, seeds=()):
    """{n, avg, arr, art} for `team` from the run's winning `rows` (team key, units, artifact id and level, seconds, seed), or
    None (see the module docstring). With `seeds` (the file's own test seeds) only the battles of those seeds count: the same
    battles the page's "won N of N test battles" counts."""
    want = team_key(team["heroes"])
    mine = [(json.loads(u), aid, alv, float(secs or 0), swap) for tk, u, aid, alv, secs, seed, swap in rows
            if tk == want and (not seeds or seed in seeds)]
    if not mine:
        return None
    template = {(r[2], r[3]) for r in rows if r[6] == 0}  # the template's own artifact: what the battles with no swap used
    template = next(iter(template)) if len(template) == 1 else None
    if team.get("slots") is not None:  # a saved placement: only the wins played exactly like that
        n = len(team["heroes"])
        sq = dict(zip(team["heroes"], team["slots"][:n]))
        pets = sorted(tuple(p) for p in team.get("pets") or [])
        use = [m for m in mine if _hero_squares(m[0]) == sq and sorted((u[1], u[2]) for u in m[0] if u[0] == "pet") == pets
               and (((m[1], m[2]) == template if template else m[4] == 0) if team.get("artifact") is None
                    else m[1] == team["artifact"])]  # no artifact named: the template's id and level, not the swap flag
        # (a swap to the template's own artifact is flagged 1 and is the same battle: MEASURED)
        arr = art = None
    else:
        arrs = {json.dumps(m[0]) for m in mine}
        arts = {(m[1], m[2]) for m in mine}
        if len(arrs) != 1 or len(arts) != 1:
            return None
        use = mine
        arr, art = mine[0][0], list(mine[0][1:3])
    if not use:
        return None
    return {"n": len(use), "avg": round(sum(m[3] for m in use) / len(use), 2), "arr": arr, "art": art}


class Facts:
    def __init__(self, path, history_db, query=default_query, clock=time.time):
        self.path, self.history_db, self.query, self.clock = Path(path), Path(history_db), query, clock
        self._lock = threading.Lock()
        self._thread = None
        self._cache = (None, {})  # (mtime, doc)

    def doc(self):
        try:
            m = self.path.stat().st_mtime
        except OSError:
            return {}
        if self._cache[0] != m:
            try:
                got = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
            self._cache = (m, got if isinstance(got, dict) else {})
        return self._cache[1]

    def get(self, res, team):
        """The facts of one saved team of a lineup result `res`, or None."""
        if res.get("mode") not in MODES or not team.get("group"):
            return None
        return (self.doc().get("teams") or {}).get(key(res, team["group"]))

    def wanted(self, results):
        """[(res, team)] whose floor has not been asked about, whose result file is newer than its answer, or whose answer was
        empty and is older than RETRY seconds."""
        asked, empty = self.doc().get("asked") or {}, self.doc().get("empty") or {}
        now, out = self.clock(), []
        for r in results:
            if r.get("mode") not in MODES or r.get("error") or not (r.get("uid") and r.get("state")):
                continue
            for t in r["teams"]:
                if not t.get("group") or not t.get("heroes"):
                    continue
                k = key(r, t["group"])
                at = asked.get(k)
                if at is None or (r.get("mtime") or 0) > at or (k in empty and now - at > RETRY):
                    out.append((r, t))
        return out

    def ensure(self, results):
        """Start the background fill when `results` hold a floor to ask about; at most one at a time. True when running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            want = self.wanted(results)
            if not want or not self.history_db.is_file():
                return False
            self._thread = threading.Thread(target=self._fill, args=(want,), daemon=True)
            self._thread.start()
            return True

    def join(self, timeout=10):
        t = self._thread
        if t is not None:
            t.join(timeout)

    def _fill(self, want):
        from gamelab.paths import ensure_outside_repo
        old = self.doc()
        doc = {"teams": dict(old.get("teams") or {}), "asked": dict(old.get("asked") or {}), "empty": dict(old.get("empty") or {})}
        for res, team in want:
            k = key(res, team["group"])
            try:
                rows = self.query(self.history_db, res["uid"], team["group"], res["state"], res.get("mtime") or 0,
                                  res.get("seed_list") or [])
            except Exception:  # noqa: BLE001 - a store that cannot be read now: asked again at the next page load
                continue
            got = fold(rows, team, res.get("seed_list") or [])
            doc["teams"].pop(k, None)
            doc["empty"].pop(k, None)
            if got:
                doc["teams"][k] = got
            else:
                doc["empty"][k] = True
            doc["asked"][k] = self.clock()
            self._write(doc, ensure_outside_repo)  # after each floor, so a page sees the floors done so far

    def _write(self, doc, ensure):
        path = ensure(self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, sort_keys=True)
        os.replace(tmp, path)
