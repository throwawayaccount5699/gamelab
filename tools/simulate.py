"""Run one battle from a JSON description and print the result.

    python -m tools.simulate battle.json [--rng dotnet|unity] [--rules placeholder] [--events]

battle.json:
    {"seed": 12345, "max_turns": 100,
     "units": [{"uid": 1, "side": 0, "hp": 100, "atk": 30, "defense": 10, "spd": 12}, ...]}

Real battles (built from captures) belong in the work folder. Hand-made examples may go in tests/fixtures/.
To validate against the game, compare winner/turns/events with the recorded result (docs/sim/rules.md).
"""
import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.sim.engine import PlaceholderRules, run_battle, units_from_json  # noqa: E402
from gamelab.sim.rng import CANDIDATES  # noqa: E402

RULES = {"placeholder": PlaceholderRules}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("battle")
    ap.add_argument("--rng", choices=sorted(CANDIDATES), default="dotnet")
    ap.add_argument("--rules", choices=sorted(RULES), default="placeholder")
    ap.add_argument("--events", action="store_true", help="print the full event log")
    args = ap.parse_args(argv)
    spec = json.loads(Path(args.battle).read_text(encoding="utf-8"))
    result = run_battle(units_from_json(spec["units"]), CANDIDATES[args.rng](spec.get("seed", 0)),
                        RULES[args.rules](), spec.get("max_turns", 100))
    out = {"winner": result.winner, "turns": result.turns, "events": len(result.events), "digest": result.digest}
    if args.events:
        out["log"] = [asdict(e) for e in result.events]
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
