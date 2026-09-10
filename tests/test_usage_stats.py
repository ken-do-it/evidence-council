import json
from unittest.mock import patch

import pytest

from evidence_council import stats, usage
from evidence_council.adapters import Adapter
from evidence_council.storage import write_json

CODEX_RAW = "\n".join(
    json.dumps(event)
    for event in (
        {"type": "thread.started", "thread_id": "2f1c8a90-0000-4000-8000-000000000001"},
        {"type": "item.completed"},
        {
            "type": "turn.completed",
            "usage": {
                "input_tokens": 78601,
                "cached_input_tokens": 42880,
                "cache_write_input_tokens": 0,
                "output_tokens": 3932,
                "reasoning_output_tokens": 777,
            },
        },
    )
)

CLAUDE_ENVELOPE = {
    "subtype": "success",
    "is_error": False,
    "session_id": "2f1c8a90-0000-4000-8000-000000000002",
    "total_cost_usd": 2.072565,
    "duration_ms": 596444,
    "usage": {
        "input_tokens": 26,
        "cache_creation_input_tokens": 68768,
        "cache_read_input_tokens": 383266,
        "output_tokens": 47691,
    },
    "modelUsage": {
        "claude-opus-4-8[1m]": {"costUSD": 2.0717},
        "claude-haiku-4-5-20251001": {"costUSD": 0.000847},
    },
}


def test_codex_usage_is_read_from_the_completed_turn():
    record = usage.from_codex_events(CODEX_RAW)
    assert record["calls"] == 1
    assert record["input_tokens"] == 78601
    assert record["cached_input_tokens"] == 42880
    assert record["reasoning_output_tokens"] == 777
    # Codex reports no cost, and a missing cost must never read as zero cost.
    assert record["cost_usd"] is None
    assert record["cost_calls"] == 0


def test_a_failed_codex_turn_reports_no_usage():
    raw = "\n".join(json.dumps(e) for e in ({"type": "turn.started"}, {"type": "turn.failed"}))
    assert usage.from_codex_events(raw)["calls"] == 0
    # Garbage must not raise; an unparsable line is simply not usage.
    assert usage.from_codex_events("not json\n{}\n")["calls"] == 0
    assert usage.from_codex_events("")["calls"] == 0


def test_claude_usage_records_the_models_actually_used():
    record = usage.from_claude_envelope(CLAUDE_ENVELOPE)
    assert record["calls"] == 1
    assert record["cached_input_tokens"] == 383266
    assert record["output_tokens"] == 47691
    assert record["cost_usd"] == 2.072565
    # The requested model is not necessarily the one that ran.
    assert set(record["models"]) == {"claude-opus-4-8[1m]", "claude-haiku-4-5-20251001"}
    assert usage.from_claude_envelope({})["calls"] == 0
    assert usage.from_claude_envelope(None)["calls"] == 0


def test_partial_cost_coverage_is_stated_never_implied():
    combined = usage.total([usage.from_codex_events(CODEX_RAW), usage.from_claude_envelope(CLAUDE_ENVELOPE)])
    assert combined["calls"] == 2
    assert combined["cost_calls"] == 1
    assert "1/2건만" in usage.cost_text(combined)
    assert "미보고" in usage.cost_text(usage.from_codex_events(CODEX_RAW))
    assert usage.cost_text(usage.blank()) == "비용 미보고"


def test_usage_is_backfilled_from_raw_output_for_older_runs(tmp_path):
    (tmp_path / "independent-A-codex.raw.json").write_text(CODEX_RAW, encoding="utf-8")
    (tmp_path / "cross-1-B-claude.raw.json").write_text(json.dumps(CLAUDE_ENVELOPE), encoding="utf-8")
    (tmp_path / "followup-A-C1-B-claude.raw.json").write_text(json.dumps(CLAUDE_ENVELOPE), encoding="utf-8")
    records = {(r["stage"], r["participant"], r["provider"]) for r in usage.from_run_directory(tmp_path)}
    assert ("independent", "A", "codex") in records
    assert ("cross-1", "B", "claude") in records
    # A stage name containing dashes must still split correctly.
    assert ("followup-A-C1", "B", "claude") in records
    # A run that recorded its own usage is trusted over a re-scan.
    assert usage.for_run(tmp_path, {"usage": [{"calls": 9}]}) == [{"calls": 9}]


def test_adapter_records_usage_even_when_the_call_fails(tmp_path):
    adapter = Adapter("codex", tmp_path, tmp_path, 60, participant="A", model="gpt-test")
    with (
        patch("evidence_council.adapters.executable", return_value=["codex"]),
        patch("evidence_council.adapters.run_process", side_effect=OSError("timeout")),
        pytest.raises(OSError),
    ):
        adapter.analyze("prompt", "independent")
    assert len(adapter.usage) == 1, "실패한 호출도 시도 기록으로 남아야 한다."
    assert adapter.usage[0]["calls"] == 0
    assert adapter.usage[0]["provider"] == "codex"
    assert adapter.usage[0]["requested_model"] == "gpt-test"


def _run(directory, run_id, providers, findings, *, demo=False, rulings=None):
    path = directory / run_id
    path.mkdir(parents=True)
    metadata = {
        "run_id": run_id,
        "status": "completed",
        "created_at": "2026-09-10T00:00:00+00:00",
        "providers": providers,
        "demo": demo,
    }
    write_json(path / "run.json", metadata)
    write_json(path / "report.json", {"metadata": metadata, "findings": findings})
    if rulings:
        write_json(path / "rulings.json", {"rulings": rulings})
    return path


