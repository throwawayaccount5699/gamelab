"""Which charms add the most damage to one Dream Realm team, and which of them the account can get now (ENV-12).

    .venv/bin/python -m tools.modes dream-realm CAPTURES --acct NAME --date D --search charms [--teams FILE]
        [--seeds S | --seed N ...] [--fresh K] [--workers N] [--out FILE]

Why: the player has to choose which charms to craft or equip first. `tools.lineup --flip` cannot say it: it plays the
template's artifact, only higher qualities and only the series the game recommends. This plays ONE fixed team (heroes,
squares, artifact) against the boss of a day and changes nothing but `Hero.gemIDs`, on the same seeds for every variant:

1. the base, as the account wears it;
2. per hero, every full set (quality, series) that is enabled for it (`what_if.gem_sets`), and no charms;
3. every set that all heroes have, on all of them at once, and no charms at all;
4. each hero's best single set together. A hero whose sets are all no better than what it wears keeps that; of equal
   sets the lower quality counts, then the lower series.

The team is the one of `--teams FILE`, else the newest own Dream Realm battle. A battle that several variants share (the
team of one hero) is played once. The swap is made in the process that plays (`CharmScorer`). That a swap equals an
engine started with that roster is tested by the run itself: `--fresh K` plays the base and the K best variants again on
new engine starts whose roster holds the change (exit 1 when one differs, or when a battle was lost twice with its worker:
`tools.score_pool`).

It is a what-if: the printed lines and the file (`kind`) say so. The file holds what decides its numbers under `inputs`,
with the time of the login behind `now`, `afford` and `cost`, and the time of the charm panel (null without one). The default
file name carries a hash of all `inputs`, and a file made from other inputs is never written over.

`now` says what the account can do with a set, from its login (READ IN CODE hu_game_common1.lua
`HeroGemUtils.CheckHeroGemPosForg`, 402130-402413, and `ed.checkCostGroup`, up to 142702; GemForging and CostGroup configs):

    worn            it is what the team wears
    take off        no charms
    equip           every charm of it is owned (worn, or in the newest `gem.openPanel` reply of the folders)
    craft           the missing charms can be forged: floor reached, charm before owned, cost covered
    short           as craft, but a cost is not covered
    after qN        a missing charm needs the owned charm of quality N of its position first (`NeedPrev`; same series, or
                    one without a series)
    floor N         the forge opens at Idol Tower floor N
    unknown         the config has no forging row, or a cost this tool cannot read

Forging costs are counted once per missing charm. Not counted: recycling, and the diamonds of a second change within a
day (Param Gem_WearEquipCost). A charm forged since the panel was read shows as missing.
"""
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import lineup, modes, score_pool, what_if  # noqa: E402

SEEDS = 8
CURRENCY, ITEM, COST_GROUP = 1001, 1, 29   # asset types of a cost triple (docs/sim/optimizer.md, "Upgrade what-ifs")
NOW = ("worn", "take off", "equip", "craft")   # what can be had today
TOP = 10                                   # rows of the last table

_LUA_GROUPS = """function()
  pcall(function() ed.ConfigMgr:LoadConfigFile('CostGroup') end)
  local o = {}
  for id, rows in pairs(config.CostGroupTable or {}) do
    for order, r in pairs(rows) do
      if r.Cost and r.Cost[3] then
        o[#o + 1] = table.concat({id, order, r.Cost[1], r.Cost[2], r.Cost[3]}, ' ')
      end
    end
  end
  return table.concat(o, '\\n')
end"""


class CharmScorer(modes.DreamScorer):
    """`DreamScorer` for teams that carry changed heroes: (heroes, squares, artifact, ((hero id, msg.Hero bytes), ...)).
    The bytes are part of the battle's key and stand in the roster for that one battle, as `lineup._play_hero` does."""

    def _battle(self, field, team, seed):
        old = lineup._W["roster"]
        lineup._W["roster"] = {**old, **dict(team[3])}
        try:
            return super()._battle(field, team[:3], seed)
        finally:
            lineup._W["roster"] = old


