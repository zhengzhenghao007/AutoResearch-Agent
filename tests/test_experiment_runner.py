import json
import subprocess
import pytest
from schemas.experiment_run import ExperimentSpec
from services import experiment_runner as runner


def test_only_registered_config():
    for args in ({"command":"anything"}, {"repeats":0}, {"repeats":True}, {"template":"custom"}):
        with pytest.raises(ValueError):
            ExperimentSpec(**args)


def test_real_replay_and_corruption(tmp_path):
    first = runner.execute(tmp_path, ExperimentSpec(repeats=1))
    assert first["status"] == "completed", first
    second = runner.replay(tmp_path, first["attempt_id"])
    assert second["status"] == "reproduced"
    assert second["parent"] == first["attempt_id"] != second["attempt_id"]
    assert len(second["pairs"]) == 5
    assert second["output_hash"] == first["output_hash"]
    original = tmp_path / first["attempt_id"] / "results.json"
    original.write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="integrity"):
        runner.replay(tmp_path, first["attempt_id"])
    assert (tmp_path / second["attempt_id"] / "results.json").stat().st_size > 100


def test_timeout_is_recorded(tmp_path, monkeypatch):
    def timeout(*args):
        raise subprocess.TimeoutExpired("worker", 1)
    monkeypatch.setattr(runner, "_worker", timeout)
    record = runner.execute(tmp_path, ExperimentSpec())
    assert record["status"] == "timeout"
    assert json.loads((tmp_path / record["attempt_id"] / "manifest.json").read_text())["status"] == "timeout"
    with pytest.raises(ValueError):
        runner.replay(tmp_path, "../bad")


def test_changed_inputs_do_not_launch(tmp_path, monkeypatch):
    prior = {"attempt_id":"a"*32, "inputs":{}}
    monkeypatch.setattr(runner, "_worker", lambda *args: pytest.fail("must not launch"))
    result = runner.execute(tmp_path, ExperimentSpec(), previous=prior)
    assert result["status"] == "inputs_changed"
    assert "packages" in result["inputs"]


def test_cancelled_and_invalid_output(tmp_path, monkeypatch):
    def cancel(*args):
        raise KeyboardInterrupt()
    monkeypatch.setattr(runner, "_worker", cancel)
    with pytest.raises(KeyboardInterrupt):
        runner.execute(tmp_path, ExperimentSpec())
    manifest, = tmp_path.glob("*/manifest.json")
    assert json.loads(manifest.read_text())["status"] == "cancelled"
    def malformed(folder, spec):
        (folder / "results.json").write_text("{}", encoding="utf8")
    monkeypatch.setattr(runner, "_worker", malformed)
    result = runner.execute(tmp_path, ExperimentSpec())
    assert result["status"] == "failed" and "output_hash" not in result


def test_input_diagnostics_are_scoped_and_do_not_expose_environment(tmp_path, monkeypatch):
    previous = dict(config={"seconds": 60}, packages={"private": "1", "deleted": "2"},
                    corpus="old", cases="old", code="old", python="3.11", platform="private-host")
    current = dict(config={"seconds": 90}, packages={"private": "2", "added": "3"},
                   corpus="new", cases="new", code="new", python="3.12", platform="new-host")
    monkeypatch.setattr(runner, "inputs", lambda spec: current)
    monkeypatch.setattr(runner, "_worker", lambda *args: pytest.fail("must not launch"))
    result = runner.execute(tmp_path, ExperimentSpec(), previous={"attempt_id":"a"*32, "inputs":previous})
    changes = result["diagnostics"]
    assert set(changes["inputs"]) == {"config","dependencies","corpus","cases","code","python","platform"}
    assert changes["settings"] == ["seconds"]
    assert changes["dependencies"] == {"added":1, "removed":1, "updated":1}
    assert "private" not in str(changes)


def test_mismatch_diagnostics_by_question_and_repeat(tmp_path, monkeypatch):
    from copy import deepcopy
    method = dict(ids=["one","two"], metrics={"lexical_facet_coverage":.5})
    row = dict(case_id="q", repeat=1, baseline=method, executor=deepcopy(method),
               executor_status="completed", lexical_delta=0)
    prior = [row, dict(deepcopy(row), repeat=2)]
    current = deepcopy(prior)
    current[1]["executor"]["ids"].reverse()
    current[1]["executor"]["metrics"]["lexical_facet_coverage"] = 1
    current[1]["lexical_delta"] = .5
    current[1]["executor_status"] = "incomplete"
    monkeypatch.setattr(runner, "inputs", lambda spec: {})
    monkeypatch.setattr(runner, "_worker", lambda folder, spec: (folder/"results.json").write_text("{}"))
    monkeypatch.setattr(runner, "normalize", lambda *args: current)
    previous = dict(attempt_id="a"*32, inputs={}, pairs=prior, output_hash=runner.digest(prior))
    result = runner.execute(tmp_path, ExperimentSpec(), previous=previous)
    assert result["status"] == "mismatch"
    change, = result["diagnostics"]["trials"]
    assert (change["case_id"], change["repeat"]) == ("q",2)
    assert change["executor"]["selection"] == "reordered"
    assert change["executor"]["coverage"] == [.5, 1]
    assert change["status"] == ["completed","incomplete"]
    assert "baseline" not in change
    assert json.loads((tmp_path/result["attempt_id"]/"manifest.json").read_bytes())["diagnostics"] == result["diagnostics"]


def test_output_diagnostics_distinguish_added_and_removed_evidence():
    from services.experiment_diagnostics import output_changes
    selection = dict(ids=["a","b"], metrics={})
    row = dict(case_id="q", repeat=1, baseline=selection, executor=selection,
               executor_status="completed", lexical_delta=0)
    other = dict(row, baseline=dict(selection, ids=["a","c","d"]))
    diff = output_changes([row], [other])
    assert diff["trials"][0]["baseline"] == {"selection":"changed","added":2,"removed":1}
    assert output_changes([row], [row]) == {"trials":[]}


def test_missing_dependency_does_not_modify_parent(tmp_path, monkeypatch):
    def worker(folder, spec):
        raise ModuleNotFoundError("fixture dependency unavailable")
    monkeypatch.setattr(runner, "_worker", worker)
    spec = ExperimentSpec()
    prior = dict(attempt_id="a"*32, status="completed", inputs=runner.inputs(spec))
    folder = tmp_path / prior["attempt_id"]
    folder.mkdir()
    original = json.dumps(prior)
    (folder / "manifest.json").write_text(original)
    result = runner.execute(tmp_path, spec, previous=prior)
    assert result["status"] == "failed" and "ModuleNotFoundError" in result["error"]
    assert (folder / "manifest.json").read_text() == original
    assert result["attempt_id"] != prior["attempt_id"]
