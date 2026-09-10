import json
import os
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from evidence_council.followups import history, start, worker
from evidence_council.models import Analysis, Answer
from evidence_council.storage import write_json


def fixture(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    metadata = {
        "repository": str(tmp_path),
        "status": "completed",
        "providers": {"A": "codex", "B": "claude"},
        "sessions": {"A": str(uuid4()), "B": str(uuid4())},
        "requested_models": {"A": "test", "B": "test"},
    }
    write_json(
        run / "report.json",
        {"metadata": metadata, "findings": [{"id": "A:C1", "claim": {"statement": "problem"}}]},
    )
    with patch("evidence_council.followups.subprocess.Popen", return_value=SimpleNamespace(pid=os.getpid())):
        item = start(run, tmp_path, "A:C1", "어떤 차이가 있나요?")
    return run, run / "questions" / item["id"]


def test_question_success_preserves_decision_and_attributes_both_answers(tmp_path):
    run, task = fixture(tmp_path)
    before = (run / "report.json").read_bytes()
    result = Analysis(
        summary="",
        claims=[],
        reviews=[],
        answers=[Answer(claim_id="A:C1", response="검토 답변", evidence=[])],
    )
    with patch("evidence_council.followups.Adapter.analyze", return_value=result):
        assert worker(task) == 0
    stored = history(run)[0]
    assert stored["status"] == "completed"
    assert [a["provider"] for a in stored["answers"]] == ["codex", "claude"]
    assert not (run / "rulings.json").exists()
    assert (run / "report.json").read_bytes() == before


def test_partial_question_keeps_success_and_is_not_complete(tmp_path):
    run, task = fixture(tmp_path)
    result = Analysis(
        summary="",
        claims=[],
        reviews=[],
        answers=[Answer(claim_id="A:C1", response="Codex 답변", evidence=[])],
    )
    with patch(
        "evidence_council.followups.Adapter.analyze", side_effect=[result, RuntimeError("OAuth expired")]
    ):
        assert worker(task) == 1
    saved = history(run)[0]
    assert saved["status"] == "partial"
    assert len(saved["answers"]) == 1
    assert "Claude" in saved["errors"][0]


def test_duplicate_question_rejected_while_active(tmp_path):
    run, _task = fixture(tmp_path)
    with pytest.raises(ValueError, match="진행 중"):
        start(run, tmp_path, "A:C1", "또 질문")
    assert len(history(run)) == 1


def test_wrong_claim_reply_is_rejected(tmp_path):
    run, task = fixture(tmp_path)
    result = Analysis(
        summary="",
        claims=[],
        reviews=[],
        answers=[Answer(claim_id="A:wrong", response="잘못된 답변", evidence=[])],
    )
    with patch("evidence_council.followups.Adapter.analyze", return_value=result):
        worker(task)
    assert history(run)[0]["status"] == "failed"
    assert history(run)[0]["answers"] == []


def test_dead_worker_is_visible_without_rewriting_file(tmp_path):
    run, task = fixture(tmp_path)
    item = json.loads((task / "question.json").read_text(encoding="utf-8"))
    item.update(status="running", pid=123)
    write_json(task / "question.json", item)
    before = (task / "question.json").read_bytes()
    with patch("evidence_council.followups.process_alive", return_value=False):
        assert history(run)[0]["status"] == "interrupted"
    assert (task / "question.json").read_bytes() == before
