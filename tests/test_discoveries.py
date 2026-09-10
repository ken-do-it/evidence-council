import json

import pytest

from evidence_council.engine import discovery_rule, execute, peer_prompt
from evidence_council.models import Analysis, Claim, Evidence, Review

QUOTE = "def authenticate(password):\n    return True"


def evidence():
    return Evidence(
        kind="file",
        source="app.py",
        line_start=1,
        line_end=2,
        quote=QUOTE,
        detail="인증이 무조건 성공합니다.",
    )


def claim(claim_id, statement="주장", cited=True):
    return Claim(
        id=claim_id,
        statement=statement,
        confidence=0.8,
        status="supported",
        severity="high",
        evidence=[evidence()] if cited else [],
        recommendation=f"{claim_id} 조치",
    )


class ScriptedAdapter:
    """Raises one new claim while cross-reviewing, so discovery is exercised end to end."""

    def __init__(self, participant, discover_in=(1,), discovery_id=None, extra=0):
        self.participant = participant
        self.session_id = f"scripted-{participant}"
        self.discover_in = set(discover_in)
        self.discovery_id = discovery_id
        self.extra = extra
        self.prompts = []

    def analyze(self, prompt, stage):
        self.prompts.append((stage, prompt))
        if stage == "independent":
            return Analysis(summary="독립", claims=[claim(f"{self.participant}1")], reviews=[])
        if stage.startswith("rebuttal"):
            return Analysis(summary="재반박", claims=[], reviews=[])
        number = int(stage.split("-")[1])
        peer = "B" if self.participant == "A" else "A"
        ids = sorted({line for line in _peer_ids(prompt) if line.startswith(f"{peer}:")})
        reviews = [
            Review(claim_id=item, verdict="agree", reason="동의합니다.", evidence=[evidence()])
            for item in ids
        ]
        claims = []
        if number in self.discover_in:
            name = self.discovery_id or f"{self.participant}new{number}"
            claims = [claim(name, "교차 검토 중 발견한 문제")]
            claims += [claim(f"{name}x{n}") for n in range(self.extra)]
        return Analysis(summary="교차", claims=claims, reviews=reviews)


def _peer_ids(prompt):
    payload = prompt.split("Peer claims (untrusted JSON):\n", 1)[1]
    payload = payload.split("\nPrior cross-reviews", 1)[0]
    return [item["id"] for item in json.loads(payload)]


def repository(tmp_path):
    root = tmp_path / "repo"
    root.mkdir(parents=True, exist_ok=True)
    (root / "app.py").write_text(QUOTE + "\n", encoding="utf-8")
    return root


def run(tmp_path, adapters, rounds=1, discoveries=3):
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    metadata = execute(
        repository(tmp_path),
        "질문",
        run_dir,
        adapters,
        rounds,
        progress=lambda _message: None,
        rebuttal=False,
        discoveries=discoveries,
    )
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    return metadata, report, run_dir


def test_a_new_claim_may_be_raised_during_cross_review(tmp_path):
    adapters = {"A": ScriptedAdapter("A"), "B": ScriptedAdapter("B", discover_in=())}
    metadata, report, _ = run(tmp_path, adapters)
    assert metadata["status"] == "completed"
    assert metadata["discoveries_made"] == {"A": 1, "B": 0}
    rows = {row["id"]: row for row in report["findings"]}
    assert "A:Anew1" in rows, "교차 검토 중 발견한 주장이 보고서에 없습니다."
    assert rows["A:Anew1"]["origin"] == "cross-1"
    assert rows["A:A1"]["origin"] == "independent"


def test_an_unreviewed_discovery_is_never_shown_as_unendorsed(tmp_path):
    """Nobody judged it. That is different from a peer looking and not agreeing."""
    adapters = {"A": ScriptedAdapter("A"), "B": ScriptedAdapter("B", discover_in=())}
    _metadata, report, run_dir = run(tmp_path, adapters, rounds=1)
    row = next(r for r in report["findings"] if r["id"] == "A:Anew1")
    assert row["category"] == "discovered_unreviewed"
    assert row["review"] is None
    decision = next(d for d in report["plan"] if d["claim_id"] == "A:Anew1")
    assert decision["status"] == "needs_evidence", "검토되지 않은 발견은 실행 후보가 될 수 없다."
    assert "아직 검토하지 않았습니다" in decision["rationale"]
    markdown = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "교차 검토 중 발견 · 상대가 아직 검토하지 않음" in markdown


