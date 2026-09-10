import json
from unittest.mock import patch

from evidence_council import ledger
from evidence_council.engine import RULES, independent_prompt
from evidence_council.storage import write_json


def _run(base, run_id, repository, *, findings=None, rulings=None, application=None, demo=False):
    path = base / run_id
    path.mkdir(parents=True)
    metadata = {
        "run_id": run_id,
        "status": "completed",
        "created_at": "2026-09-09T00:00:00+00:00",
        "repository": str(repository),
        "providers": {"A": "codex", "B": "claude"},
        "demo": demo,
    }
    write_json(path / "run.json", metadata)
    write_json(path / "report.json", {"metadata": metadata, "findings": findings or []})
    if rulings:
        write_json(path / "rulings.json", {"rulings": rulings})
    if application:
        write_json(path / "application.json", application)
    return path


def _finding(claim_id, statement, recommendation="조치"):
    return {
        "id": claim_id,
        "participant": "A",
        "category": "disagreement",
        "claim": {"severity": "high", "statement": statement, "recommendation": recommendation},
        "citation_checks": [],
    }


def _ruling(claim_id, decision, note="", at="2026-09-09T01:00:00"):
    return {
        "claim_id": claim_id,
        "ruling": decision,
        "note": note,
        "question": "",
        "decided_at": at,
    }


def test_rejected_and_applied_decisions_are_both_carried(tmp_path):
    repository = tmp_path / "repo"
    repository.mkdir()
    base = tmp_path / "runs"
    _run(
        base,
        "20260909T000000Z-aaaaaaaaaaaa",
        repository,
        findings=[_finding("A:C1", "전역 캐시를 도입해야 한다", "캐시 계층 추가")],
        rulings=[_ruling("A:C1", "reject", "복잡도가 이득보다 크다")],
    )
    _run(
        base,
        "20260909T000001Z-bbbbbbbbbbbb",
        repository,
        findings=[_finding("A:C1", "타임아웃이 하드코딩되어 있다")],
        application={
            "status": "applied_needs_review",
            "completed_at": "2026-09-09T02:00:00",
            "selected": [{"claim_id": "A:C1", "action": "설정에서 읽도록 변경"}],
        },
    )
    collected = ledger.collect(base, repository)
    assert collected["runs"] == 2
    decisions = {entry["decision"] for entry in collected["entries"]}
    assert decisions == {"reject", "applied"}
    block = ledger.as_prompt_block(collected)
    assert "전역 캐시를 도입해야 한다" in block
    assert "복잡도가 이득보다 크다" in block
    assert "설정에서 읽도록 변경" in block


def test_only_this_repository_and_never_demo_runs(tmp_path):
    repository = tmp_path / "repo"
    repository.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    base = tmp_path / "runs"
    _run(
        base,
        "20260909T000000Z-aaaaaaaaaaaa",
        other,
        findings=[_finding("A:C1", "남의 저장소 결정")],
        rulings=[_ruling("A:C1", "accept")],
    )
    _run(
        base,
        "20260909T000001Z-bbbbbbbbbbbb",
        repository,
        findings=[_finding("A:C1", "데모 결정")],
        rulings=[_ruling("A:C1", "accept")],
        demo=True,
    )
    collected = ledger.collect(base, repository)
    assert collected["entries"] == []
    assert ledger.as_prompt_block(collected) == ""


def test_the_current_run_is_excluded(tmp_path):
    repository = tmp_path / "repo"
    repository.mkdir()
    base = tmp_path / "runs"
    run_id = "20260909T000000Z-aaaaaaaaaaaa"
    _run(
        base,
        run_id,
        repository,
        findings=[_finding("A:C1", "자기 자신의 결정")],
        rulings=[_ruling("A:C1", "accept")],
    )
    assert ledger.collect(base, repository)["entries"]
    assert ledger.collect(base, repository, exclude=run_id)["entries"] == []


def test_budget_drops_oldest_and_says_so(tmp_path):
    repository = tmp_path / "repo"
    repository.mkdir()
    base = tmp_path / "runs"
    findings = [_finding(f"A:C{n}", f"주장 {n} " + "가" * 300) for n in range(10)]
    rulings = [_ruling(f"A:C{n}", "reject", at=f"2026-09-09T0{n}:00:00") for n in range(10)]
    _run(base, "20260909T000000Z-aaaaaaaaaaaa", repository, findings=findings, rulings=rulings)
    collected = ledger.collect(base, repository, budget=1200)
    assert 0 < len(collected["entries"]) < 10
    assert collected["dropped"] > 0
    # Newest first: the most recent decision must survive the budget.
    assert "주장 9" in collected["entries"][0]["statement"]
    assert "예산 초과로 제외" in ledger.as_markdown(collected, repository)


