import pytest

from evaluation.verify_evidence_diff import _equal, verify


@pytest.mark.parametrize("data", [
    b'{"original": "../other", "replay": "other"}',
    b'{"original": "a", "original": "b"}',
    b'{"value":NaN}',
    b'[]',
    b'not-json',
])
def test_invalid_export_is_rejected_without_following_paths(tmp_path, data):
    path = tmp_path / "report.json"
    path.write_bytes(data)
    result = verify(path, tmp_path)
    assert result["status"] == "invalid"
    assert len(result["errors"]) == 1
    assert result["errors"][0].startswith("diff.json:")


def test_browser_number_serialization_preserves_types():
    assert _equal({"coverage": [1, 0]}, {"coverage": [1.0, 0.0]})
    assert not _equal({"repeat": True}, {"repeat": 1})
    assert not _equal({"coverage": 0.5}, {"coverage": 0.51})
