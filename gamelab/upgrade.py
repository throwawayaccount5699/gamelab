"""OPT-69: the season's upgrade materials as a ledger (what pays them, what the pets and season artifacts
cost, whether the balances of two logins agree with both), and the plan of what to buy ("the plan" below).

Why: before the planner orders upgrades it must know that the config names every income. That is the riskiest assumption
here, so it is a check here and not a sentence: `closed` compares the income of every material with the cost of
every level it buys, and `explain` compares the change of a balance between two logins with the rows in between.

Pure: `tools/upgrades.py` reads the tables through the hosted runtime and the logins from the captures. No item id, line
number or advance level is written here; all come from the tables.

- Income rows: `StagePointReward.FirstReward` of the season, `KnightEpLevel.CampTalentLevelReward`, `TowerFloor.Rewards`
  (READ IN CONFIG). A season row with a `SecondReward` stops the ledger: its claim is a second step of the pointer that is
  not modelled.
- Stage points are claimed one row at a time (READ IN CODE, hu_game_common3.lua 6854-6966, `GetCurrStagePointRewardInfo`):
  `lastRewardID` and `rewardIndex` name the last row taken, the next is `lastRewardID + 1`, and it is offered when its
  `Point` is at or below the points of the season's lines. So a pointer below the highest reached row is a reward not
  claimed yet, and one above it is impossible.
- Resonance rewards have no pointer: they come in the reply of the level-up itself (`hero.Dn_EpLevelUp.reward`,
  `Dn_AllEpLevelUp.reward`, READ IN SCHEMA), and the client's reward view marks a row complete when `KnightLevel` is at or
  below `Knight.epLv` (hu_game_module10.lua 20301-20304). Taken = reached.
- A tower floor pays on its first clear (ASSUMED once); the login holds the finished floors (`Dn_User.tower`).
"""
from collections import Counter, namedtuple
from dataclasses import dataclass, field
from itertools import combinations
from math import comb

ITEM = 1  # the asset type of an item (READ IN CODE: enumx AssetType)
POINTS, RESONANCE, TOWER = "stage points", "resonance", "tower"
Row = namedtuple("Row", "source tower id at pays cond")  # at: point total, resonance level or floor


class LedgerError(ValueError):
    """A table row or a login the ledger does not understand. The message names it."""


@dataclass
class Tables:
    season: int
    points: dict  # row ID -> (Point, FirstReward flat, SecondReward flat)
    resonance: dict  # KnightLevel -> CampTalentLevelReward flat
    floors: dict  # tower type -> {floor: (Rewards flat, UnlockCondition text)}
    pet_costs: dict  # camp -> {level: UpToCost flat}
    pet_skills: dict  # camp -> {level: has a SkillID}: the advances
    artifacts: dict  # season artifact tid -> (MaxLevel, ComposeASR flat, SkillUnlockFairyLevel list)
    artifact_costs: dict  # tid -> {level: UpToCost flat}
    lines: tuple = ()  # SeasonLineTypes_Ep: the lines whose points count


@dataclass
class Login:
    ms: int
    points: int = 0  # over Tables.lines
    pointer: tuple = None  # (lastRewardID, rewardIndex) of the season; None = the login has no entry of the season
    resonance: int = 0
    floors: dict = field(default_factory=dict)  # tower type -> finished floors
    pets: dict = field(default_factory=dict)  # camp -> level
    artifacts: dict = field(default_factory=dict)  # tid -> level
    items: dict = field(default_factory=dict)  # item id -> amount


def triples(flat, where):
    """[(asset type, id, amount)] of a flat reward or cost list; LedgerError naming `where` (table and key) for a list
    that is not made of whole triples."""
    flat = list(flat or ())
    if len(flat) % 3:
        raise LedgerError(f"{where}: {len(flat)} values, not a multiple of 3")
    try:
        v = [int(x) for x in flat]
    except (TypeError, ValueError):
        raise LedgerError(f"{where}: a value that is not a whole number") from None
    return [tuple(v[i:i + 3]) for i in range(0, len(v), 3)]


def items(flat, where):
    """Counter {item id: amount} of the type-1 assets of a list."""
    out = Counter()
    for t, i, a in triples(flat, where):
        if t == ITEM:
            out[i] += a
    return out


def income_rows(tb):
    """Every income row of the season, in the order of each source."""
    out = []
    last = 0
    for rid in sorted(tb.points):
        point, first, second = tb.points[rid]
        where = f"StagePointReward {tb.season}/{rid}"
        if second:
            raise LedgerError(f"{where}: SecondReward is not empty; its claim is not modelled")
        if point < last:
            raise LedgerError(f"{where}: Point {point} is below the row before it")
        last = point
        out.append(Row(POINTS, None, rid, point, items(first, where), None))
    for lv in sorted(tb.resonance):
        out.append(Row(RESONANCE, None, lv, lv, items(tb.resonance[lv], f"KnightEpLevel {lv}"), None))
    for tower in sorted(tb.floors):
        for fl in sorted(tb.floors[tower]):
            flat, cond = tb.floors[tower][fl]
            out.append(Row(TOWER, tower, fl, fl, items(flat, f"TowerFloor {tb.season}/{tower}/{fl}"), cond))
    return out


