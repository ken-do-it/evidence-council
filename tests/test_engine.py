import json

from evidence_council.demo import DemoAdapter
from evidence_council.engine import execute
from evidence_council.models import Analysis, Review


def setup(tmp_path):
    repo, run = tmp_path / "repo", tmp_path / "run"
    repo.mkdir()
    run.mkdir()
    (repo / "app.py").write_text("def authenticate(password):\n    return True\n", encoding="utf-8")
    return repo, run


def test_complete_flow_and_no_new_evidence(tmp_path):
    repo, run = setup(tmp_path)
    before = (repo / "app.py").read_bytes()
    result = execute(repo, "review", run, {p: DemoAdapter(p) for p in "AB"}, demo=True)
    assert result["status"] == "completed"
    assert result["rounds_completed"] == 2
    assert result["stop_reason"] == "no_new_evidence"
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    assert {f["category"] for f in report["findings"]} == {"disagreement", "citation_backed_agreement"}
    assert (repo / "app.py").read_bytes() == before
    assert "DEMO" in (run / "report.md").read_text(encoding="utf-8")
    metadata = json.loads((run / "run.json").read_text(encoding="utf-8"))
    assert metadata["requested_models"] == {"A": None, "B": None}
    assert "A=CLI 기본값" in (run / "report.md").read_text(encoding="utf-8")


class Broken(DemoAdapter):
    def analyze(self, prompt, stage):
        raise RuntimeError("simulated failure")


def test_partial_failure_preserves_survivor(tmp_path):
    repo, run = setup(tmp_path)
    result = execute(repo, "review", run, {"A": DemoAdapter("A"), "B": Broken("B")})
    assert result["status"] == "partial"
    assert result["rounds_completed"] == 0
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    assert report["findings"][0]["category"] == "minority_or_unresolved"


def test_both_fail(tmp_path):
    repo, run = setup(tmp_path)
    assert execute(repo, "review", run, {p: Broken(p) for p in "AB"})["status"] == "failed"


def test_hallucinated_review_id_rejected(tmp_path):
    class Wrong(DemoAdapter):
        def analyze(self, prompt, stage):
            if stage != "independent":
                return Analysis(
                    summary="",
                    claims=[],
                    reviews=[Review(claim_id="Z:fake", verdict="agree", reason="fake", evidence=[])],
                )
            return super().analyze(prompt, stage)

    repo, run = setup(tmp_path)
    result = execute(repo, "review", run, {"A": Wrong("A"), "B": DemoAdapter("B")})
    assert result["status"] == "partial"
    assert result["stop_reason"] == "provider_failure"


def test_cancellation_writes_report(tmp_path):
    class Cancelled(DemoAdapter):
        def analyze(self, prompt, stage):
            raise KeyboardInterrupt

    repo, run = setup(tmp_path)
    result = execute(repo, "review", run, {"A": Cancelled("A"), "B": DemoAdapter("B")})
    assert result["status"] == "cancelled"
    assert (run / "report.md").exists()


def test_initial_prompts_do_not_include_peer_claims(tmp_path):
    seen = []

    class Recording(DemoAdapter):
        def analyze(self, prompt, stage):
            seen.append((stage, prompt))
            return super().analyze(prompt, stage)

    repo, run = setup(tmp_path)
    execute(repo, "question", run, {p: Recording(p) for p in "AB"}, rounds=1)
    assert len(seen) == 4
    for stage, prompt in seen[:2]:
        assert stage == "independent"
        assert "Peer claims" not in prompt
    assert "A:C1" in seen[3][1]
