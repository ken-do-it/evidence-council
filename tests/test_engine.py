import json

import pytest
from pydantic import ValidationError

from evidence_council.config import resolve_scope
from evidence_council.demo import DemoAdapter
from evidence_council.engine import RULES, execute, independent_prompt, peer_prompt
from evidence_council.models import Analysis, Rebuttal, Review


def setup(tmp_path):
    repo, run = tmp_path / "repo", tmp_path / "run"
    repo.mkdir()
    run.mkdir()
    (repo / "app.py").write_text("def authenticate(password):\n    return True\n", encoding="utf-8")
    return repo, run


def test_analysis_rejects_more_than_prompt_claim_limit():
    claim = DemoAdapter("A").analyze("", "independent").claims[0]
    with pytest.raises(ValidationError):
        Analysis(summary="", claims=[claim.model_copy(update={"id": f"C{i}"}) for i in range(16)], reviews=[])


def test_complete_flow_and_no_new_evidence(tmp_path):
    repo, run = setup(tmp_path)
    before = (repo / "app.py").read_bytes()
    result = execute(repo, "review", run, {p: DemoAdapter(p) for p in "AB"}, demo=True)
    assert result["status"] == "completed"
    assert result["rounds_completed"] == 2
    assert result["stop_reason"] == "no_new_evidence"
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    # The peer disagreed with B:C2 and its author conceded, so it is withdrawn, not a live dispute.
    assert {f["category"] for f in report["findings"]} == {"withdrawn", "citation_backed_agreement"}
    withdrawn = next(f for f in report["findings"] if f["category"] == "withdrawn")
    assert withdrawn["rebuttal"]["stance"] == "concede"
    assert (run / "rebuttal-1-B.json").is_file()
    assert not (run / "rebuttal-1-A.json").exists()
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
    # 2 independent + 2 cross + 1 rebuttal; only B was challenged in the fixture.
    assert [stage for stage, _ in seen] == [
        "independent",
        "independent",
        "cross-1",
        "cross-1",
        "rebuttal-1",
    ]
    for stage, prompt in seen[:2]:
        assert stage == "independent"
        assert "Peer claims" not in prompt
        assert "Peer objections" not in prompt
    assert "A:C1" in seen[3][1]
    assert "Peer objections to your claims" in seen[4][1]
    assert "B:C2" in seen[4][1]


def test_rules_state_the_summary_limit():
    # A model that dumps prose into summary loops on schema rejection until the timeout.
    assert "under 4000 characters" in RULES
    assert "belongs in claims" in RULES


def test_scope_reaches_both_prompt_stages(tmp_path):
    seen = []

    class Recording(DemoAdapter):
        def analyze(self, prompt, stage):
            seen.append(prompt)
            return super().analyze(prompt, stage)

    repo, run = setup(tmp_path)
    result = execute(repo, "question", run, {p: Recording(p) for p in "AB"}, rounds=1, scope=["app.py"])
    assert result["scope"] == ["app.py"]
    assert len(seen) == 5
    for prompt in seen:
        assert "Scope: analyze only these repository-relative paths: app.py" in prompt
    report = (run / "report.md").read_text(encoding="utf-8")
    assert "검토 범위: app.py" in report


def test_without_scope_prompts_and_report_stay_unrestricted(tmp_path):
    repo, run = setup(tmp_path)
    result = execute(repo, "question", run, {p: DemoAdapter(p) for p in "AB"}, rounds=1)
    assert result["scope"] == []
    assert "Scope:" not in independent_prompt("q", "A")
    assert "검토 범위: 저장소 전체" in (run / "report.md").read_text(encoding="utf-8")


def test_peer_prompt_keeps_scope_and_peer_ids(tmp_path):
    analysis = DemoAdapter("A").analyze("", "independent")
    prompt = peer_prompt("q", "A", analysis.claims, ["src", "tests"])
    assert "Scope: analyze only these repository-relative paths: src, tests" in prompt
    assert "A:C1" in prompt