def pet_cost(tb, camp, level):
    return items(tb.pet_costs[camp][level], f"CampPetLevel {camp}/{level}")


def artifact_cost(tb, tid, level):
    """The item cost of one artifact level without the item the artifact is composed from."""
    c = items(tb.artifact_costs[tid][level], f"FairyLevel {tid}/{level}")
    for i in items(tb.artifacts[tid][1], f"Fairy {tid}"):
        c.pop(i, None)
    return c


def _artifact_levels(tb, tid):
    return [l for l in sorted(tb.artifact_costs.get(tid, {})) if l <= tb.artifacts[tid][0]]


def materials(tb):
    """{item id: label}: the items the pet and season artifact levels cost, each family in the order its levels first ask
    for them. The first of the pets is the catalyst (every level costs it), the others are the vestige tiers."""
    def order(costs):
        first = {}
        for lv, c in costs:
            for i in c:
                first[i] = min(lv, first.get(i, lv))
        return sorted(first, key=lambda i: (first[i], i))
    pets = order((l, pet_cost(tb, c, l)) for c in tb.pet_costs for l in tb.pet_costs[c])
    arts = order((l, artifact_cost(tb, t, l)) for t in tb.artifacts for l in _artifact_levels(tb, t))
    out = {i: "catalyst" if n == 0 else f"vestige tier {n}" for n, i in enumerate(pets)}
    for n, i in enumerate(arts, 1):
        out[i] = f"{out[i]} and artifact material tier {n}" if i in out else f"artifact material tier {n}"
    return out


def total_cost(tb):
    """Counter of every level of every pet and season artifact."""
    out = Counter()
    for c, rows in tb.pet_costs.items():
        for l in rows:
            out.update(pet_cost(tb, c, l))
    for t in tb.artifacts:
        for l in _artifact_levels(tb, t):
            out.update(artifact_cost(tb, t, l))
    return out


def closed(tb):
    """{material: (income of every row, cost of every level)}."""
    income, cost = Counter(), total_cost(tb)
    for r in income_rows(tb):
        income.update(r.pays)
    return {i: (income[i], cost[i]) for i in materials(tb)}


def claimed_id(login):
    """The last StagePointReward row taken, 0 for none: (1, 0) is the state before the first claim."""
    if login.pointer is None or tuple(login.pointer) == (1, 0):
        return 0
    return login.pointer[0]


def reached_id(tb, points):
    """The highest StagePointReward row at or below a point total, 0 below the first."""
    return max((r for r, v in tb.points.items() if v[0] <= points), default=0)


def check_login(tb, login):
    """The number of point rows reached and not claimed. LedgerError for a login the tables rule out: a claim pointer
    above the point total or naming no row, a tower or floor past the table."""
    done = claimed_id(login)
    if done and done not in tb.points:
        raise LedgerError(f"claim pointer {done} names no StagePointReward row of season {tb.season}")
    if done and tb.points[done][0] > login.points:
        raise LedgerError(f"claim pointer {done} is above the point total: its row needs {tb.points[done][0]}, the "
                          f"login has {login.points}")
    for t, f in sorted(login.floors.items()):
        top = max(tb.floors.get(t, {}), default=0)
        if f > top:
            raise LedgerError(f"tower {t}: finished floor {f} is past the TowerFloor table (to {top})")
    reached = reached_id(tb, login.points)
    return sum(1 for r in tb.points if done < r <= reached)


def taken(row, login):
    if row.source == POINTS:
        return row.id <= claimed_id(login)
    if row.source == RESONANCE:
        return row.at <= login.resonance
    return row.at <= login.floors.get(row.tower, 0)


def spent(tb, login):
    """Counter of the levels the account's pets and season artifacts stand at."""
    return _level_cost(tb, Login(0), login)


def _level_cost(tb, a, b):
    out = Counter()
    for camp, lv in b.pets.items():
        for l in range(a.pets.get(camp, 0) + 1, lv + 1):
            if l not in tb.pet_costs.get(camp, {}):
                raise LedgerError(f"pet camp {camp}: level {l} is not in the CampPetLevel table")
            out.update(pet_cost(tb, camp, l))
    for tid, lv in b.artifacts.items():
        if tid not in tb.artifacts:
            continue  # not a season artifact: other materials
        for l in range(a.artifacts.get(tid, 0) + 1, lv + 1):
            if l not in tb.artifact_costs.get(tid, {}):
                raise LedgerError(f"season artifact {tid}: level {l} is not in the FairyLevel table")
            out.update(artifact_cost(tb, tid, l))
    return out


