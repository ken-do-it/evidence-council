import json
from datetime import UTC, datetime

import pytest

from evidence_council.cli import main
from evidence_council.demo import DemoAdapter
from evidence_council.report import PLAN_STATUS, plan, synthesize
from evidence_council.storage import find_runs, new_run, run_base, runs_root, write_json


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


def test_dashboard_reserved_run_can_be_claimed_once(tmp_path):
    run_id = f"{datetime.now(UTC):%Y%m%d}T120000Z-abcdef123456"
    reserved = tmp_path / "output" / run_id
    reserved.mkdir(parents=True)
    (reserved / "launch.log").write_text("starting", encoding="utf-8")
    assert new_run(tmp_path, tmp_path / "output", run_id) == reserved
    (reserved / "run.json").write_text("{}", encoding="utf-8")
    with pytest.raises(FileExistsError):
        new_run(tmp_path, tmp_path / "output", run_id)


def make_run(base, run_id, **fields):
    directory = base / run_id
    directory.mkdir(parents=True)
    write_json(directory / "run.json", {"run_id": run_id, **fields})
    return directory


def test_find_runs_orders_newest_first_and_keeps_unreadable(tmp_path):
    make_run(tmp_path, "older", created_at="2026-01-01T00:00:00+00:00", status="completed")
    make_run(tmp_path, "newer", created_at="2026-02-01T00:00:00+00:00", status="partial")
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "run.json").write_text("{ truncated", encoding="utf-8")
    records = find_runs(tmp_path)
    assert [r["run_id"] for r in records] == ["newer", "older", "broken"]
    assert records[-1]["status"] == "unreadable"


def test_find_runs_covers_per_repository_layout(tmp_path):
    make_run(tmp_path / "digest", "r1", created_at="2026-01-01T00:00:00+00:00", status="completed")
    assert [r["run_id"] for r in find_runs(tmp_path)] == ["r1"]


def test_run_base_separates_repositories(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    assert run_base(first, None) != run_base(second, None)
    assert run_base(first, None).parent == runs_root()
    assert run_base(first, tmp_path / "out") == (tmp_path / "out").resolve()


def test_cli_list_shows_runs_and_empty_is_not_an_error(tmp_path, capsys):
    assert main(["list", "--output", str(tmp_path)]) == 0
    assert "실행 기록이 없습니다" in capsys.readouterr().out
    make_run(
        tmp_path,
        "20260101T000000Z-abcdef",
        created_at="2026-01-01T00:00:00+00:00",
        status="completed",
        question="인증 경로를 검토해줘",
        rounds_completed=1,
    )
    assert main(["list", "--output", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "20260101T000000Z-abcdef" in out
    assert "completed" in out
    assert "인증 경로를 검토해줘" in out
    assert str(tmp_path) in out


def test_cli_list_json_and_conflicting_scopes(tmp_path, capsys):
    make_run(tmp_path, "r1", created_at="2026-01-01T00:00:00+00:00", status="partial")
    assert main(["list", "--output", str(tmp_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["status"] == "partial"
    with pytest.raises(SystemExit):
        main(["list", "--all", "--output", str(tmp_path)])


@pytest.mark.parametrize(
    "fields",
    [
        {"errors": 1},
        {"question": 123},
        {"created_at": 123},
        {"run_id": []},
        {"demo": "false"},
        {"rounds_completed": True},
        {"rounds_completed": -1},
        {"status": {}},
        {"errors": [123]},
        {"repository": None},
    ],
)
def test_invalid_field_does_not_break_other_runs(tmp_path, capsys, fields):
    good = make_run(tmp_path, "good", created_at="2026-01-01T00:00:00+00:00", status="completed")
    bad = tmp_path / "bad"
    bad.mkdir()
    original = json.dumps(fields)
    (bad / "run.json").write_text(original, encoding="utf-8")
    assert main(["list", "--output", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert "[unreadable] bad" in output
    assert "[completed] good" in output
    assert main(["list", "--output", str(tmp_path), "--json"]) == 0
    records = json.loads(capsys.readouterr().out)
    assert records[0]["path"] == str(good)
    assert records[1]["inspection_error"]
    assert (bad / "run.json").read_text(encoding="utf-8") == original


def test_new_metadata_fields_remain_compatible(tmp_path):
    make_run(tmp_path, "run", sessions={"A": "session"}, future_field={"value": 1})
    assert find_runs(tmp_path)[0]["status"] == "unknown"


def finding(claim_id, category, severity="medium", matched=1, total=1, stance=None):
    checks = [{"matched": i < matched, "evidence": {}, "reason": ""} for i in range(total)]
    return {
        "id": claim_id,
        "participant": claim_id.split(":")[0],
        "category": category,
        "claim": {"severity": severity, "recommendation": f"{claim_id} 조치"},
        "review": {"verdict": "disagree"} if category == "disagreement" else None,
        "rebuttal": {"stance": stance} if stance else None,
        "citation_checks": checks,
        "review_citation_checks": [],
        "rebuttal_citation_checks": [],
    }


def test_every_category_maps_to_a_plan_status():
    # A new finding category must not silently fall out of the plan.
    assert set(PLAN_STATUS) == {
        "citation_backed_agreement",
        "disagreement",
        "withdrawn",
        "discovered_unreviewed",
        "minority_or_unresolved",
        "unverified",
    }
    for category, status in PLAN_STATUS.items():
        decision = plan([finding("A:C1", category)])[0]
        assert decision["status"] == status
        assert decision["action"] == "A:C1 조치"
        assert decision["rationale"]


def test_agreement_without_matched_citation_is_never_ready():
    # Two models agreeing is not evidence; only the classifier's evidence status decides.
    rows = [finding("A:C1", "unverified", matched=0), finding("B:C1", "minority_or_unresolved")]
    assert {d["status"] for d in plan(rows)} == {"needs_evidence"}


def test_ready_requires_every_claim_citation_to_match():
    decision = plan([finding("A:C1", "citation_backed_agreement", matched=1, total=2)])[0]
    assert decision["status"] == "needs_evidence"


def test_plan_orders_by_status_then_severity(tmp_path):
    rows = [
        finding("A:low", "citation_backed_agreement", severity="low"),
        finding("A:high", "citation_backed_agreement", severity="high"),
        finding("B:drop", "withdrawn", stance="concede"),
        finding("B:dispute", "disagreement", severity="high", stance="hold"),
    ]
    assert [d["claim_id"] for d in plan(rows)] == ["A:high", "A:low", "B:dispute", "B:drop"]


def test_disagreement_rationale_names_the_author_stance():
    held = plan([finding("B:C2", "disagreement", stance="hold")])[0]
    assert "주장을 유지했습니다" in held["rationale"]
    silent = plan([finding("B:C2", "disagreement")])[0]
    assert "작성자의 답변이 없습니다" in silent["rationale"]


def test_plan_counts_matched_citations():
    decision = plan([finding("A:C1", "citation_backed_agreement", matched=1, total=3)])[0]
    assert (decision["evidence_matched"], decision["evidence_total"]) == (1, 3)
    assert "1/3건 일치" in decision["rationale"]