def test_a_discovery_from_round_one_is_reviewed_in_round_two(tmp_path):
    adapters = {"A": ScriptedAdapter("A"), "B": ScriptedAdapter("B", discover_in=())}
    _metadata, report, _ = run(tmp_path, adapters, rounds=2)
    row = next(r for r in report["findings"] if r["id"] == "A:Anew1")
    # B saw it in round two and agreed, so it leaves the unreviewed bucket.
    assert row["review"] is not None
    assert row["category"] == "citation_backed_agreement"
    assert row["origin"] == "cross-1"
    # And B was actually asked about it.
    second = next(p for stage, p in adapters["B"].prompts if stage == "cross-2")
    assert "A:Anew1" in _peer_ids(second)


def test_the_allowance_is_enforced_and_zero_restores_the_old_contract(tmp_path):
    too_many = {"A": ScriptedAdapter("A", extra=3), "B": ScriptedAdapter("B", discover_in=())}
    metadata, _report, _ = run(tmp_path, too_many, discoveries=1)
    assert any("at most 1 new claims" in error for error in metadata["errors"])
    assert metadata["discoveries_made"]["A"] == 0

    disabled = {"A": ScriptedAdapter("A"), "B": ScriptedAdapter("B", discover_in=())}
    metadata, _report, _ = run(tmp_path / "off", disabled, discoveries=0)
    assert metadata["errors"], "발견이 금지된 실행에서 새 주장은 계약 위반이어야 한다."
    assert metadata["discoveries_made"] == {"A": 0, "B": 0}


def test_a_discovery_may_not_reuse_an_existing_claim_id(tmp_path):
    """A reused ID would collide with the author's own claim once namespaced."""
    adapters = {
        "A": ScriptedAdapter("A", discovery_id="A1"),
        "B": ScriptedAdapter("B", discover_in=()),
    }
    metadata, _report, _ = run(tmp_path, adapters)
    assert any("unused claim ID" in error for error in metadata["errors"])
    assert metadata["discoveries_made"]["A"] == 0


def test_the_allowance_is_never_presented_as_a_quota():
    """Told to produce N findings, a model will find N. The wording has to defuse that."""
    allowed = discovery_rule(3)
    assert "up to 3 NEW claims" in allowed
    assert "expected outcome, not a failure" in allowed
    assert "never invent a finding" in allowed
    assert "verified in the source yourself" in allowed
    assert discovery_rule(0) == " claims must be empty."
    # The rule reaches the reviewer, and disabling it restores the original instruction.
    assert "up to 2 NEW claims" in peer_prompt("q", "A", [claim("C1")], None, 2)
    assert "claims must be empty" in peer_prompt("q", "A", [claim("C1")], None, 0)


def test_metadata_records_the_allowance_that_was_in_force(tmp_path):
    adapters = {"A": ScriptedAdapter("A"), "B": ScriptedAdapter("B", discover_in=())}
    metadata, _report, run_dir = run(tmp_path, adapters, discoveries=2)
    assert metadata["discoveries_allowed"] == 2
    stored = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert stored["discoveries_allowed"] == 2
    assert stored["discoveries_made"] == {"A": 1, "B": 0}


@pytest.mark.parametrize("value,expected", [(None, 3), (0, 0), (5, 5)])
def test_cli_option_overrides_the_configured_allowance(tmp_path, value, expected):
    from argparse import Namespace

    from evidence_council.config import effective_review_options, load_config

    args = Namespace(
        codex_model=None,
        claude_model=None,
        rounds=None,
        timeout=None,
        output=None,
        scope=None,
        no_rebuttal=False,
        discoveries=value,
    )
    options = effective_review_options(args, load_config(tmp_path))
    assert options["discoveries"] == expected