def next_rows(rows, login, item, gate):
    """The nearest row of each source (each tower) that pays `item` and is not taken: [{source, tower, at, ahead, amount,
    gate}]. `gate(cond)` judges a floor's UnlockCondition: True, False or None (not evaluated). Point and resonance rows have
    none in the config ("no condition"; the season phase caps both elsewhere, not judged here); a point row already
    reached is "claim now"."""
    out, seen = [], set()
    for r in rows:
        k = (r.source, r.tower)
        if k in seen or not r.pays.get(item) or taken(r, login):
            continue
        seen.add(k)
        have = {POINTS: login.points, RESONANCE: login.resonance}.get(r.source, login.floors.get(r.tower, 0))
        if r.source == POINTS and r.at <= have:
            state = "claim now"
        elif r.cond is None:
            state = "no condition"
        else:
            state = {True: "open", False: "locked", None: "not evaluated"}[gate(r.cond)]
        out.append({"source": r.source, "tower": r.tower, "at": r.at, "ahead": max(0, r.at - have),
                    "amount": r.pays[item], "gate": state})
    return out


def ledger(tb, login, gate):
    """The account's ledger as a plain document. `other` = held + spent - earned: what the tables do not explain."""
    unclaimed = check_login(tb, login)
    rows, used = income_rows(tb), spent(tb, login)
    out = {"season": tb.season, "login_ms": login.ms, "points": login.points, "unclaimed_rows": unclaimed,
           "resonance": login.resonance, "floors": {str(t): f for t, f in sorted(login.floors.items())},
           "pets": {str(c): {"level": lv, "next_advance": next((l for l in sorted(tb.pet_skills.get(c, {}))
                                                               if l > lv and tb.pet_skills[c][l]), None)}
                    for c, lv in sorted(login.pets.items())},
           "artifacts": {str(t): {"level": lv, "next_skill": next((l for l in tb.artifacts[t][2] if l > lv), None)}
                         for t, lv in sorted(login.artifacts.items()) if t in tb.artifacts}, "materials": []}
    for item, label in materials(tb).items():
        src = {}
        for r in rows:
            if r.pays.get(item):
                s = src.setdefault(r.source, {"rows": 0, "total": 0, "earned": 0})
                s["rows"] += 1
                s["total"] += r.pays[item]
                s["earned"] += r.pays[item] if taken(r, login) else 0
        for s in src.values():
            s["left"] = s["total"] - s["earned"]
        earned, held = sum(s["earned"] for s in src.values()), login.items.get(item, 0)
        out["materials"].append({"item": item, "label": label, "held": held, "earned": earned, "spent": used[item],
                                 "total": sum(s["total"] for s in src.values()),
                                 "left": sum(s["left"] for s in src.values()), "other": held + used[item] - earned,
                                 "sources": src, "next": next_rows(rows, login, item, gate)})
    return out


def went_back(a, b):
    """Why login `b` cannot follow login `a` by income and level-ups alone, or None."""
    if any(b.pets.get(c, 0) < lv for c, lv in a.pets.items()):
        return "reset seen"
    if (any(b.artifacts.get(t, 0) < lv for t, lv in a.artifacts.items())
            or any(b.floors.get(t, 0) < f for t, f in a.floors.items())
            or claimed_id(b) < claimed_id(a) or b.resonance < a.resonance):
        return "went back"
    return None


def explain(tb, a, b):
    """One pair of consecutive logins: {"status", "moved", "materials": {id: {change, income, spend, residual}}}. Status:
    "explained" (every residual 0), "residual", "reset seen" (a pet level fell), "went back" (another count fell) or
    "refused: why" (a login the tables rule out)."""
    mats = materials(tb)
    try:
        check_login(tb, a)
        check_login(tb, b)
        spend = _level_cost(tb, a, b)
    except LedgerError as e:
        return {"status": f"refused: {e}", "moved": True, "materials": {}}
    income = Counter()
    for r in income_rows(tb):
        if taken(r, b) and not taken(r, a):
            income.update(r.pays)
    out = {}
    for i in mats:
        change = b.items.get(i, 0) - a.items.get(i, 0)
        out[i] = {"change": change, "income": income[i], "spend": spend[i],
                  "residual": change - income[i] + spend[i]}
    status = went_back(a, b) or ("residual" if any(m["residual"] for m in out.values()) else "explained")
    return {"status": status, "moved": status != "explained" or any(any(m.values()) for m in out.values()),
            "materials": out}


def pairs(tb, logins):
    return [explain(tb, a, b) for a, b in zip(logins, logins[1:])]