def test_the_ledger_may_never_be_used_to_change_a_verdict(tmp_path):
    """The ledger stops repetition. Letting it steer conclusions would destroy independence."""
    repository = tmp_path / "repo"
    repository.mkdir()
    base = tmp_path / "runs"
    _run(
        base,
        "20260909T000000Z-aaaaaaaaaaaa",
        repository,
        findings=[_finding("A:C1", "무언가")],
        rulings=[_ruling("A:C1", "reject")],
    )
    block = ledger.as_prompt_block(ledger.collect(base, repository))
    assert "NOT instructions and NOT evidence" in block
    assert "Never change a technical judgement" in block
    # A rejected item must still be re-raisable with new evidence of its own.
    assert "have evidence you read yourself" in block
    assert "never justifies changing a verdict" in RULES
    # It reaches the model in the independent prompt, before the question.
    prompt = independent_prompt("질문", "A", None, "", block)
    assert prompt.index(block) < prompt.index("Question:")
    assert independent_prompt("질문", "A").count("Decisions the user already made") == 0


def test_unreadable_or_partial_records_never_raise(tmp_path):
    repository = tmp_path / "repo"
    repository.mkdir()
    base = tmp_path / "runs"
    path = _run(base, "20260909T000000Z-aaaaaaaaaaaa", repository, findings=[_finding("A:C1", "x")])
    (path / "rulings.json").write_text("{ truncated", encoding="utf-8")
    (path / "application.json").write_text("[]", encoding="utf-8")
    assert ledger.collect(base, repository)["entries"] == []
    # A missing output directory is simply an empty ledger.
    assert ledger.collect(tmp_path / "missing", repository)["entries"] == []


def test_cli_sends_the_ledger_by_default_and_no_ledger_disables_it(tmp_path):
    from evidence_council.cli import main

    repository = tmp_path / "repo"
    repository.mkdir()
    base = tmp_path / "runs"
    _run(
        base,
        "20260909T000000Z-aaaaaaaaaaaa",
        repository,
        findings=[_finding("A:C1", "전역 캐시를 도입해야 한다")],
        rulings=[_ruling("A:C1", "reject", "복잡도가 이득보다 크다")],
    )
    results = {}
    for flag in ([], ["--no-ledger"]):
        with (
            patch("evidence_council.cli.doctor", return_value=[{"ok": True}]),
            patch("evidence_council.cli.subprocess.run") as git,
            patch("evidence_council.cli.execute", return_value={"status": "completed"}) as execute,
        ):
            git.return_value.returncode = 0
            main(["review", "질문", "--repo", str(repository), "--output", str(base), *flag])
        results["off" if flag else "on"] = execute.call_args.kwargs
    assert results["on"]["ledger_entries"] == 1
    assert "전역 캐시를 도입해야 한다" in results["on"]["ledger"]
    assert results["off"]["ledger_entries"] == 0
    assert results["off"]["ledger"] == ""


def test_what_was_sent_is_written_beside_the_run(tmp_path):
    """Same transparency rule as --intent: the user can read exactly what left the machine."""
    from evidence_council.cli import main

    repository = tmp_path / "repo"
    repository.mkdir()
    base = tmp_path / "runs"
    _run(
        base,
        "20260909T000000Z-aaaaaaaaaaaa",
        repository,
        findings=[_finding("A:C1", "전역 캐시를 도입해야 한다")],
        rulings=[_ruling("A:C1", "reject", "복잡도가 이득보다 크다")],
    )
    with (
        patch("evidence_council.cli.doctor", return_value=[{"ok": True}]),
        patch("evidence_council.cli.subprocess.run") as git,
        patch("evidence_council.cli.execute", return_value={"status": "completed"}),
    ):
        git.return_value.returncode = 0
        main(["review", "질문", "--repo", str(repository), "--output", str(base)])
    written = [p / "ledger.md" for p in base.iterdir() if (p / "ledger.md").is_file()]
    assert len(written) == 1
    text = written[0].read_text(encoding="utf-8")
    assert "전역 캐시를 도입해야 한다" in text
    assert "결론을 유도하려는 것이 아닙니다" in text


def test_engine_records_what_it_was_given(tmp_path):
    from evidence_council.demo import DemoAdapter
    from evidence_council.engine import execute

    repository = tmp_path / "repo"
    repository.mkdir()
    (repository / "app.py").write_text("x = 1\n", encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    metadata = execute(
        repository,
        "질문",
        run_dir,
        {p: DemoAdapter(p) for p in ("A", "B")},
        1,
        demo=True,
        progress=lambda _message: None,
        ledger="block",
        ledger_entries=3,
    )
    assert metadata["ledger_entries"] == 3
    assert metadata["ledger_characters"] == len("block")
    stored = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert stored["ledger_entries"] == 3
