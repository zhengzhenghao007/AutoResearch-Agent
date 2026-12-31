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
