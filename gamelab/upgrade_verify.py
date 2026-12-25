"""OPT-69: checks a written upgrade plan (`plan.json` of `tools.upgrades`) against the raw table rows and the login.

Why: the plan says "this buy takes nothing from a chain you may still want". A check that called the planner's own code
would repeat its mistakes, so nothing of the planner is imported here: `verify` reads the file, adds the rows up itself
and has its own loop for the shortfalls and its own search for the number of safe runs.

What it takes from the file on trust:
- where each chain ends (`rounds[].caps`), and that a level's gate is open. The command finds both again with the levers
  (`tools.upgrades.recheck_gates`);
- which targets own teams field, the decided order and its reason, and which stages and floors are won. Nothing checks them
  again;
- what is only said: the pick and "any" of the safe runs, the trade sentence with its income row, the held list, what is
  not offered, what the artifact steps close off, and the levers of a value round.
Not on trust: a `valued` flag needs a confirmed row of `valued.json`, and an undecided family needs its count of safe runs.

A target is text ("pet:2", "artifact:7"), an asset too ("1:ID", "1001:ID"), as in the file.
"""


def _assets(flat):
    out = {}
    v = [int(x) for x in flat or ()]
    for i in range(0, len(v), 3):
        key = f"{v[i]}:{v[i + 1]}"
        out[key] = out.get(key, 0) + v[i + 2]
    return out


def _raw(tables, target, level):
    kind, i = target.split(":")
    return _assets((tables.pet_costs if kind == "pet" else tables.artifact_costs)[int(i)][level])


def _advance_levels(tables, target):
    kind, i = target.split(":")
    if kind == "pet":
        return {level for level, skill in tables.pet_skills[int(i)].items() if skill}
    return set(tables.artifacts[int(i)][2])


def _add(balance, assets, sign=1):
    for k, a in assets.items():
        balance[k] = balance.get(k, 0) + sign * a


class _Replay:
    def __init__(self, doc, tables, levels, balance):
        self.doc, self.tables, self.levels, self.balance = doc, tables, dict(levels), dict(balance)
        self.caps = {}

    def fielded(self, kind):
        return [t for t in self.doc["fielded"].get(kind, ()) if t in self.levels]

    def below(self, targets):
        return [t for t in targets if self.levels[t] < self.caps[t]]

    def rivals(self):
        """The targets whose whole chain must stay as payable as it is."""
        out = []
        for kind in ("pet", "artifact"):
            lead = self.below(t for t in self.doc["order"].get(kind, ()) if t in self.levels)
            everyone = [t for t in sorted(self.levels) if t.startswith(kind + ":")]
            out += lead[:1] or self.below(self.fielded(kind)) or self.below(everyone)
        return out

    def missing(self, target, levels, balance):
        """{asset: what the rest of a target's chain needs beyond the balance}."""
        need = {}
        for level in range(levels[target] + 1, self.caps[target] + 1):
            _add(need, _raw(self.tables, target, level))
        return {k: max(0, a - balance.get(k, 0)) for k, a in need.items()}

    def grown(self, levels, balance):
        """[(contender, asset, shortfall after)] that are larger at `levels` and `balance` than now."""
        out = []
        for c in self.rivals():
            before = self.missing(c, self.levels, self.balance)
            out += [(c, k, a) for k, a in self.missing(c, levels, balance).items() if a > before.get(k, 0)]
        return out

    def most_runs(self, kind):
        """(largest number of whole plain runs that can be bought together and leave no shortfall larger, the runs)."""
        mine = self.below(self.fielded(kind)) or self.below(t for t in sorted(self.levels) if t.startswith(kind + ":"))
        runs = []
        for t in mine:
            stops = _advance_levels(self.tables, t)
            level = self.levels[t]
            while level < self.caps[t] and level + 1 not in stops:
                level += 1
            if level > self.levels[t]:
                runs.append((t, level))
        best = 0
        for mask in range(1, 1 << len(runs)):
            chosen = [r for n, r in enumerate(runs) if mask >> n & 1]
            if len(chosen) <= best:
                continue
            levels, balance = dict(self.levels), dict(self.balance)
            for t, end in chosen:
                for level in range(levels[t] + 1, end + 1):
                    _add(balance, _raw(self.tables, t, level), -1)
                levels[t] = end
            if min(balance.values(), default=0) >= 0 and not self.grown(levels, balance):
                best = len(chosen)
        return best, len(runs)