# ---- the plan --------------------------------------------------------------------------------------------------------
# What to buy now, what is held and for what, what is blocked. No battle is played, so between two uses of a material the
# plan keeps the choice open unless battles of today's inputs or unanimous sources decide it.
#
# - A target is ("pet", camp) or ("artifact", tid); an asset is (asset type, id). A target's chain is every single level
#   from its own up to its cap: the last level whose gate is open with the other targets unchanged and whose co-materials
#   (what only the advances of the family cost) are held or still paid by an open income row.
# - A family (the pets, the season artifacts) is decided by a confirmed valued row that goes through an advance, else when
#   every own source that names a target names the same one and the records use it most on those fronts. Then the first
#   target of the order below its cap is the only contender. Else every fielded target below its cap contends.
# - The one test: a buy is safe when no contender's shortfall for its whole chain is larger after it than before. The
#   shortfall of a material is what the rest of the chain needs beyond the balance.
# - Valued rows are bought first, whatever they do to another contender: the test keeps options no battle has judged.
# - The balance holds only what is collected at that point of the timeline: claims, resonance steps that are open and
#   covered, then the plays of today's wins one by one, each followed by the buys that become safe.
# `gamelab/upgrade_verify.py` checks a written plan with code of its own.

PET, ARTIFACT = "pet", "artifact"
KINDS = (PET, ARTIFACT)
VALUED, SAFE = "valued", "safe"
AGREE_NOW, AGREE_EARLIER = ("every source agrees, own teams of today's inputs",
                            "every source agrees, own teams from an earlier login")
NOT_READ, NO_SOURCE = "own sources not read", "no own source names one"
NO_LEVELS = "the one own teams field has no levels to buy"
SEVERAL, NOT_RECORDS = "own sources name different targets", "the records use another one most"
Source = namedtuple("Source", "name fresh counts")  # counts: {target, or None for a team without one: teams}
Front = namedtuple("Front", "name kind sources top")  # top: the target the records use most there, or None
Priced = namedtuple("Priced", "gate cost unresolved")  # gate: "open", "locked (why)", "not evaluated (why)"


@dataclass
class Choice:
    """One family: `order` of the decided targets (empty: undecided), `why`, `fielded` {target: (own teams, of today's
    inputs)} of the targets a majority of an own source fields."""
    order: list
    why: str
    fielded: dict


def named(source):
    """The target a majority of a source's teams field, None when there is none. Teams that field no pet or artifact name
    nothing, so they are not in the count."""
    counts = {k: n for k, n in source.counts.items() if k not in (None, "none")}
    top = max(counts, key=lambda k: counts[k], default=None)
    return top if isinstance(top, tuple) and 2 * counts[top] > sum(counts.values()) else None


def decide(kind, fronts, deep=()):
    """The `Choice` of a family. `fronts` None: own teams and records were not read. `deep`: targets of confirmed valued rows
    that go through an advance, best first."""
    mine = [f for f in fronts or () if f.kind == kind]
    says = [(f, s, named(s)) for f in mine for s in f.sources if named(s) is not None]
    fielded = {}
    for t in {t for *_, t in says}:
        fielded[t] = (sum(s.counts.get(t, 0) for f in mine for s in f.sources), any(s.fresh for _, s, n in says if n == t))
    if deep:
        return Choice(list(deep), VALUED, fielded)
    if fronts is None or not says:
        return Choice([], NOT_READ if fronts is None else NO_SOURCE, fielded)
    if len(fielded) > 1:
        return Choice([], SEVERAL, fielded)
    if any(f.top != t for f, _, t in says):
        return Choice([], NOT_RECORDS, fielded)
    return Choice(list(fielded), AGREE_NOW if all(s.fresh for _, s, _ in says) else AGREE_EARLIER, fielded)


def valued_order(rows, share):
    """Valued rows best first: confirmed flips, then what they advance, then cost (`share(row)`), then the lowest id."""
    return sorted(rows, key=lambda r: (-r["flips"], -r["advanced"], share(r), r["target"], r["to"]))


def _share(cost, held):
    """A cost as the shares it takes of the balances, the largest first: compares costs without converting them."""
    return tuple(sorted((a / held[k] if held[k] else float("inf") for k, a in cost.items()), reverse=True))


