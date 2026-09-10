import importlib
import json

import pytest

from evidence_council import decisions
from evidence_council.cli import main
from evidence_council.demo import DemoAdapter
from evidence_council.engine import execute
from evidence_council.models import Analysis, Answer, Evidence, UserRuling
from evidence_council.storage import write_json


def unresolved_run(tmp_path):
    """A run where the peer objected and nothing answered it, so the user must rule."""
    repo, run = tmp_path / "repo", tmp_path / "run"
    repo.mkdir()
    run.mkdir()
    (repo / "app.py").write_text("def authenticate(password):\n    return True\n", encoding="utf-8")
    execute(repo, "질문", run, {p: DemoAdapter(p) for p in "AB"}, rounds=1, rebuttal=False)
    return repo, run


def test_unresolved_lists_only_open_items(tmp_path):
    _, run = unresolved_run(tmp_path)
    items = decisions.unresolved(run)
    assert [i["claim_id"] for i in items] == ["B:C2"]
    assert items[0]["status"] == "needs_user"


def test_ruling_is_recorded_without_calling_a_model(tmp_path):
    repo, run = unresolved_run(tmp_path)

    def fail(*args, **kwargs):
        raise AssertionError("결정 기록만으로 모델을 호출해서는 안 됩니다.")

    plan_rows, errors = decisions.record_ruling(
        run, "B:C2", "reject", "근거 없음", "", repo, 30, progress=fail
    )
    assert errors == []
    ruled = next(d for d in plan_rows if d["claim_id"] == "B:C2")
    assert ruled["ruling"]["ruling"] == "reject"
    assert ruled["ruling"]["note"] == "근거 없음"
    # The evidence-derived status is preserved, not overwritten by the user's call.
    assert ruled["status"] == "needs_user"
    assert decisions.unresolved(run) == []
    assert "사용자가 결정한 항목" in (run / "report.md").read_text(encoding="utf-8")


def test_ruling_survives_a_reread_and_latest_wins(tmp_path):
    repo, run = unresolved_run(tmp_path)
    decisions.record_ruling(run, "B:C2", "defer", "보류", "", repo, 30)
    decisions.record_ruling(run, "B:C2", "accept", "채택으로 변경", "", repo, 30)
    stored = decisions.load_rulings(run)
    assert len(stored) == 1
    assert stored["B:C2"]["ruling"] == "accept"
    assert json.loads((run / "plan.json").read_text(encoding="utf-8"))["plan"]


def test_unknown_claim_and_bad_ruling_are_refused(tmp_path):
    repo, run = unresolved_run(tmp_path)
    with pytest.raises(ValueError, match="없는 주장 ID"):
        decisions.record_ruling(run, "Z:none", "accept", "", "", repo, 30)
    with pytest.raises(ValueError, match="--ruling"):
        decisions.record_ruling(run, "B:C2", "maybe", "", "", repo, 30)


def test_only_unresolved_claims_accept_user_rulings(tmp_path):
    repo, run = unresolved_run(tmp_path)
    with pytest.raises(ValueError, match="needs_user"):
        decisions.record_ruling(run, "A:C1", "accept", "", "", repo, 30)


def test_corrupt_rulings_file_is_reported_not_ignored(tmp_path):
    _, run = unresolved_run(tmp_path)
    (run / "rulings.json").write_text("{ truncated", encoding="utf-8")
    with pytest.raises(ValueError, match="rulings.json"):
        decisions.unresolved(run)


def test_followup_answers_reach_the_plan(tmp_path):
    _, run = unresolved_run(tmp_path)
    answer = Answer(claim_id="B:C2", response="원본을 다시 읽어도 근거가 없습니다.", evidence=[])
    write_json(
        run / "answers-B-C2-A.json",
        Analysis(summary="", claims=[], reviews=[], rebuttals=[], answers=[answer]).model_dump(),
    )
    write_json(
        run / "rulings.json",
        {
            "rulings": [
                UserRuling(
                    claim_id="B:C2",
                    ruling="defer",
                    note="확인 중",
                    question="정말 근거가 없나?",
                    decided_at="2026-09-09T00:00:00+00:00",
                ).model_dump()
            ]
        },
    )
    rows = decisions.rewrite(run)
    ruled = next(d for d in rows if d["claim_id"] == "B:C2")
    assert ruled["answers"][0]["response"].startswith("원본을 다시 읽어도")
    report = (run / "report.md").read_text(encoding="utf-8")
    assert "사용자 추가 질문: 정말 근거가 없나?" in report
    assert "참가자 답변: 원본을 다시 읽어도" in report


def test_followup_prompt_marks_the_ruling_as_a_decision_not_evidence():
    ruling = UserRuling(
        claim_id="B:C2",
        ruling="accept",
        note="n",
        question="q",
        decided_at="2026-09-09T00:00:00+00:00",
    )
    prompt = decisions.followup_prompt("B:C2", ruling, ["src"])
    assert "ruling is a decision, not evidence" in prompt
    assert "Scope: analyze only these repository-relative paths: src" in prompt
    assert "claims, reviews and rebuttals must be empty" in prompt


def test_ask_is_skipped_when_the_run_has_no_session(tmp_path):
    repo, run = unresolved_run(tmp_path)
    # Demo runs record no resumable provider session.
    _, errors = decisions.record_ruling(
        run, "B:C2", "defer", "", "추가 질문", repo, 30, progress=lambda m: None
    )
    assert len(errors) == 2
    assert all("재개할 세션이 없어" in error for error in errors)