# ---- sets and what they take ----

def worn(hero):
    """The (quality, series) of the full set the hero wears, "none", or "mixed" (one or two charms, or unequal ones)."""
    ids = list(hero.gemIDs)
    if not ids:
        return "none"
    kinds = {what_if.decode_gem(g)[2:] for g in ids}
    return kinds.pop() if len(kinds) == 1 and len({what_if.decode_gem(g)[1] for g in ids}) == 3 else "mixed"


def label(s):
    return s if isinstance(s, str) else f"q{s[0]} s{s[1]}"


def read_groups(lua):
    """{cost group: [(asset type, id, amount per unit)]} in the client's order."""
    rows = sorted(tuple(int(float(x)) for x in line.split()) for line in str(lua.eval(_LUA_GROUPS)()).splitlines())
    out = {}
    for group, _, *cost in rows:
        out.setdefault(group, []).append(tuple(cost))
    return out


def pay(cost, balances, groups):
    """{triple key: short?} of `cost` ({(type, id): amount}) paid in one go: True short, None not readable. The single
    assets go first, then the groups, each from its options in order, so that nothing is spent twice."""
    left, out = dict(balances), {}
    for k in sorted(cost, key=lambda k: (k[0] == COST_GROUP, k)):
        need = cost[k]
        if k[0] == COST_GROUP:
            options = groups.get(k[1])
        else:
            options = [(*k, 1)] if k[0] in (CURRENCY, ITEM) else None
        if not options:
            out[k] = None
            continue
        for t, i, unit in options:
            n = min(need, left.get((t, i), 0) // unit) if unit > 0 else 0
            left[(t, i)] = left.get((t, i), 0) - n * unit
            need -= n
        out[k] = need > 0
    return out


def availability(parts, owned, rules, ctx, groups):
    """{now, forgeable, afford, cost} of wearing `parts` ([(hero id, charm ids)]) when `owned` (charm ids) is held."""
    missing = [(h, g) for h, gems in parts for g in gems if g not in owned]
    if not missing:
        return {"now": "equip" if any(gems for _, gems in parts) else "take off", "forgeable": True, "afford": True, "cost": "-"}
    floor, before, cost, unknown = 0, 0, Counter(), False
    have = {what_if.decode_gem(g) for g in owned}
    for h, g in missing:
        _, pos, q, series = what_if.decode_gem(g)
        row = rules.forge.get(rules.heroes[h].job, {}).get(q)
        if row is None or row[0] is None:
            unknown = True
        if row is None:
            continue
        floor = max(floor, row[0] or 0)
        if row[1] and not {(h, pos, q - 1, 0), (h, pos, q - 1, series)} & have:
            before = max(before, q - 1)
        for t, i, n in what_if.triples(row[2]):
            cost[(t, i)] += n
    paid = pay(cost, ctx.balances, groups)
    afford = False if any(paid.values()) else None if unknown or None in paid.values() else True
    locked = ctx.floor is not None and floor > ctx.floor
    now = (f"floor {floor}" if locked else f"after q{before}" if before else "short" if afford is False else
           "unknown" if afford is None or ctx.floor is None else "craft")
    text = ", ".join(f"{'group ' if t == COST_GROUP else ''}{i}:{n:,}{ {True: '!', None: '?', False: ''}[paid[t, i]]}"
                     for (t, i), n in sorted(cost.items()))
    return {"now": now, "forgeable": not locked, "afford": afford, "cost": text or "-"}


# ---- the variants ----

def single(hero, s, rules, ctx):
    """One hero with one set ("none" or (quality, series)): {set, gems, blob} (blob None when nothing changes), or
    {set, reason} when the rules reject it."""
    try:
        new, _ = what_if.apply(hero, [("gems", False, None if s == "none" else [s])], rules, ctx)
    except what_if.WhatIfError as e:
        return {"set": s, "reason": str(e)}
    same = sorted(new.gemIDs) == sorted(hero.gemIDs)
    return {"set": s, "gems": list(new.gemIDs), "blob": None if same else new.SerializeToString()}


def variant(kind, team, parts):
    """One row of the study. `parts`: {hero id: `single`}; the rest of the team stays as it is."""
    return {"kind": kind, "parts": parts,
            "team": (*team, tuple((h, p["blob"]) for h, p in parts.items() if p.get("blob") is not None)),
            "reason": next((p["reason"] for p in parts.values() if "reason" in p), None)}


def variants(team, singles):
    """(the rows of steps 2 and 3, [(set, heroes that lack it)] left out of step 3) in the fixed order; `singles`
    {hero: {set: `single`}}, heroes in team order, sets sorted, "none" last."""
    rows = [variant("hero", team, {h: p}) for h, sets in singles.items() for p in sets.values()]
    every = [*sorted({s for sets in singles.values() for s in sets if s != "none"}), "none"]
    skipped = []
    for s in every:
        lack = [h for h, sets in singles.items() if "reason" in sets.get(s, {"reason": ""})]
        if lack:
            skipped.append((s, lack))
        else:
            rows.append(variant("all", team, {h: sets[s] for h, sets in singles.items()}))
    return rows, skipped


def best_singles(rows, base):
    """{hero: `single`} of the set with the most damage per hero, where it is more than the base's."""
    best = {}
    for r in rows:
        if r["kind"] != "hero" or r["damage"] is None:
            continue
        (h, p), = r["parts"].items()
        if p["set"] == "none" or sum(r["damage"]) <= sum(base):
            continue
        rank = (sum(r["damage"]), -p["set"][0], -p["set"][1])
        if h not in best or rank > best[h][0]:
            best[h] = rank, p
    return {h: p for h, (_, p) in best.items()}


# ---- the team ----

def read_team(args, scorer_of, acc, pool, key, fields, lim, units, roster, owned, dirs, hired, boss_id):
    """(label, team, scorer): the one team of `--teams FILE` or of the newest own battle; `scorer_of(heroes)` starts the
    engine. ValueError, by name, for a team that cannot be played as it is."""
    if args.teams is not None:
        (heroes, squares, art), = modes.hunt_read_teams(args.teams, 1, roster, owned, [fields[1]["npc"]], hired)
        if squares is None:
            raise ValueError(f"--teams {args.teams}: the team has no squares")
        name, battle = str(args.teams), None
    else:
        battle = modes.dream_newest_battle(dirs, pool, key, acc["uid"])
        if battle is None:
            raise ValueError("no own Dream Realm battle in the folders: give --teams FILE")
        if len(battle[2].rounds) != 1:
            raise ValueError(f"the newest own battle has {len(battle[2].rounds)} rounds, Dream Realm plays 1")
        heroes = tuple(modes.recorded_team(battle[2], 0)[0])
        gone = sorted(set(heroes) & set(hired))
        if gone:
            raise ValueError(f"hero {gone[0]} of the newest own battle is a hired hero whose hire has expired: give "
                             "--teams FILE")
        name = f"the newest own battle ({modes.date_text(battle[0] // 1000)} UTC)"
    most = min(modes.hunt_max_heroes(fields[1]["limits"]) or modes.HUNT_TEAM_MAX, modes.HUNT_TEAM_MAX)
    if not 1 <= len(heroes) <= most or len(set(heroes)) != len(heroes):
        raise ValueError(f"the team is {list(heroes)}: 1 to {most} different heroes")
    for h in heroes:
        if h not in roster:
            raise ValueError(f"hero {h} is not in the account's roster")
        if not modes.allowed(h, lim, units):
            raise ValueError(f"hero {h} is not allowed by the team limits of BossID {boss_id}")
    scorer = scorer_of(heroes)
    if battle is None:
        return name, (heroes, squares, art), scorer
    teams, notes = modes.hunt_start(battle[2], scorer.templates, fields, roster, owned)
    return name + "".join(f"; {t} (repaired)" for _, t in notes), teams[1], scorer


# ---- the study ----

def out_path(args, boss_id, std, inputs):
    """`--out`, else a name with a short hash of the inputs: another team, login or seed list is another file."""
    if args.out:
        return Path(args.out)
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:8]
    folder = (modes.base_of(args.captures) or modes.work_dir()) / "studies"
    folder = folder / args.area if getattr(args, "area", None) else folder
    return folder / f"dream-realm-charms-{boss_id}-{std}-{args.date_value}-{digest}.json"