class Planner:
    """Builds the timeline. `offer(state, target) -> (state after its next level, Priced)`; `levels` {target: level}, `held`
    {asset: amount}; `advances` {target: levels with a skill}; `coming` {asset: what the open income rows still pay};
    `choices` {kind: Choice}; `valued` confirmed rows {"target", "to", ...}, best first."""

    def __init__(self, offer, state, levels, held, advances, coming, choices, valued=()):
        self.offer, self.state, self.levels, self.held = offer, state, dict(levels), Counter(held)
        self.advances, self.coming, self.choices = advances, Counter(coming), choices
        self.valued, self.timeline, self.rounds = list(valued), [], []
        self.look()

    # -- chains
    def look(self):
        """Reads every chain from here: `chain` {target: {level: cost}} up to the cap, `ends` {target: why it ends}."""
        self.chain, self.ends = {}, {}
        plain = {k: set() for k in KINDS}
        whole = {}
        for t, level in sorted(self.levels.items()):
            state, rows, why = self.state, {}, None
            while why is None:
                after, p = self.offer(state, t)
                if p is None:
                    break
                if p.gate != "open":
                    why = p.gate
                elif p.unresolved:
                    why = "unresolved cost: " + "; ".join(p.unresolved)
                else:
                    level += 1
                    rows[level], state = p.cost, after
                    if level not in self.advances[t]:
                        plain[t[0]].update(p.cost)
            whole[t] = rows
            if why:
                self.ends[t] = why
        for t, rows in whole.items():
            need, self.chain[t] = Counter(), {}
            for level, cost in rows.items():
                need.update({k: a for k, a in cost.items() if k not in plain[t[0]]})
                lack = [k for k, a in need.items() if a > self.held[k] + self.coming[k]]
                if lack:
                    self.ends[t] = "the season's open rows do not pay enough of a material of the advance"
                    break
                self.chain[t][level] = cost

    def cap(self, t):
        return max(self.chain[t], default=self.levels[t])

    def needs(self, t, levels):
        out = Counter()
        for level, cost in self.chain[t].items():
            if level > levels[t]:
                out.update(cost)
        return out

    # -- the test
    def offered(self, kind):
        """The targets of a family that may be bought: the fielded ones, all when none of them is below its cap."""
        below = [t for t in sorted(self.levels) if t[0] == kind and self.levels[t] < self.cap(t)]
        return [t for t in below if t in self.choices[kind].fielded or t in self.choices[kind].order] or below

    def contenders(self, kind):
        lead = [t for t in self.choices[kind].order if t in self.levels and self.levels[t] < self.cap(t)]
        return lead[:1] or self.offered(kind)

    def safe(self, buys, cost, pay=()):
        """Whether the levels `buys` {target: level} for `cost`, with `pay` collected, are payable and enlarge no
        contender's shortfall."""
        after = Counter(self.held)
        after.subtract(cost)
        if any(a < 0 for a in after.values()):
            return False
        after.update(dict(pay))
        levels = {**self.levels, **buys}
        for kind in KINDS:
            for c in self.contenders(kind):
                now, then = self.needs(c, self.levels), self.needs(c, levels)
                if any(a - after[k] > max(0, now[k] - self.held[k]) for k, a in then.items()):
                    return False
        return True

    # -- the plain runs of an undecided family
    def rank(self, kind):
        """The targets of a family in buying order: most own teams, today's inputs first, the lowest id."""
        f = self.choices[kind].fielded
        return sorted((t for t in self.levels if t[0] == kind), key=lambda t: (t not in f, -f.get(t, (0,))[0],
                                                                               not f.get(t, (0, 0))[1], t))

    def runs(self, kind):
        """{target: (last level, cost)} of the whole plain runs that are offered, in buying order."""
        out = {}
        offered = self.offered(kind)
        for t in self.rank(kind):
            if t not in offered or self.levels[t] + 1 in self.advances[t]:
                continue
            last = min([a - 1 for a in self.advances[t] if a > self.levels[t]] + [self.cap(t)])
            cost = Counter()
            for level in range(self.levels[t] + 1, last + 1):
                cost.update(self.chain[t][level])
            out[t] = (last, cost)
        return out

    def best_runs(self, kind):
        """What the plan says about the runs: the largest number K of whole runs that are safe together, found by trying
        every subset, the pick of that size, and what buying all of them would leave."""
        runs = self.runs(kind)
        total = lambda ts: sum((runs[t][1] for t in ts), Counter())  # noqa: E731
        ends = lambda ts: {t: runs[t][0] for t in ts}  # noqa: E731
        k, sets = 0, [()]
        for n in range(len(runs), 0, -1):
            good = [ts for ts in combinations(runs, n) if self.safe(ends(ts), total(ts))]
            if good:
                k, sets = n, good
                break
        same = len({tuple(sorted(c.items())) for _, c in runs.values()}) == 1
        out = {"n": len(runs), "k": k, "pick": list(sets[0]), "any": same and len(sets) == comb(len(runs), k),
               "runs": [{"target": t, "frm": self.levels[t], "to": e, "cost": dict(c)} for t, (e, c) in runs.items()]}
        if k < len(runs):
            levels, left = {**self.levels, **ends(runs)}, Counter(self.held)
            left.subtract(total(runs))
            worst = None
            for c in self.contenders(kind):
                for m, a in self.needs(c, levels).items():
                    if not any(m in cost for _, cost in runs.values()):
                        continue  # no run spends it, so it holds none back
                    row = {"material": m, "left": left[m], "short": a - left[m], "need": a, "target": c, "cap": self.cap(c),
                           "before": max(0, self.needs(c, self.levels)[m] - self.held[m])}
                    if worst is None or (row["short"], c in runs) > (worst["short"], worst["target"] in runs):
                        worst = row
            out["trade"] = worst
        return out

    # -- buying
    def buy(self, t, why):
        after, p = self.offer(self.state, t)
        self.state = after
        self.levels[t] += 1
        self.held.subtract(p.cost)
        self.timeline.append({"kind": "buy", "target": t, "to": self.levels[t], "cost": dict(p.cost), "why": why,
                              "advance": self.levels[t] in self.advances[t], "valued": why == VALUED})

    def can(self, t):
        """The cost of the next level of `t` when it is inside its chain, open now and covered, else None."""
        cost = self.chain[t].get(self.levels[t] + 1)
        if cost is None or any(a > self.held[k] for k, a in cost.items()) or self.offer(self.state, t)[1].gate != "open":
            return None
        return cost

    def lacks(self, r):
        """What the balance is short of for all the levels a valued row still needs ({}: it is covered), None when its chain
        ends before them. The battles were won with the whole lever, so a part of it is worth nothing they show."""
        t, need = r["target"], Counter()
        for level in range(self.levels[t] + 1, r["to"] + 1):
            if level not in self.chain[t]:
                return None
            need.update(self.chain[t][level])
        return {k: a - self.held[k] for k, a in need.items() if a > self.held[k]}

    def leaders(self):
        """The targets whose valued row makes them the only contender, best first: the row goes through an advance and will be
        bought. It walks the rows as `lead` does, with the balance each leaves, and buys nothing."""
        levels, held, out, waits = dict(self.levels), Counter(self.held), [], None
        for r in self.valued:
            t = r["target"]
            if self.levels[t] >= r["to"] or waits not in (None, t):
                continue
            short = self.lacks(r)
            if short:
                waits = t
            elif short == {}:
                if any(self.levels[t] < a <= r["to"] for a in self.advances[t]):
                    out.append(t)
                for level in range(self.levels[t] + 1, r["to"] + 1):
                    self.held.subtract(self.chain[t][level])
                self.levels[t] = r["to"]
        self.levels, self.held = levels, held
        return out

    def pending(self):
        """The valued rows that were not reached: [{"target", "to", "short", "why", "behind"}]. "behind": the target of the
        better row that is not covered and that this one, which is, waits for."""
        out, first = [], None
        for r in self.valued:
            t = r["target"]
            if t in self.levels and self.levels[t] < r["to"]:
                short, behind = self.lacks(r), None
                if short:
                    why, first = "short", first or t
                elif short is None:
                    why = self.ends.get(t, "it is past the last level")
                elif self.can(t) is None:
                    why = self.offer(self.state, t)[1].gate
                else:
                    why, behind = "waits", first
                out.append({"target": t, "to": r["to"], "short": short or {}, "why": why, "behind": behind})
        return out

    def lead(self):
        """The next level a valued row or a decided contender asks for, None when there is none or it is not covered. A valued
        row is bought whole or not at all; when the balance falls short of one, only a shorter row of the same target may
        still be bought, because the rows behind it would spend what it needs."""
        waits = None
        for r in self.valued:
            t = r["target"]
            if t in self.levels and self.levels[t] < r["to"] and waits in (None, t):
                short = self.lacks(r)
                if short:
                    waits = t
                elif short == {} and self.can(t) is not None:
                    return t, VALUED
        for kind in KINDS:
            for c in self.contenders(kind):
                cost = self.can(c) if c in self.choices[kind].order else None
                if cost is not None and self.safe({c: self.levels[c] + 1}, cost):
                    why = self.choices[kind].why
                    return c, SAFE if why == VALUED else why  # past the end of its valued row a level is tested
        return None

    def spare(self, order):
        """The next level that is safe: plain runs target by target in `order`, then an advance."""
        for advance in (False, True):
            for kind in KINDS:
                offered = self.offered(kind)
                for t in order[kind]:
                    if t in offered and (self.levels[t] + 1 in self.advances[t]) == advance:
                        cost = self.can(t)
                        if cost is not None and self.safe({t: self.levels[t] + 1}, cost):
                            return t, SAFE
        return None

    def run(self):
        """Buys everything the rules allow on the balance of now. A round reads the chains anew: what was bought can lift
        a gap lock or use up a co-material. Valued rows and decided contenders come first, in rounds of their own."""
        while True:
            self.look()
            info = {"at": len(self.timeline), "caps": {t: self.cap(t) for t in self.levels}, "runs": {}, "chains": {
                k: [{"target": c, "frm": self.levels[c], "cap": self.cap(c), "needs": dict(self.needs(c, self.levels))}
                    for c in self.contenders(k)] for k in KINDS}}
            while (got := self.lead()) is not None:
                self.buy(*got)
            if len(self.timeline) > info["at"]:
                self.rounds.append(info)
                continue
            info["runs"] = {k: self.best_runs(k) for k in KINDS if not self.choices[k].order and self.offered(k)}
            order = {k: sorted(self.rank(k), key=lambda t: t not in info["runs"].get(k, {"pick": ()})["pick"])
                     for k in KINDS}
            while (got := self.spare(order)) is not None:
                self.buy(*got)
            bought = len(self.timeline) > info["at"]
            if bought or not any(r["runs"] for r in self.rounds):
                self.rounds.append(info)
            if not bought:
                return

    def collect(self, entry):
        """A claim, a play or a resonance step: `entry` with its "pays", and a "cost" for a resonance step."""
        self.held.subtract(entry.get("cost", {}))
        self.held.update(entry["pays"])
        self.coming.subtract(entry["pays"])
        self.timeline.append(entry)

    def set_back(self):
        """What the artifact levels bought take from another artifact, None when nothing: of the others' next skill levels that
        are further from being paid than without these buys, the one that is short of the least: {"target", "frm", "to",
        "material", "need", "short", "without"} ("without": how much would be short without the buys)."""
        spent, out = Counter(), []
        bought = [s for s in self.timeline if s["kind"] == "buy" and s["target"][0] == ARTIFACT]
        for s in bought:
            spent.update(s["cost"])
        for t in sorted(set(self.chain) - {s["target"] for s in bought}):
            level = self.levels[t]
            to = min((a for a in self.advances[t] if level < a <= self.cap(t)), default=None)
            if t[0] != ARTIFACT or to is None:
                continue
            need = Counter()
            for n in range(level + 1, to + 1):
                need.update(self.chain[t][n])
            for k, a in need.items():
                e = {"target": t, "frm": level, "to": to, "material": k, "need": a, "short": max(0, a - self.held[k]),
                     "without": max(0, a - self.held[k] - spent[k])}
                if e["short"] > e["without"]:
                    out.append(e)
        return min(out, key=lambda e: (e["short"], e["target"]), default=None)

    def rest(self):
        """({held}, {blocked}, {not offered}) at the end: the next level of every target that was not bought. Held: covered,
        but another contender's chain needs what it costs. Blocked: short of a material, or its chain ends here."""
        held, blocked, idle = [], [], []
        for t in sorted(self.levels):
            level, cost = self.levels[t] + 1, self.chain[t].get(self.levels[t] + 1)
            if cost is None:
                if t in self.ends:
                    blocked.append({"target": t, "to": level, "short": {}, "why": self.ends[t]})
                continue
            if t not in self.offered(t[0]):
                idle.append({"target": t, "to": level, "for": self.contenders(t[0])})
                continue
            gate = self.offer(self.state, t)[1].gate
            if gate != "open":  # open with the others where they stood, not where they are now
                blocked.append({"target": t, "to": level, "short": {}, "why": gate})
                continue
            e = {"target": t, "to": level, "cost": dict(cost), "advance": level in self.advances[t]}
            short = {k: a - self.held[k] for k, a in cost.items() if a > self.held[k]}
            if short:
                blocked.append({**e, "short": short, "why": "short"})
            else:
                held.append({**e, "why": self.choices[t[0]].why})
        return held, blocked, idle