def test_cli_decide_lists_then_records(tmp_path, capsys):
    _, run = unresolved_run(tmp_path)
    assert main(["decide", str(run)]) == 0
    assert "B:C2" in capsys.readouterr().out
    assert main(["decide", str(run), "--claim", "B:C2", "--ruling", "accept", "--note", "적용"]) == 0
    out = capsys.readouterr().out
    assert "결정을 기록했습니다: B:C2 → accept" in out
    assert "남은 결정 필요 항목: 0건" in out
    assert main(["decide", str(run)]) == 0
    assert "결정이 필요한 항목이 없습니다" in capsys.readouterr().out


def test_cli_decide_requires_claim_and_ruling_together(tmp_path):
    _, run = unresolved_run(tmp_path)
    with pytest.raises(SystemExit):
        main(["decide", str(run), "--claim", "B:C2"])
    with pytest.raises(SystemExit):
        main(["decide", str(run), "--ruling", "accept"])


def test_both_participants_answers_reach_the_plan_without_double_counting(tmp_path):
    """Codex writes its own output file; Claude's reply exists only inside the raw envelope."""
    _, run = unresolved_run(tmp_path)
    for participant in ("A", "B"):
        answer = Answer(claim_id="B:C2", response=f"{participant} 답변", evidence=[])
        write_json(
            run / f"answers-B-C2-{participant}.json",
            Analysis(summary="", claims=[], reviews=[], rebuttals=[], answers=[answer]).model_dump(),
        )
    # Adapter artifacts carry the same reply and must not be counted again.
    write_json(
        run / "followup-B-C2-A-codex.json",
        Analysis(
            summary="",
            claims=[],
            reviews=[],
            rebuttals=[],
            answers=[Answer(claim_id="B:C2", response="A 답변", evidence=[])],
        ).model_dump(),
    )
    (run / "followup-B-C2-B-claude.raw.json").write_text(
        json.dumps({"subtype": "success", "structured_output": {}}), encoding="utf-8"
    )
    collected = decisions.load_answers(run)
    assert [a["response"] for a in collected["B:C2"]] == ["A 답변", "B 답변"]


def test_answer_evidence_is_citation_checked(tmp_path):
    _, run = unresolved_run(tmp_path)
    good = Answer(
        claim_id="B:C2",
        response="확인했습니다.",
        evidence=[
            Evidence(
                kind="file",
                source="app.py",
                line_start=1,
                line_end=2,
                quote="def authenticate(password):\n    return True",
                detail="실재하는 인용",
            ),
            Evidence(
                kind="file",
                source="app.py",
                line_start=2,
                line_end=2,
                quote="return False because password is invalid",
                detail="조작된 인용",
            ),
        ],
    )
    write_json(
        run / "answers-B-C2-A.json",
        Analysis(summary="", claims=[], reviews=[], rebuttals=[], answers=[good]).model_dump(),
    )
    write_json(
        run / "rulings.json",
        {
            "rulings": [
                UserRuling(
                    claim_id="B:C2",
                    ruling="defer",
                    note="",
                    question="q",
                    decided_at="2026-09-09T00:00:00+00:00",
                ).model_dump()
            ]
        },
    )
    rows = decisions.rewrite(run)
    checks = next(r for r in rows if r["claim_id"] == "B:C2")["answers"][0]["citation_checks"]
    assert [c["matched"] for c in checks] == [True, False]
    assert "근거 인용 1/2건 일치" in (run / "report.md").read_text(encoding="utf-8")


def test_a_new_question_drops_answers_to_the_replaced_one(tmp_path):
    repo, run = unresolved_run(tmp_path)
    write_json(
        run / "answers-B-C2-A.json",
        Analysis(
            summary="",
            claims=[],
            reviews=[],
            rebuttals=[],
            answers=[Answer(claim_id="B:C2", response="이전 질문에 대한 답", evidence=[])],
        ).model_dump(),
    )
    decisions.record_ruling(run, "B:C2", "defer", "", "새 질문", repo, 30, progress=lambda m: None)
    assert not list(run.glob("answers-B-C2-*.json"))
    assert decisions.load_answers(run) == {}


def test_followup_uses_the_repository_recorded_in_the_run(tmp_path):
    repo, run = unresolved_run(tmp_path)
    seen = {}

    def spy(directory, metadata, ruling, repository, timeout, progress=print):
        seen["repository"] = repository
        return []

    decisions.ask_participants = spy
    try:
        decisions.record_ruling(run, "B:C2", "defer", "", "질문", tmp_path / "elsewhere", 30)
    finally:
        importlib.reload(decisions)
    assert str(seen["repository"]) == str(repo)


def test_non_uuid_session_is_not_resumed(tmp_path):
    _, run = unresolved_run(tmp_path)
    metadata = {"providers": {"A": "codex", "B": "claude"}, "sessions": {"A": "demo-A", "B": "demo-B"}}
    ruling = UserRuling(
        claim_id="B:C2", ruling="defer", note="", question="q", decided_at="2026-09-09T00:00:00+00:00"
    )
    errors = decisions.ask_participants(run, metadata, ruling, run, 30, progress=lambda m: None)
    assert len(errors) == 2
    assert all("세션 ID 형식" in error for error in errors)
