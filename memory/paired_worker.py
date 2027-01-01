"""Fixed standard-library worker. Reads numeric pairs only."""
import json
import sys
from fractions import Fraction


def compare(rows, direction, margin):
    if any(a is None or b is None for a, b in rows):
        return {"status": "unresolved", "reason": "Missing paired observations"}
    proposed, baseline = [sum(Fraction(str(x)) for x in col) / len(rows) for col in zip(*rows)]
    gain = proposed - baseline if direction == "higher" else baseline - proposed
    return dict(status="met" if gain >= Fraction(str(margin)) else "not_met",
                proposed_mean=str(proposed), baseline_mean=str(baseline), gain=str(gain))


if __name__ == "__main__":
    print(json.dumps(compare(**json.load(sys.stdin))))
