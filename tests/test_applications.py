import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from evidence_council.applications import launch, prepare, worker


def make_review(tmp_path, category="citation_backed_agreement"):
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    (repo / "app.py").write_text("value = 1\n", encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    finding = {
        "id": "A:C1",
        "participant": "A",
        "category": category,
        "claim": {"severity": "medium", "recommendation": "값 검증을 추가한다."},
        "review": {"verdict": "agree"},
        "rebuttal": None,
        "citation_checks": [
            {
                "matched": True,
                "evidence": {"kind": "file", "source": "app.py"},
                "reason": "일치",
            }
        ],
        "review_citation_checks": [],
        "rebuttal_citation_checks": [],
    }
    (run / "report.json").write_text(
        json.dumps(
            {
                "metadata": {"repository": str(repo), "requested_models": {"A": "gpt-test"}},
                "findings": [finding],
                "plan": [],
            }
        ),
        encoding="utf-8",
    )
    return repo, run


def test_prepare_is_read_only_and_requires_eligible_finding(tmp_path):
    repo, run = make_review(tmp_path)
    before = (repo / "app.py").read_text(encoding="utf-8")
    manifest = prepare(run, ["A:C1"])
    assert manifest["status"] == "awaiting_approval"
    assert manifest["files"] == ["app.py"]
    assert (repo / "app.py").read_text(encoding="utf-8") == before

    _, disputed = make_review(tmp_path / "other", "disagreement")
    with pytest.raises(ValueError, match="합의와 근거"):
        prepare(disputed, ["A:C1"])


def test_launch_requires_preview_and_uses_separate_worker(tmp_path):
    repo, run = make_review(tmp_path)
    with pytest.raises(ValueError, match="먼저 수정 계획"):
        launch(run, repo)
    prepare(run, ["A:C1"])
    with (
        patch("evidence_council.applications._changed_paths", return_value=set()),
        patch("evidence_council.applications.subprocess.Popen") as popen,
    ):
        popen.return_value = SimpleNamespace(pid=321)
        result = launch(run, repo, "gpt-test")
    command = popen.call_args.args[0]
    assert command[:3] == [sys.executable, "-m", "evidence_council.applications"]
    assert result["status"] == "applying"
    assert result["pid"] == 321


def test_launch_rechecks_that_selected_claim_is_still_eligible(tmp_path):
    repo, run = make_review(tmp_path)
    prepare(run, ["A:C1"])
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    report["findings"][0]["category"] = "unverified"
    (run / "report.json").write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="상태가 변경"):
        launch(run, repo)


def test_worker_warns_about_changes_outside_manifest_files(tmp_path):
    _repo, run = make_review(tmp_path)
    prepare(run, ["A:C1"])
    with (
        patch("evidence_council.applications.executable", return_value=["codex"]),
        patch("evidence_council.applications.run_process"),
        patch("evidence_council.applications._changed_paths", return_value={"app.py", "outside.py"}),
    ):
        assert worker(run) == 0
    manifest = json.loads((run / "application.json").read_text(encoding="utf-8"))
    assert manifest["changed_files"] == ["app.py", "outside.py"]
    assert manifest["scope_warnings"] == ["manifest 파일 범위를 벗어난 변경을 검토하세요: outside.py"]


def test_fast_worker_completion_is_not_overwritten_by_launcher(tmp_path):
    repo, run = make_review(tmp_path)
    prepare(run, ["A:C1"])

    def fast_worker(*args, **kwargs):
        path = run / "application.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved["status"] == "applying"
        saved["status"] = "applied_needs_review"
        path.write_text(json.dumps(saved), encoding="utf-8")
        return SimpleNamespace(pid=321)

    with (
        patch("evidence_council.applications._changed_paths", return_value=set()),
        patch("evidence_council.applications.subprocess.Popen", side_effect=fast_worker),
    ):
        launch(run, repo)
    assert (
        json.loads((run / "application.json").read_text(encoding="utf-8"))["status"] == "applied_needs_review"
    )
    with pytest.raises(ValueError, match="덮어쓸"):
        prepare(run, ["A:C1"])
