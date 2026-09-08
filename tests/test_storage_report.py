import json

from evidence_council.demo import DemoAdapter
from evidence_council.report import synthesize
from evidence_council.storage import new_run, write_json


def test_agreement_without_evidence_is_unverified(tmp_path):
    a = DemoAdapter("A").analyze("", "independent")
    a.claims[0].evidence = []
    review = DemoAdapter("B").analyze("", "cross-1")
    rows = synthesize(tmp_path, {"A": a}, {"B": review.reviews})
    assert rows[0]["category"] == "unverified"


def test_run_paths_unique_and_atomic_json(tmp_path):
    one = new_run(tmp_path, tmp_path / "output")
    two = new_run(tmp_path, tmp_path / "output")
    assert one != two
    write_json(one / "run.json", {"status": "running"})
    write_json(one / "run.json", {"status": "completed"})
    assert json.loads((one / "run.json").read_text())["status"] == "completed"
    assert not (one / "run.json.tmp").exists()