def _claim(tables, login, step):
    """The pay of a claim by the raw rows; an error text for a row not reached or claimed before."""
    done = 0 if login.pointer is None or tuple(login.pointer) == (1, 0) else login.pointer[0]
    pay = {}
    for r in step["rows"]:
        if r <= done or tables.points[r][0] > login.points:
            return None, f"claims row {r}, which is not open to claim"
        _add(pay, _assets(tables.points[r][1]))
    return pay, None


def _play(tables, step):
    pay = {}
    if step["source"] == "tower":
        for floor in range(step["from"] + 1, step["to"] + 1):
            _add(pay, _assets(tables.floors[step["tower"]][floor][0]))
    else:
        for point, first, _ in tables.points.values():
            if step["from"] < point <= step["to"]:
                _add(pay, _assets(first))
    return pay


def _resonance(tables, step, at, totals, knights):
    """(cost, pay) of raising every knight hero below the level, from the raw cumulative rows."""
    cost, pay = {}, {}
    for n, own in enumerate(knights):
        if own < step["to"]:
            _add(cost, _assets(totals[step["to"]]))
            _add(cost, _assets(totals[own]), -1)
            knights[n] = step["to"]
    for level, flat in tables.resonance.items():
        if at < level <= step["to"]:
            _add(pay, _assets(flat))
    return {k: a for k, a in cost.items() if a}, pay


