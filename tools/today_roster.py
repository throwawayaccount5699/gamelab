"""Since when the parts of an account that a battle reads are as they are now (OPT-75).

Why: a saved result was "from an older login" as soon as the account logged in again, although most logins change nothing that a
battle reads. `since` says for each such part since which login it is unchanged, `tools.today sheet` writes that into the sheet as
`roster`, and a result is of the newest login while its team's parts are older than it (`gamelab.web.today.current`).

What a battle reads (READ IN CODE `tools.lineup.refresh_account`, which builds the battle data of a player from a login): the sources of
`ACCOUNT_PARTS` and the heroes of the team. `label` digests them one by one:
- `common`: the seven player-wide sources but the artifact levels, each cut to what `refresh_account` copies;
- `heroes`: a digest of a hero's whole entry. That is more than a battle reads, so it can call a team old too often, never too seldom;
- `artifacts`: the level of each, the only thing of an artifact that is copied.
The other parts of a login do change between two logins without a change of any battle, so they are left out.
"""
import hashlib
import itertools
import json

from gamelab.web.today import current  # noqa: F401 - the rule itself; the page may not import from `tools`


def _avatars(user):
    """The current avatar set; None without its slot, and then the battle keeps the template's."""
    a = user.avatar
    slot = next((s for s in a.slotSets if s.slotID == a.curSlotID), None)
    return slot and [a.gender, *slot.avatars]


# part of `tools.lineup.ACCOUNT_PARTS` -> what `refresh_account` takes of the login; `fairies` is `label`'s `artifacts`
COMMON = {
    "uid": lambda u: [u.uid],
    "curAvatarSet": _avatars,
    "jobEquips": lambda u: u.jobEquips,
    "epJobEquips": lambda u: u.epEquip.jobEquips,
    "campTalents": lambda u: u.campTalent.campTalents,
    "campPets": lambda u: u.campPet.campPets,
    "magicTalents": lambda u: u.magicTalent.talents,
}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _plain(values):
    """Numbers as they are, messages as the hex of their bytes."""
    return None if values is None else [x.SerializeToString(deterministic=True).hex() if hasattr(x, "SerializeToString") else x for x in values]


def label(user):
    """{`common`: digest, `heroes`: {id: digest}, `artifacts`: {id: level}} of a login (`cs_common.Dn_User`), the ids as text."""
    return {"common": _digest({part: _plain(read(user)) for part, read in COMMON.items()}),
            "heroes": {str(h.tid): _digest(_plain([h])) for h in user.heroes},
            "artifacts": {str(f.tid): f.level for f in user.fairies}}


def _flat(lab):
    return {("common", ""): lab["common"], **{(part, i): v for part in ("heroes", "artifacts") for i, v in lab[part].items()}}


def since(logins):
    """The sheet's `roster` from the account's `logins` [(server time in ms, login)], oldest first: `since` has for `common`, each hero and
    each artifact of the newest login the time of the earliest login of the unbroken row, ending at the newest, in which it is the same.
    Of several logins with one time all must have it. `key` is the same as long as nothing changes. ValueError without a login or
    when they are out of order."""
    times = [ms for ms, _user in logins]
    if not times or times != sorted(times):
        raise ValueError("the logins are not in the order of their times" if times else "no login")
    newest = _flat(label(logins[-1][1]))
    out, going = dict.fromkeys(newest, times[-1]), set(newest)
    for ms, group in itertools.groupby(reversed(logins[:-1]), key=lambda x: x[0]):
        labels = [_flat(label(user)) for _ms, user in group]
        going = {k for k in going if all(lab.get(k) == newest[k] for lab in labels)}
        out.update(dict.fromkeys(going, ms))
    block = {"common": out["common", ""], **{part: {i: ms for (p, i), ms in out.items() if p == part} for part in ("heroes", "artifacts")}}
    return {"key": _digest([label(logins[-1][1]), block]), "since": block}
