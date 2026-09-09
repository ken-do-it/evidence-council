import json

import pytest

from evidence_council.cli import main
from evidence_council.demo import DemoAdapter
from evidence_council.report import synthesize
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