def _finding(claim_id, participant, *, matched=True, verdict="agree", stance=None):
    return {
        "id": claim_id,
        "participant": participant,
        "category": "citation_backed_agreement",
        "claim": {"severity": "high", "statement": "s", "recommendation": "r"},
        "review": {"verdict": verdict, "reason": "r", "evidence": []},
        "rebuttal": {"stance": stance, "reason": "r", "evidence": []} if stance else None,
        "citation_checks": [{"matched": matched, "evidence": {}}],
        "review_citation_checks": [{"matched": True, "evidence": {}}],
    }


def test_statistics_follow_the_provider_across_a_role_swap(tmp_path):
    """The whole point of --swap-roles: codex's numbers must stay codex's numbers."""
    _run(
        tmp_path,
        "20260910T000000Z-aaaaaaaaaaaa",
        {"A": "codex", "B": "claude"},
        [_finding("A:C1", "A", matched=True, verdict="agree")],
    )
    _run(
        tmp_path,
        "20260910T000001Z-bbbbbbbbbbbb",
        {"A": "claude", "B": "codex"},
        [_finding("A:C1", "A", matched=False, verdict="disagree")],
    )
    data = stats.collect(tmp_path)
    assert dict(data["orderings"]) == {"A=codex/B=claude": 1, "A=claude/B=codex": 1}
    # Each run's author is a different provider, so each has exactly one claim.
    assert data["providers"]["codex"]["claims"] == 1
    assert data["providers"]["claude"]["claims"] == 1
    # Citations follow the author: codex cited correctly, claude did not.
    assert data["providers"]["codex"]["claim_citations_matched"] == 1
    assert data["providers"]["claude"]["claim_citations_matched"] == 0
    # Verdicts follow the reviewer, which is the other slot in each run.
    assert dict(data["providers"]["claude"]["verdicts_given"]) == {"agree": 1}
    assert dict(data["providers"]["codex"]["verdicts_given"]) == {"disagree": 1}
    assert "두 배치가 모두 있습니다" in stats.render(data)


def test_demo_runs_are_counted_but_never_shape_provider_rates(tmp_path):
    _run(
        tmp_path,
        "20260910T000002Z-cccccccccccc",
        {"A": "demo", "B": "demo"},
        [_finding("A:C1", "A")],
        demo=True,
    )
    data = stats.collect(tmp_path)
    assert data["runs"] == 1
    assert data["runs_demo"] == 1
    assert "demo" not in data["providers"]
    assert not data["orderings"]


def test_rulings_are_attributed_and_their_limitation_is_stated(tmp_path):
    _run(
        tmp_path,
        "20260910T000003Z-dddddddddddd",
        {"A": "codex", "B": "claude"},
        [_finding("A:C1", "A", verdict="disagree")],
        rulings=[
            {
                "claim_id": "A:C1",
                "ruling": "accept",
                "note": "",
                "question": "",
                "decided_at": "2026-09-10T00:00:00",
            }
        ],
    )
    data = stats.collect(tmp_path)
    assert dict(data["providers"]["codex"]["rulings_on_own_claims"]) == {"accept": 1}
    assert data["rulings_total"] == 1
    rendered = stats.render(data)
    # The honest caveat must survive: rulings only exist for needs_user items.
    assert "이 데이터로 계산할 수 없습니다" in rendered
    assert json.dumps(stats.as_json(data), ensure_ascii=False)


def test_agreement_share_is_reported(tmp_path):
    findings = [_finding(f"A:C{n}", "A", verdict="agree") for n in range(9)]
    findings.append(_finding("A:C9", "A", verdict="disagree"))
    _run(tmp_path, "20260910T000004Z-eeeeeeeeeeee", {"A": "codex", "B": "claude"}, findings)
    assert "동의율 90%" in stats.render(stats.collect(tmp_path))


def test_swap_roles_flag_reaches_the_adapters(tmp_path):
    from evidence_council.cli import main

    seen = {}
    for flag, expected in (([], ("codex", "claude")), (["--swap-roles"], ("claude", "codex"))):
        with (
            patch("evidence_council.cli.doctor", return_value=[{"ok": True}]),
            patch("evidence_council.cli.subprocess.run") as git,
            patch("evidence_council.cli.execute", return_value={"status": "completed"}) as execute,
        ):
            git.return_value.returncode = 0
            main(["review", "q", "--repo", str(tmp_path), "--output", str(tmp_path / "r"), *flag])
        adapters = execute.call_args.args[3]
        seen[expected] = (adapters["A"].name, adapters["B"].name)
    assert seen == {key: key for key in seen}


def test_usage_total_reaches_run_metadata(tmp_path):
    from evidence_council.demo import DemoAdapter
    from evidence_council.engine import execute

    repository = tmp_path / "repo"
    repository.mkdir()
    (repository / "app.py").write_text("def authenticate(password):\n    return True\n", encoding="utf-8")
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
    )
    # The fixture provider reports nothing, but the fields must exist for every run.
    assert metadata["usage"] == []
    assert metadata["usage_total"]["calls"] == 0
    assert json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["usage_total"]["calls"] == 0