def verify(doc, tables, login, balance, totals=None, knights=(), pairs=()):
    """{"buys", "ok", "safe", "valued", "fails"} of a plan file. `tables` are the raw rows (`upgrade.Tables`), `login` the
    login (`upgrade.Login`), `balance` {asset: amount} of the login, `totals` {resonance level: cumulative cost row} and
    `knights` the levels of the knight heroes, `pairs` those of `valued.json`. ok: buys that are the next level, cost their raw row and are covered; safe:
    those that enlarge no contender's shortfall; a valued buy may and counts apart."""
    levels = {f"pet:{c}": lv for c, lv in login.pets.items() if c in tables.pet_costs}
    levels.update({f"artifact:{t}": lv for t, lv in login.artifacts.items() if t in tables.artifacts})
    r = _Replay(doc, tables, levels, balance)
    out = {"buys": sum(s["kind"] == "buy" for s in doc["timeline"]), "ok": 0, "safe": 0, "valued": 0, "fails": []}
    fails, rounds = out["fails"], {x["at"]: x for x in doc["rounds"]}
    resonance, knights = login.resonance, list(knights)
    points, floors = login.points, dict(login.floors)

    valued, counted = {}, set()  # the levels confirmed levers reach; families with a count of safe runs so far, now
    now = {}
    for p in pairs:
        target, _, amount = p["lever"].partition("=+")
        if p["verdict"] == "confirmed" and p["advanced"] > 0 and target in levels and amount.isdigit():
            valued.setdefault(target, set()).add(levels[target] + int(amount))
    reached = {}  # the level a target's valued steps go to
    for s in doc["timeline"]:
        if s["kind"] == "buy" and s["valued"]:
            reached[s["target"]] = max(reached.get(s["target"], 0), s["to"])

    def open_round(n):
        if n not in rounds:
            return
        r.caps = rounds[n]["caps"]
        now.clear()
        now.update(rounds[n]["runs"])
        counted.update(now)
        for kind, said in rounds[n]["runs"].items():
            k, of = r.most_runs(kind)
            if (k, of) != (said["k"], said["n"]):
                fails.append(f"round at step {n + 1}, {kind}s: the file says {said['k']} of {said['n']} runs are safe, "
                             f"found {k} of {of}")
    for n, s in enumerate(doc["timeline"]):
        where = f"step {n + 1}"
        open_round(n)
        if s["kind"] == "buy":
            t = s["target"]
            cost = _raw(tables, t, s["to"])
            why = (f"{t} is at {r.levels[t]}, not one below {s['to']}" if s["to"] != r.levels[t] + 1 else
                   "its cost is not the raw row's" if cost != s["cost"] else
                   "it has no cost row" if not cost else
                   "it is not covered: " + ", ".join(f"{k} short {a - r.balance.get(k, 0)}" for k, a in cost.items()
                                                      if a > r.balance.get(k, 0))
                   if any(a > r.balance.get(k, 0) for k, a in cost.items()) else None)
            if why:
                fails.append(f"{where}: {why}")
                return out  # what follows builds on it
            out["ok"] += 1
            kind = t.split(":")[0]
            lead = doc["order"].get(kind, ())
            if s["valued"] and not any(s["to"] <= end for end in valued.get(t, ())):
                fails.append(f"{where}: {t} to {s['to']} is marked valued, and no confirmed row of valued.json reaches it")
            elif s["valued"] and reached[t] not in valued[t]:
                fails.append(f"{where}: {t} to {s['to']} is marked valued, and the steps stop at {reached[t]}, a part of the "
                             "confirmed lever")
            if not s["valued"] and not lead and kind not in now:
                fails.append(f"{where}: {t} is bought in an undecided family, and its round has no count of safe runs")
            if t not in r.fielded(kind) and t not in lead and r.below(r.fielded(kind)) and not s["valued"]:
                fails.append(f"{where}: {t} is fielded by no own team, and {r.below(r.fielded(kind))[0]} is below its cap")
            after, left = {**r.levels, t: s["to"]}, dict(r.balance)
            _add(left, cost, -1)
            if s["valued"]:
                out["valued"] += 1
            else:
                bad = r.grown(after, left)
                fails += [f"{where}: {t} to {s['to']} leaves {c} short {a} of {k}" for c, k, a in bad]
                out["safe"] += not bad
            r.levels, r.balance = after, left
            continue
        cost = {}
        if s["kind"] == "claim":
            pay, why = _claim(tables, login, s)
            if why:
                fails.append(f"{where}: {why}")
                return out
        elif s["kind"] == "resonance":
            if s["from"] != resonance:
                fails.append(f"{where}: resonance is at {resonance}, not {s['from']}")
            cost, pay = _resonance(tables, s, resonance, totals or {}, knights)
            resonance = s["to"]
            if cost != s["cost"] or any(a > r.balance.get(k, 0) for k, a in cost.items()):
                fails.append(f"{where}: the resonance step costs {cost}, which is not the file's or not covered")
        else:
            at = floors.get(s["tower"], 0) if s["source"] == "tower" else points
            if s["from"] != at:
                fails.append(f"{where}: the play starts at {s['from']}, the account stands at {at}")
            pay = _play(tables, s)
            if s["source"] == "tower":
                floors[s["tower"]] = s["to"]
            else:
                points = s["to"]
        if pay != s["pays"]:
            fails.append(f"{where}: it pays {pay} by the raw rows, the file says {s['pays']}")
        _add(r.balance, cost, -1)
        _add(r.balance, pay)
    open_round(len(doc["timeline"]))
    for kind in ("pet", "artifact"):
        if not doc["order"].get(kind) and kind not in counted and r.below(t for t in r.caps if t.startswith(kind + ":")):
            fails.append(f"{kind}s: undecided, and no round has a count of safe runs")
    for e in doc["blocked"]:
        if e["short"]:
            cost = _raw(tables, e["target"], r.levels[e["target"]] + 1)
            short = {k: a - r.balance.get(k, 0) for k, a in cost.items() if a > r.balance.get(k, 0)}
            if short != e["short"]:
                fails.append(f"blocked {e['target']}: short {short} by the raw row, the file says {e['short']}")
    return out