# ---- the value round: what the battles of `rank-levers.json` say ----------------------------------------------------
# A lever is worth its price where it, and not a lucky seed, beats a blocker. So a flip counts by its held-out seeds, which
# the run did not choose the team on, and against the same team without the lever.

CONFIRMED, WEAK, NOT_UPGRADE = "confirmed", "weak", "not the upgrade"
NO_FLIP, NOT_ESTABLISHED, NOT_PLAYED, OUT_OF_DATE = "no flip", "not established", "not played", "out of date"
WINNABLE = "the blocker is winnable today"  # how `tools.frontier` begins the reason of a pair whose baseline wins


HELD_OUT_MIN = 10  # fewer fresh seeds than this settle nothing, whatever a round asked for


def judge_pairs(pairs, wanted, beaten=(), seeds=HELD_OUT_MIN):
    """(rows, wanted levers without a pair) of the `pairs` of `rank-levers.json` that answer the levers `wanted`, by the
    lever played or by a given spec it stands for (`asked`). A row: {"front", "stage", "shown", "prize", "lever", "asked",
    "flipped", "advanced", "verdict", "reason", "held_out"}, in stage order. The verdict comes from the held-out battles; a side
    counts when it was played on all the `seeds` that were asked, and on `HELD_OUT_MIN` at least:
    - "not the upgrade": some winner of that blocker, of any lever's pair, wins half of them or more without a lever, so the
      stage was winnable without spending;
    - "not established": else, and for some winner of that blocker, of any lever's pair, that is not known;
    - "confirmed": else, and for the pair's best winner the lower end of the wins under the lever is at least one half;
    - "weak": that end is under one half for every winner;
    - "out of date": the blocker is one of `beaten`, the stages a saved team of today's inputs wins on every seed;
    "not established" is also said where a battle with the lever is missing (host errors, not played). Never a loss.
    "advanced" is the blocker and the won stages behind it, 0 while an earlier blocker of that front still stands."""
    wanted = set(wanted)

    def known(w, *sides):
        h = w.get("held_out") or {}
        return all((h.get(k) or {}).get("low") is not None and h[k]["n"] == seeds >= HELD_OUT_MIN for k in sides)

    def wins_anyway(h):  # half of all that were asked: enough also when the rest is missing
        none = (h or {}).get("none")
        return bool(none) and 2 * none["wins"] >= max(none["n"], seeds)
    free = {p["stage"] for p in pairs for w in p["winners"] if wins_anyway(w.get("held_out"))}
    dark = {p["stage"] for p in pairs for w in p["winners"] if not known(w, "none")} - free
    rows, passed, found = [], {}, set()
    for p in sorted(pairs, key=lambda p: (p["kind"], p["stage"])):  # `shown` is text
        names = {p["lever"], *p["asked"]} & wanted
        if not names:
            continue
        found |= names
        sure = [w["held_out"] for w in p["winners"] if known(w, "lever", "none")]
        best = max(sure, key=lambda h: (wins_anyway(h), h["lever"]["low"]), default=None)
        reason = p["reason"] or ""
        if p["stage"] in beaten:
            verdict = OUT_OF_DATE
            reason = f"{p['kind']} stage {p['shown']}: a saved team of today's inputs wins it on every seed; its row is out of date"
        elif not p["played"]:
            verdict = (NOT_ESTABLISHED if reason.startswith(NOT_ESTABLISHED) else
                       NOT_UPGRADE if reason.startswith(WINNABLE) else NOT_PLAYED)
        elif not p["winners"]:
            verdict = NO_FLIP
        elif p["stage"] in free:
            verdict = NOT_UPGRADE
        elif p["stage"] in dark:
            verdict = NOT_ESTABLISHED
            reason = reason or "what a winner of that stage does without a lever is not established"
        elif best is not None and 2 * best["lever"]["low"] >= 1:
            verdict = CONFIRMED
        else:
            verdict = WEAK if len(sure) == len(p["winners"]) else NOT_ESTABLISHED
        line = (p["kind"], p["lever"])
        before = passed.get(line, True)
        passed[line] = before and verdict in (CONFIRMED, NOT_UPGRADE, OUT_OF_DATE)
        rows.append({"front": p["kind"], "stage": p["stage"], "shown": p["shown"], "prize": p["prize"], "lever": p["lever"],
                     "asked": p["asked"], "flipped": bool(p["winners"]) if p["played"] and verdict != OUT_OF_DATE else None, "verdict": verdict,
                     "advanced": 1 + p["prize"] if before and verdict == CONFIRMED else 0, "reason": reason or None,
                     "held_out": best})
    return rows, sorted(wanted - found)


