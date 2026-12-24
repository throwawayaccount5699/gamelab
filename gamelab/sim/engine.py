"""Deterministic battle loop: the same input and seed always give the same event log and digest.

The loop is fixed; the rules are pluggable (a `Rules` object). PlaceholderRules is NOT the game's rules. It exists
so the loop, the determinism guarantees and the tools can be built and tested before the real formulas are found.
Real rules go in their own module, and each formula gets a row in the contract table in docs/sim/rules.md saying
how it was confirmed (read in the Lua/IL2CPP code, and matched against recorded battles).

Determinism rules (enforced here, keep them):
- no wall clock, no `random` module, no iteration over sets or unordered dicts; every random draw comes from the
  battle's `rng`;
- ties are broken by a stable key (side, then unit id) so the order does not depend on input order;
- the digest is sha256 over canonical JSON of the event log, so two runs can be compared by one value.
"""
import hashlib
import json
from dataclasses import asdict, dataclass, field


@dataclass
class Unit:
    uid: int
    side: int  # 0 = attacker, 1 = defender
    hp: int
    atk: int
    defense: int
    spd: int
    extra: dict = field(default_factory=dict)  # stats the real rules need (crit, element, skills...)

    @property
    def alive(self):
        return self.hp > 0


@dataclass
class Event:
    turn: int
    actor: int
    target: int
    kind: str
    value: int


@dataclass
class Result:
    winner: int  # side, or -1 for a draw / turn limit
    turns: int
    events: list
    digest: str


class Rules:
    """Interface for a ruleset. Every random draw goes through `rng`."""

    def turn_order(self, units, rng):
        raise NotImplementedError

    def choose_target(self, actor, units, rng):
        raise NotImplementedError

    def act(self, actor, target, rng):
        """Return a list of (kind, target uid, value) effects; the engine applies 'damage' and 'heal'."""
        raise NotImplementedError


class PlaceholderRules(Rules):
    """PLACEHOLDER: not the game's rules. Speed order, lowest-hp target, damage = max(1, atk - def) +/- 10 %."""

    def turn_order(self, units, rng):
        return sorted((u for u in units if u.alive), key=lambda u: (-u.spd, u.side, u.uid))

    def choose_target(self, actor, units, rng):
        foes = [u for u in units if u.alive and u.side != actor.side]
        return min(foes, key=lambda u: (u.hp, u.uid)) if foes else None

    def act(self, actor, target, rng):
        base = max(1, actor.atk - target.defense)
        spread = rng.range_int(90, 111)  # percent
        return [("damage", target.uid, max(1, base * spread // 100))]


def digest_of(events):
    canon = json.dumps([asdict(e) for e in events], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def run_battle(units, rng, rules, max_turns=100):
    units = sorted(units, key=lambda u: (u.side, u.uid))
    by_id = {u.uid: u for u in units}
    if len(by_id) != len(units):
        raise ValueError("unit ids must be unique")
    events = []
    winner, turn = -1, 0
    for turn in range(1, max_turns + 1):
        for actor in rules.turn_order(units, rng):
            if not actor.alive:
                continue
            target = rules.choose_target(actor, units, rng)
            if target is None:
                break
            for kind, tid, value in rules.act(actor, target, rng):
                t = by_id[tid]
                if kind == "damage":
                    t.hp = max(0, t.hp - value)
                elif kind == "heal":
                    t.hp += value
                events.append(Event(turn, actor.uid, tid, kind, value))
                if not t.alive:
                    events.append(Event(turn, actor.uid, tid, "defeat", 0))
        sides = {u.side for u in units if u.alive}
        if len(sides) <= 1:
            winner = sides.pop() if sides else -1
            break
    return Result(winner, turn, events, digest_of(events))


def units_from_json(items):
    known = {"uid", "side", "hp", "atk", "defense", "spd"}
    return [Unit(**{k: v for k, v in d.items() if k in known}, extra={k: v for k, v in d.items() if k not in known})
            for d in items]
