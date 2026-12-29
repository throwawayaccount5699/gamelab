"""The review batches of the client's requests, and what each batch has read so far (OPT-77).

Why: six reviews run at the same time, and a shared table would put every one of them in conflict with the others. So
each batch is a module of this package, `gamelab/client/readings/<batch>.py`, that only its own review edits:

- `ROWS`: `screens.Row`s that replace the row of `screens.ROWS` with the same key, or add one. A row here may be for a
  request without a read verb in its name.
- `SOURCES`: where the client takes the argument of a row from (`Source`).

A batch whose module does not exist yet has read nothing. `BATCHES` says which modules of `cs.Up` a batch reads; `account`
takes every module no other batch names, so a module that a new pack adds is always in exactly one. The split is by
feature, to keep a review inside code that belongs together; it says nothing about what a request does.

**What `expand(ctx)` may read** (the contract with the session that runs the sources):

- `ctx.login`: the `conn.Dn_Login` message; `ctx.uid`: the player's uid; `ctx.now`: the server's time in seconds.
- `ctx.svr`: the id of the game server, which the sdk login gave.
- `ctx.table(name)`: a config table as nested dicts with the keys Lua has (an array has the keys 1, 2, ...).
- `ctx.schedules(name)`: the `Schedule` rows of `enumx.ScheduleType_<name>` that are open now, as such dicts.
- `ctx.enum(name)`: {value name: number}; `ctx.replies(key)`: this run's replies to that row, each the action's own message.
- `ctx.asked(key)`: the same replies, each as (the `Args` that asked for it, the message).

A source that needs its own row (the next page of a list) is asked again after each answer until it gives no more.

It returns every argument set, also more than `limit`: the session asks the first `limit` and counts the rest. A `limit` of 0
says that nothing on this side holds the argument, with the reason in `evidence`.
"""
import importlib
import importlib.util
from typing import Callable, NamedTuple

from gamelab.client import screens

REST = "account"
BATCHES = {
    "boards": ("rank", "share_lineup", "social", "btrecord", "friend", "msgBoard", "hero_vote", "zoneGroup", "chat",
               "firstPass"),
    "guild": ("guild", "guildBoss", "guildOrder", "guildVs", "guildExchange", "guildWar", "guildWarSignup",
              "guildHuntRally", "guildVault", "guildVote", "guildCoopBoss", "graid", "magicTalentTower"),
    "pvp": ("localArena", "wzArena", "idleArena", "gridArena", "academyWorld", "academyCup", "championship", "tournament",
            "duel", "sparring", "fightPit", "teamBattle", "draft", "bvb", "cardGame", "deck", "puzzle_match", "squad"),
    "pve": ("stage", "tower", "idolTower", "towerRaid", "abyss", "megaBoss", "bossRace", "bossRush", "dreamBoss",
            "disaster", "harvestGod", "vacuityBoss", "crisisIncident", "gymChallenge", "eliteChallenge", "heroTrial",
            "customTrial", "maze", "dungeon", "hunt", "hraid", "lraid", "araid", "land", "playLab", "miniStory",
            "iceBlock", "impulse"),
    "home": ("homestead", "homesteadDarkInvasion", "homesteadSocial", "homesteadTemplate", "homesteadOrder",
             "homesteadEnvelope", "hsMidAutumn", "mine", "fish", "springFish", "springBusiness", "fishMarket",
             "oceanTrade", "tycoon", "galaxyFestival", "puzzle", "musicPlayer", "catchMatch", "gachapon", "wishHub",
             "exchange", "returnInvitation", "dailyLogin", "progressionBar", "seasonBook", "battlePass"),
    REST: (),
}
SOURCE_KINDS = ("config", "enum", "login", "reply")


class Args(NamedTuple):
    """One argument set of a source."""
    args: tuple
    gate: tuple = ()     # on top of the row's gate
    label: str = ""      # what a person reads; it holds no player's id
    prime: str = ""      # Lua run before the sender is called, when the sender reads this argument from a field (Row.prime)


class Source(NamedTuple):
    key: tuple           # the (module, action) of the row it feeds
    name: str            # unique among the sources of that row
    kind: str            # one of SOURCE_KINDS
    evidence: str        # the table and column, the login field or the reply field, and where the client reads it
    limit: int           # the most argument sets it gives; 0: nothing on this side holds the argument
    ttl_h: float | None  # hours an answer stays fresh; 0 asks every run, None never asks again
    expand: Callable     # (ctx) -> [Args]
    needs: tuple = ()    # keys of the rows whose replies it reads
    prime: str = ""      # Lua that sets stand-in fields so that the sender can be called


class ReadingsError(Exception):
    """The batches or their modules contradict each other: the message says how."""


def batch_table(batches=BATCHES):
    """{module: batch} of the modules that a batch names."""
    out = {}
    for name, modules in batches.items():
        for m in modules:
            if m in out:
                raise ReadingsError(f"module {m} is in two batches: {out[m]} and {name}")
            out[m] = name
    return out


def batch_of(module, table):
    return table.get(module, REST)


def load():
    """{batch: its module} of the batches that have one."""
    names = {b: f"{__name__}.{b}" for b in BATCHES}
    return {b: importlib.import_module(n) for b, n in names.items() if importlib.util.find_spec(n)}


def _collect(modules, field, key_of):
    """{key: entry} over the batch modules; each entry must be of a module of its own batch, and given once."""
    table, out = batch_table(), {}
    for batch, module in modules.items():
        for entry in getattr(module, field, ()):
            key, owner = key_of(entry), batch_of(entry.key[0], table)
            if owner != batch:
                raise ReadingsError(f"{field} of {batch}: {'.'.join(entry.key)} belongs to batch {owner}")
            if key in out:
                raise ReadingsError(f"{field}: {'.'.join(key)} is given twice")
            out[key] = entry
    return out


def rows(modules=None):
    """(rows, keys read in a batch): `screens.ROWS` with the rows of every batch module laid over them by key."""
    read = _collect(load() if modules is None else modules, "ROWS", lambda r: r.key)
    return tuple(r for r in screens.ROWS if r.key not in read) + tuple(read.values()), frozenset(read)


def sources(modules=None):
    """Every source of the batch modules, in their order."""
    found = tuple(_collect(load() if modules is None else modules, "SOURCES", lambda s: (*s.key, s.name)).values())
    for s in found:
        if s.kind not in SOURCE_KINDS:
            raise ReadingsError(f"source {'.'.join(s.key)}.{s.name}: kind {s.kind!r}")
    return found