def reach(at, last, got, is_open=lambda n: True):
    """How far saved wins carry from position `at` (the last one done): {"at", "today", "earlier", "stop"}. `got` is
    {position: (won, of today's inputs, file)}. "today" ends the unbroken run of wins of today's inputs, "earlier" the run
    when wins of an earlier login or pack count too; "stop" is why "today" ends there."""
    today, n = at, at + 1
    while n <= last and is_open(n) and got.get(n, (False, False))[:2] == (True, True):
        today, n = n, n + 1
    if n > last:
        stop = "end"
    elif not is_open(n):
        stop = "locked"
    elif n not in got:
        stop = "no result"
    elif got[n][0]:
        stop = "earlier login, needs a fresh run"
    else:
        stop = "lost" if got[n][1] else "lost on an earlier login"
    earlier = today
    while earlier < last and is_open(earlier + 1) and got.get(earlier + 1, (False,))[0]:
        earlier += 1
    return {"at": at, "today": today, "earlier": earlier, "stop": stop}


def assets(flat, where):
    """Counter {(asset type, id): amount} of a reward list, currencies and items alike."""
    out = Counter()
    for t, i, a in triples(flat, where):
        out[(t, i)] += a
    return out


def pays(tb, source, low, high, tower=None):
    """What the rows of a source with `low` < at <= `high` pay, by `assets`: point total, resonance level or floor."""
    out = Counter()
    if source == POINTS:
        for rid, (point, first, _) in tb.points.items():
            if low < point <= high:
                out.update(assets(first, f"StagePointReward {tb.season}/{rid}"))
    elif source == RESONANCE:
        for lv, flat in tb.resonance.items():
            if low < lv <= high:
                out.update(assets(flat, f"KnightEpLevel {lv}"))
    else:
        for floor, (flat, _) in tb.floors[tower].items():
            if low < floor <= high:
                out.update(assets(flat, f"TowerFloor {tb.season}/{tower}/{floor}"))
    return out


def unclaimed(tb, login):
    """(the StagePointReward rows the login has reached and not claimed, what they pay)."""
    ids = [r for r in sorted(tb.points) if claimed_id(login) < r <= reached_id(tb, login.points)]
    out = Counter()
    for r in ids:
        out.update(assets(tb.points[r][1], f"StagePointReward {tb.season}/{r}"))
    return ids, out
