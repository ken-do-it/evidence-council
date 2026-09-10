"""User rulings on unresolved findings, and optional follow-up questions to both participants.

The review pipeline stays a batch process. Interaction happens afterwards by resuming each
participant's exact session, so a paused run never blocks a terminal or the dashboard.
"""

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from .adapters import Adapter
from .engine import RULES, scope_rule
from .evidence import check_evidence
from .models import Analysis, Evidence, UserRuling
from .report import markdown, plan
from .storage import write_json

RULING_CHOICES = ("accept", "reject", "defer")


def followup_prompt(claim_id, ruling, scope=None):
    return (
        RULES + "\nThe user reviewed the disagreement about the claim below and ruled on it. "
        "Answer their follow-up question about that one claim. Re-read the cited source first. "
        "claims, reviews and rebuttals must be empty; put your reply in answers with the exact "
        "claim ID. The user's ruling is a decision, not evidence; say so if it conflicts with "
        "what the source shows."
        + scope_rule(scope)
        + f"\nClaim ID:\n{claim_id}\nUser ruling:\n{ruling.ruling}\nUser note:\n{ruling.note}"
        + f"\nUser question:\n{ruling.question}"
    )


def load_report(directory: Path) -> dict:
    path = directory / "report.json"
    if not path.is_file():
        raise ValueError("report.json이 없어 결정할 항목을 읽을 수 없습니다.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
            raise TypeError("findings 목록이 없습니다.")
        return data
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        raise ValueError(f"report.json을 읽을 수 없습니다: {exc}") from exc


def load_rulings(directory: Path) -> dict[str, dict]:
    path = directory / "rulings.json"
    if not path.is_file():
        return {}
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        records = stored.get("rulings") if isinstance(stored, dict) else None
        if not isinstance(records, list):
            raise TypeError("최상위 rulings 목록이 없습니다.")
        return {r["claim_id"]: UserRuling.model_validate(r).model_dump() for r in records}
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"rulings.json을 읽을 수 없습니다: {exc}") from exc


def check_answer_evidence(repository, answers: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Hold follow-up answers to the same citation standard as every other claim."""
    if not repository:
        return answers
    root = Path(repository)
    for entries in answers.values():
        for answer in entries:
            answer["citation_checks"] = [
                check_evidence(root, Evidence.model_validate(item)) for item in answer["evidence"]
            ]
    return answers


def load_answers(directory: Path) -> dict[str, list[dict]]:
    # Only canonical `answers-*.json` files. Adapter artifacts (`followup-*-codex.json`,
    # `*.raw.json`) hold the same reply and would double-count or fail to parse.
    collected: dict[str, list[dict]] = {}
    for path in sorted(directory.glob("answers-*.json")):
        try:
            result = Analysis.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            continue
        for answer in result.answers:
            collected.setdefault(answer.claim_id, []).append(answer.model_dump())
    return collected


def current_plan(directory: Path) -> list[dict]:
    report = load_report(directory)
    answers = check_answer_evidence((report.get("metadata") or {}).get("repository"), load_answers(directory))
    return plan(report["findings"], load_rulings(directory), answers)


def unresolved(directory: Path) -> list[dict]:
    """Items the two participants could not settle and the user has not ruled on yet."""
    return [d for d in current_plan(directory) if d["status"] == "needs_user" and not d["ruling"]]


def rewrite(directory: Path) -> list[dict]:
    """Regenerate plan and report from stored findings plus rulings. Never calls a model."""
    report = load_report(directory)
    metadata = report.get("metadata") or {}
    rows = report["findings"]
    answers = check_answer_evidence(metadata.get("repository"), load_answers(directory))
    decisions = plan(rows, load_rulings(directory), answers)
    write_json(directory / "report.json", {"metadata": metadata, "findings": rows, "plan": decisions})
    write_json(directory / "plan.json", {"metadata": metadata, "plan": decisions})
    (directory / "report.md").write_text(markdown(metadata, rows, decisions), encoding="utf-8")
    return decisions


def ask_participants(directory, metadata, ruling, repository, timeout, progress=print):
    """Resume each participant's exact session and record its reply. Missing sessions are skipped."""
    providers = metadata.get("providers") or {}
    sessions = metadata.get("sessions") or {}
    models = metadata.get("requested_models") or {}
    slug = ruling.claim_id.replace(":", "-")
    stage = f"followup-{slug}"
    errors = []
    for participant in ("A", "B"):
        provider, session = providers.get(participant), sessions.get(participant)
        if provider not in {"codex", "claude"} or not session:
            errors.append(f"{participant}: 재개할 세션이 없어 추가 질문을 건너뜁니다.")
            continue
        try:
            UUID(session)
        except (ValueError, TypeError, AttributeError):
            errors.append(f"{participant}: 세션 ID 형식이 올바르지 않아 재개하지 않습니다.")
            continue
        progress(f"[추가 질문] Participant {participant}")
        try:
            adapter = Adapter(
                provider,
                repository,
                directory,
                timeout,
                participant=participant,
                model=models.get(participant),
            )
            adapter.session_id = session
            prompt = followup_prompt(ruling.claim_id, ruling, metadata.get("scope") or [])
            result = adapter.analyze(prompt, stage)
            if result.claims or result.reviews or result.rebuttals:
                raise ValueError("Follow-up answer must contain only answers.")
            if {a.claim_id for a in result.answers} != {ruling.claim_id}:
                raise ValueError("Follow-up answer must cover exactly the asked claim ID.")
            # Claude returns its result inside the raw envelope only, so persist it ourselves.
            write_json(directory / f"answers-{slug}-{participant}.json", result.model_dump())
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            errors.append(f"{participant}: {type(exc).__name__}: {exc}")
    return errors


def record_ruling(directory, claim_id, ruling, note, question, repository, timeout, progress=print):
    """Store one ruling, optionally ask both participants, then rewrite the plan."""
    if ruling not in RULING_CHOICES:
        raise ValueError(f"--ruling은 {', '.join(RULING_CHOICES)} 중 하나여야 합니다.")
    report = load_report(directory)
    if claim_id not in {row["id"] for row in report["findings"]}:
        raise ValueError(f"이 실행에 없는 주장 ID입니다: {claim_id}")
    candidate = next(item for item in current_plan(directory) if item["claim_id"] == claim_id)
    if candidate["status"] != "needs_user":
        raise ValueError("사용자 결정은 합의되지 않은 needs_user 항목에만 기록할 수 있습니다.")
    entry = UserRuling(
        claim_id=claim_id,
        ruling=ruling,
        note=note or "",
        question=question or "",
        decided_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    stored = load_rulings(directory)
    stored[claim_id] = entry.model_dump()
    write_json(directory / "rulings.json", {"rulings": list(stored.values())})
    errors = []
    if entry.question:
        # Answers belong to one question; drop replies to the question this one replaces.
        for stale in directory.glob(f"answers-{claim_id.replace(':', '-')}-*.json"):
            stale.unlink()
        metadata = report.get("metadata") or {}
        # The run recorded its own repository; --repo may point somewhere else entirely.
        recorded = metadata.get("repository")
        target = Path(recorded) if isinstance(recorded, str) and recorded else repository
        errors = ask_participants(directory, metadata, entry, target, timeout, progress)
    return rewrite(directory), errors