def test_resolve_scope_normalises_and_deduplicates(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    assert resolve_scope(tmp_path, ["src", "./src", "src/app.py"]) == ["src", "src/app.py"]
    assert resolve_scope(tmp_path, None) == []


@pytest.mark.parametrize(
    "entry, reason",
    [
        ("../outside", "벗어납니다"),
        ("missing", "찾을 수 없습니다"),
        ("   ", "비어 있습니다"),
    ],
)
def test_resolve_scope_rejects_unusable_paths(tmp_path, entry, reason):
    (tmp_path / "src").mkdir()
    with pytest.raises(ValueError, match=reason):
        resolve_scope(tmp_path, [entry])


def test_resolve_scope_rejects_absolute_paths(tmp_path):
    (tmp_path / "src").mkdir()
    with pytest.raises(ValueError, match="상대 경로"):
        resolve_scope(tmp_path, [str(tmp_path / "src")])


def test_rebuttal_is_skipped_when_the_peer_agrees(tmp_path):
    class Agreeing(DemoAdapter):
        def analyze(self, prompt, stage):
            result = super().analyze(prompt, stage)
            if stage.startswith("cross"):
                agreed = [r.model_copy(update={"verdict": "agree"}) for r in result.reviews]
                return result.model_copy(update={"reviews": agreed})
            return result

    repo, run = setup(tmp_path)
    seen = []

    class Recording(Agreeing):
        def analyze(self, prompt, stage):
            seen.append(stage)
            return super().analyze(prompt, stage)

    execute(repo, "question", run, {p: Recording(p) for p in "AB"}, rounds=1)
    assert not [stage for stage in seen if stage.startswith("rebuttal")]
    assert not list(run.glob("rebuttal-*.json"))


def test_no_rebuttal_flag_stops_the_stage(tmp_path):
    repo, run = setup(tmp_path)
    seen = []

    class Recording(DemoAdapter):
        def analyze(self, prompt, stage):
            seen.append(stage)
            return super().analyze(prompt, stage)

    result = execute(repo, "question", run, {p: Recording(p) for p in "AB"}, rounds=1, rebuttal=False)
    assert result["rebuttal"] is False
    assert not [stage for stage in seen if stage.startswith("rebuttal")]
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    # Without an answer the disputed claim stays a live disagreement.
    assert {f["category"] for f in report["findings"]} == {
        "disagreement",
        "citation_backed_agreement",
    }


def test_rebuttal_that_invents_ids_is_rejected(tmp_path):
    class Wrong(DemoAdapter):
        def analyze(self, prompt, stage):
            if stage.startswith("rebuttal"):
                return Analysis(
                    summary="",
                    claims=[],
                    reviews=[],
                    rebuttals=[Rebuttal(claim_id="Z:fake", stance="hold", reason="fake", evidence=[])],
                )
            return super().analyze(prompt, stage)

    repo, run = setup(tmp_path)
    result = execute(repo, "question", run, {"A": DemoAdapter("A"), "B": Wrong("B")}, rounds=1)
    assert result["status"] == "partial"
    assert any("rebuttal-1" in error for error in result["errors"])
    # The failed answer must not silently withdraw or confirm the disputed claim.
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    assert {f["category"] for f in report["findings"]} == {
        "disagreement",
        "citation_backed_agreement",
    }


def test_hold_stance_keeps_the_disagreement_visible(tmp_path):
    class Holding(DemoAdapter):
        def analyze(self, prompt, stage):
            result = super().analyze(prompt, stage)
            if stage.startswith("rebuttal"):
                held = [r.model_copy(update={"stance": "hold"}) for r in result.rebuttals]
                return result.model_copy(update={"rebuttals": held})
            return result

    repo, run = setup(tmp_path)
    execute(repo, "question", run, {p: Holding(p) for p in "AB"}, rounds=1)
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    disputed = next(f for f in report["findings"] if f["id"] == "B:C2")
    assert disputed["category"] == "disagreement"
    assert disputed["rebuttal"]["stance"] == "hold"
    assert "작성자 재반박 (유지)" in (run / "report.md").read_text(encoding="utf-8")


def test_transcript_shows_the_rebuttal_stage(tmp_path):
    repo, run = setup(tmp_path)
    execute(repo, "question", run, {p: DemoAdapter(p) for p in "AB"}, rounds=1)
    transcript = (run / "conversation.md").read_text(encoding="utf-8")
    assert "재반박 1회차" in transcript
    assert "재반박 철회 — B:C2" in transcript


def test_referencing_ids_reject_malformed_values():
    from evidence_council.models import Answer, UserRuling

    for cls, kwargs in [
        (Review, {"verdict": "agree", "reason": "r", "evidence": []}),
        (Rebuttal, {"stance": "hold", "reason": "r", "evidence": []}),
        (Answer, {"response": "r", "evidence": []}),
        (UserRuling, {"ruling": "accept", "note": "", "decided_at": "2026-01-01"}),
    ]:
        cls(claim_id="A:C1", **kwargs)
        for bad in ("C1", "A:", ":C1", "A:C 1", "A" * 9 + ":C1"):
            with pytest.raises(ValidationError):
                cls(claim_id=bad, **kwargs)


def test_second_round_prompt_carries_prior_rebuttals(tmp_path):
    seen = []

    class Recording(DemoAdapter):
        def analyze(self, prompt, stage):
            seen.append((stage, prompt))
            return super().analyze(prompt, stage)

    repo, run = setup(tmp_path)
    execute(repo, "question", run, {p: Recording(p) for p in "AB"}, rounds=2)
    second = [prompt for stage, prompt in seen if stage == "cross-2"]
    assert second, "2라운드 교차 검토가 실행되지 않았습니다."
    for prompt in second:
        assert '"rebuttals"' in prompt
        assert "concede" in prompt


def test_latest_round_does_not_reuse_an_older_rebuttal(tmp_path):
    class LaterAgreement(DemoAdapter):
        def analyze(self, prompt, stage):
            result = super().analyze(prompt, stage)
            if self.participant == "A" and stage == "cross-2":
                result.reviews[0].verdict = "agree"
            return result

    repo, run = setup(tmp_path)
    execute(repo, "question", run, {p: LaterAgreement(p) for p in "AB"}, rounds=2)
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    finding = next(item for item in report["findings"] if item["id"] == "B:C2")
    assert finding["review"]["verdict"] == "agree"
    assert finding["rebuttal"] is None


def test_round_history_preserves_every_round(tmp_path):
    repo, run = setup(tmp_path)
    result = execute(repo, "question", run, {p: DemoAdapter(p) for p in "AB"}, rounds=2)
    rounds = result["rounds"]
    assert [r["round"] for r in rounds] == [1, 2]
    # The earlier disagreement stays readable even after later rounds are merged.
    assert any(v["verdict"] == "disagree" for v in rounds[0]["reviews"]["A"])
    assert rounds[0]["rebuttals"]["B"]


def test_unanswered_objection_is_not_a_finished_round(tmp_path):
    class Silent(DemoAdapter):
        def analyze(self, prompt, stage):
            if stage.startswith("rebuttal"):
                raise RuntimeError("재반박 실패")
            return super().analyze(prompt, stage)

    repo, run = setup(tmp_path)
    result = execute(repo, "question", run, {"A": DemoAdapter("A"), "B": Silent("B")}, rounds=1)
    assert result["stop_reason"] == "rebuttal_incomplete"
    assert result["status"] == "partial"


def test_no_rebuttal_run_is_not_marked_incomplete(tmp_path):
    repo, run = setup(tmp_path)
    result = execute(repo, "question", run, {p: DemoAdapter(p) for p in "AB"}, rounds=1, rebuttal=False)
    assert result["stop_reason"] != "rebuttal_incomplete"


def test_stage_states_are_recorded_explicitly(tmp_path):
    """The dashboard reads these directly instead of guessing progress from file names."""
    repo, run = setup(tmp_path)
    result = execute(repo, "question", run, {p: DemoAdapter(p) for p in "AB"}, rounds=1)
    states = {s["stage"]: s["state"] for s in result["stage_states"]}
    assert states["independent-A"] == "completed"
    assert states["independent-B"] == "completed"
    assert states["cross-1-A"] == "completed"
    assert states["rebuttal-1-B"] == "completed"
    assert all(s["updated_at"] for s in result["stage_states"])
    saved = json.loads((run / "run.json").read_text(encoding="utf-8"))
    assert saved["stage_states"] == result["stage_states"]


def test_a_failed_stage_is_marked_failed_not_missing(tmp_path):
    repo, run = setup(tmp_path)
    result = execute(repo, "question", run, {"A": DemoAdapter("A"), "B": Broken("B")}, rounds=1)
    states = {s["stage"]: s["state"] for s in result["stage_states"]}
    assert states["independent-A"] == "completed"
    assert states["independent-B"] == "failed"


def test_partial_later_round_does_not_mix_reviews(tmp_path):
    repo, run = setup(tmp_path)

    class LaterFailure(DemoAdapter):
        def analyze(self, prompt, stage):
            if stage == "cross-2" and self.participant == "B":
                raise RuntimeError("provider unavailable")
            result = super().analyze(prompt, stage)
            if stage == "cross-2":
                result.reviews[0].verdict = "agree"
            return result

    execute(repo, "review", run, {p: LaterFailure(p) for p in "AB"}, rounds=2)
    saved = json.loads((run / "report.json").read_text(encoding="utf-8"))
    row = next(r for r in saved["findings"] if r["id"] == "B:C2")
    assert row["review"]["verdict"] == "disagree"
    assert saved["metadata"]["status"] == "partial"