def check_free(path, inputs):
    """ValueError when `path` holds anything but a study of the same `inputs`."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except ValueError:
        old = None
    old = old.get("inputs") if isinstance(old, dict) else None
    if old != inputs:
        what = ("is no charm study" if not isinstance(old, dict) else
                "was made from other inputs (" + ", ".join(k for k in inputs if old.get(k) != inputs[k]) + ")")
        raise ValueError(f"{path} exists and {what}: it stays as it is, give another --out")


def play(scorer, pool, rows, seen):
    """Play the rows that need it, each different team once, and give every row its state and damage."""
    todo = list(dict.fromkeys(r["team"] for r in rows if r["reason"] is None and r["team"][3] and r["team"] not in seen))
    ahead = score_pool.attach(scorer, pool)
    if ahead:
        ahead([(0, t) for t in todo])
    for t in todo:
        seen[t] = scorer.score(1, t)
    for r in rows:
        r["damage"] = None
        if r["reason"] is not None:
            r["state"] = "rejected"
        elif not r["team"][3]:
            r["state"] = "current"
        else:
            r["damage"] = seen[r["team"]]
            r["state"] = "failed" if r["damage"] is None else "played"


def fresh_starts(args, scorer_of, state, team, base, best):
    """([equal?] per row of `best`, base equal?, battles, failures): the base and each row on a new engine start whose
    roster holds the change, in new processes with more than one worker."""
    equal, battles, failures = [], 0, 0
    for want, swap in [(base, ()), *((r["damage"], r["team"][3]) for r in best)]:
        scorer = scorer_of(team[0], (*state[:2], {**state[2], **dict(swap)}, *state[3:]))
        with score_pool.Pool(min(args.workers, len(scorer.seeds))) as pool:
            ahead = score_pool.attach(scorer, pool)
            if ahead:
                ahead([(0, (*team, ()))])
            equal.append(scorer.score(1, (*team, ())) == want)
        args.pool.losses += [(field, (*t[:3], swap), seed) for field, t, seed in pool.losses]
        battles, failures = battles + scorer.battles, failures + scorer.failures
    return equal[1:], equal[0], battles, failures


def sets_doc(row):
    """{hero id: "none" or [quality, series]} of a row."""
    return {str(h): "none" if p["set"] == "none" else list(p["set"]) for h, p in row["parts"].items()}


def lost_doc(pool, rows):
    """The battles lost twice, each with the first variant that plays it ("base": the team as it is)."""
    first = {}
    for r in rows:
        first.setdefault(r["team"], {"variant": r["kind"], "sets": sets_doc(r)})
    return [{**d, **(first[team] if team[3] else {"variant": "base", "sets": {}})}
            for d, (_, team, _) in zip(pool.lost_doc(), pool.losses)]


def percent(x):
    return "n/a" if x is None else f"{x:+.1%}"


def study(args, cfg, acc, pool, key, boss_id, std, lim, units, dirs, hired=(), out=print):
    """`dream-realm --search charms`: play the variants, print the tables, write the file. Exit 0, 1 when a fresh start
    differs, 130 on Ctrl-C (nothing written)."""
    from gamelab.paths import InsideRepoError, ensure_outside_repo
    from gamelab.sim import rng
    from tools import almanac, history
    try:
        state = modes.round_state(acc)
    except lineup.NoTemplate as e:
        modes.refuse(e)
    except ValueError as e:
        sys.exit(f"modes: no account template to build teams from: {e}")
    roster, owned = state[2], state[3]
    rule = modes.default_rule(cfg, boss_id, modes.DreamScorer.MODE)
    fields = modes.hunt_fields(cfg, boss_id)
    if len(fields) != 1:
        sys.exit(f"modes: BossID {boss_id} has {len(fields)} fields: the study plays one")
    seeds = list(args.seed) if args.seed else rng.battle_seeds(args.seeds or SEEDS)

    def scorer_of(heroes, st=state):
        return CharmScorer(st, cfg, boss_id, std, rule, list(heroes), seeds)
    try:
        name, team, scorer = read_team(args, scorer_of, acc, pool, key, fields, lim, units, roster, owned, dirs, hired,
                                       boss_id)
        out("what if: this team, and nothing changed but its charms; the variants are not what the account wears")
        out(f"team: {name}: heroes {list(team[0])}, squares {list(team[1])}, artifact {team[2]}")
        heroes = {h.tid: h for h in acc["user"].heroes if h.tid in team[0]}
        rules, ctx = what_if.load_rules(cfg, team[0]), what_if.account_context(acc["user"])
        groups = read_groups(cfg)
        panel = modes.newest_reply(dirs, "gem", "openPanel", pool, key, uid=acc["uid"])
        bag = {g.id for x in panel[0].heroGems for g in x.gems if g.amount > 0} if panel else set()
        inputs = {"boss": boss_id, "std_level": std, "attribute_rule": rule, "team": modes._team_json(team),
                  "seeds": seeds, "fresh": args.fresh, "engine_digest": history.engine_digest(),
                  "pack_hash": lineup.pack_hash(), "template_hash": lineup.template_hash(state[0]),
                  "login_ms": acc["user_ms"], "charm_panel_ms": panel[1] if panel else None}
        path = ensure_outside_repo(out_path(args, boss_id, std, inputs))
        check_free(path, inputs)
        out(f"charms owned: worn ones by the login of {modes.date_text(acc['user_ms'] // 1000)} UTC, " + (
            f"others by the charm panel of {modes.date_text(panel[1] // 1000)} UTC" if panel else
            "others not known (no charm panel in the folders): a set shown as craft may be owned already"))
        gems_worn = {g for h in heroes.values() for g in h.gemIDs}
        singles = {h: {s: single(heroes[h], s, rules, ctx)
                       for s in [*(what_if.gem_sets(h, rules.heroes[h]) if h in rules.heroes else ()), "none"]}
                   for h in team[0]}
        rows, skipped = variants(team, singles)
        distinct = len({r["team"] for r in rows if r["reason"] is None and r["team"][3]})
        out(f"plan: at most {(distinct + 2 + (1 + args.fresh if args.fresh else 0)) * len(seeds):,} battles over "
            f"{len(seeds)} seeds")
        base_team = (*team, ())
        base = scorer.score(1, base_team)
        if base is None:
            sys.exit("modes: the host fails on the team as it is: nothing to compare with")
        seen = {base_team: base}
        play(scorer, args.pool, rows, seen)
        last = [variant("best", team, best_singles(rows, base))]
        play(scorer, args.pool, last, seen)
        rows += last
        ranked = sorted((r for r in rows if r["state"] == "played"), key=lambda r: -sum(r["damage"]))
        first = {}
        for r in ranked:   # variants that share a team are one battle
            first.setdefault(r["team"], r)
        top = list(first.values())[:args.fresh]
        args.pool.close()   # its workers hold an engine each
        equal, base_equal, battles, failures = (fresh_starts(args, scorer_of, state, team, base, top) if args.fresh
                                                else ([], True, 0, 0))
    except (ValueError, InsideRepoError) as e:
        sys.exit(f"modes: {e}")
    except KeyboardInterrupt:
        print("dream-realm: interrupted: nothing written", file=sys.stderr)
        return 130

    total = sum(base)
    for r in rows:
        d = r["damage"]
        r["change"] = sum(d) / total - 1 if d and total else None
        r["better"] = sum(a > b for a, b in zip(d, base)) if d else None
        got = (dict.fromkeys(("forgeable", "afford", "cost", "now")) if r["reason"] is not None else
               availability([(h, p["gems"]) for h, p in r["parts"].items()], bag | gems_worn, rules, ctx, groups))
        r.update(got, **({"now": "worn"} if r["state"] == "current" else {}))
    singles_ = [r for r in rows if r["kind"] == "hero"]
    together = [r for r in rows if r["kind"] != "hero"]
    names = almanac.hero_names()

    def who(h):
        return f"{names.get(h, 'hero')} ({h})"

    def what(r):
        if r["kind"] == "best":
            return "best single sets"
        return label(next(iter(r["parts"].values()))["set"])

    def table(title, part, text=what, width=20):
        out(title)
        out(f"  {'charms':{width}} {'damage':>9} {'change':>8} {'better':>7}  {'now':9} cost (id:amount, ! = short)")
        for r in part:
            if r["state"] in ("rejected", "failed"):
                out(f"  {text(r):{width}} {r['state']}" + (f": {r['reason']}" if r["reason"] else ""))
                continue
            d = base if r["state"] == "current" else r["damage"]
            out(f"  {text(r):{width}} {sum(d) / len(d) / 1e9:>8,.2f}B "
                + (f"{'current':>8} {'':>7}" if r["state"] == "current" else
                   f"{percent(r['change']):>8} {r['better']:>3} of {len(base)}")
                + f"  {r['now']:9} {r['cost']}")

    def order(part):   # best first, what was not played last
        return sorted(part, key=lambda r: (r["damage"] is None and r["state"] != "current",
                                           -sum(r["damage"] or (base if r["state"] == "current" else ()))))
    out(f"base: {total / len(base) / 1e9:,.2f}B per seed over {len(base)} seeds")
    for h in team[0]:
        table(f"{who(h)}, wears {label(worn(heroes[h]))}", order([r for r in singles_ if h in r["parts"]]))
    table("all heroes at once", order(together))
    if skipped:
        out(f"  sets that one hero lacks, not played on all: {len(skipped)}")
    gains = [r for r in ranked if r["kind"] == "hero" and r["now"] in NOW and sum(r["damage"]) > total]
    if gains:
        table(f"to equip or craft first (single changes the account can make now, {min(TOP, len(gains))} of {len(gains)})",
              gains[:TOP], lambda r: f"{who(next(iter(r['parts'])))} {what(r)}", 30)
    else:
        out("to equip or craft first: no set the account can get now adds damage")

    def row_doc(r):
        return {"kind": r["kind"], "state": r["state"], "reason": r["reason"],
                "sets": sets_doc(r),
                "damage": None if r["damage"] is None else list(r["damage"]),
                "mean": None if r["damage"] is None else sum(r["damage"]) / len(r["damage"]),
                **{k: r[k] for k in ("change", "better", "forgeable", "afford", "cost", "now")}}
    doc = {"kind": "what-if", "what_if": "charms", "inputs": inputs,
           "base": {"damage": list(base), "mean": total / len(base)},
           "worn": {str(h): {"set": label(worn(heroes[h])), "gems": list(heroes[h].gemIDs)} for h in team[0]},
           "variants": [row_doc(r) for r in rows],
           "skipped": [{"set": label(s), "lacks": lack} for s, lack in skipped],
           "fresh": {"played": len(equal), "equal": sum(equal), "base_equal": base_equal},
           "lost_battles": lost_doc(args.pool, rows)}
    path = modes.hunt_write(path, doc)
    for d in doc["lost_battles"]:
        out(f"lost battle: {d['variant']} {d['sets'] or ''}, seed {d['seed']}")
    if not base_equal:
        out("the base differs on a fresh engine start: a swapped roster is not to be trusted")
    top_one, top_all = (next((r["change"] for r in ranked if (r["kind"] == "hero") == one), None) for one in (True, False))
    out(f"charms: {len(ranked)} variants played of {len(rows)}, {scorer.battles + battles:,} battles, host failures "
        f"{scorer.failures + failures}; fresh starts equal {sum(equal)} of {len(equal)}; best single: {percent(top_one)}; "
        f"all heroes: {percent(top_all)}; result: {path}")
    return args.pool.end(0 if base_equal and all(equal) else 1, out)
