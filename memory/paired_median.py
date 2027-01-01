"""Median of signed within-sample improvements, not a difference of marginal medians."""
from fractions import Fraction
import json
from statistics import median
import sys


def compare(rows, direction, margin):
    if any(a is None or b is None for a, b in rows):
        return {"status": "unresolved", "reason": "Missing paired observations"}
    sign = 1 if direction == "higher" else -1
    gains = [sign * (Fraction(str(a)) - Fraction(str(b))) for a, b in rows]
    gain = median(gains)
    return dict(status="met" if gain >= Fraction(str(margin)) else "not_met", gain=str(gain))


if __name__ == "__main__":
    print(json.dumps(compare(**json.load(sys.stdin))))
