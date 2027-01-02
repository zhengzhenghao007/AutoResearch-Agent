import json

import pytest

from tools.annotation_preflight import compare
from tools.pilot_summary import summary, timings


def test_partial_review_and_deferred_time(tmp_path):
    template = {"reviewer": None, "cases": [{"relevant": dict.fromkeys("abcd")}]}
    templates = dict(papers=template, evidence=template)

    def pair(left, right):
        return [dict(reviewer=name, cases=[dict(relevant=dict(zip("abcd", votes)))])
                for name, votes in (("private-a", left), ("private-b", right))]

    copies = dict(papers=pair([True, False, None, True], [True, True, False, None]),
                  evidence=pair([None]*4, [None]*4))
    report = {k: compare(template, sheets) for k, sheets in copies.items()}
    report["counts"] = {"questions": 1}
    events = [dict(sheet="paper-labels.json", question=1, item="a", note="private", choice=c, seconds=t)
              for c, t in (("?", 1.25), ("y", 2))]
    empty = timings(tmp_path, templates)
    (tmp_path / "notes.jsonl").write_text("\n".join(map(json.dumps, events)))
    result = summary(report, copies, [timings(tmp_path, templates), empty])
    assert "private" not in json.dumps(result)
    row = result["questions"][0]
    assert not row["ready_for_adjudication"]
    assert row["evidence"]["disagreement_rate"] is None
    assert row["papers"]["disagreement_rate"] == .5
    a, b = row["papers"]["reviewers"]
    assert a == dict(completed=3, timed_completed=1, deferred_events=1, recorded_seconds=3.25)
    assert b["recorded_seconds"] is None
    copies["papers"] = copies["evidence"] = pair([False]*4, [False]*4)
    for kind in copies:
        report[kind] = compare(template, copies[kind])
    complete = summary(report, copies, [empty, empty])["questions"][0]
    assert complete["ready_for_adjudication"] and complete["papers"]["disagreement_rate"] == 0


@pytest.mark.parametrize("change", [dict(seconds=-1), dict(seconds=True), dict(seconds=float("nan")),
                                    dict(question=0), dict(item="unknown"), dict(choice="q")])
def test_reject_invalid_log(tmp_path, change):
    event = dict(sheet="paper-labels.json", question=1, item="a", choice="n", seconds=2)
    (tmp_path / "notes.jsonl").write_text(json.dumps(event | change))
    with pytest.raises(ValueError, match="line 1"):
        timings(tmp_path, {"papers": {"cases": [{"relevant": {"a": None}}]}})
