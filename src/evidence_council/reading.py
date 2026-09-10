"""Readable projections of saved results; never calls a model."""

import json
import re
from pathlib import Path
from uuid import uuid4

from .models import Analysis
from .storage import RunSummary, find_runs, run_base

STATES = {
    "running": "진행 중",
    "completed": "완료",
    "partial": "부분 완료",
    "failed": "실패",
    "cancelled": "취소",
}
VERDICTS = {"agree": "동의", "disagree": "반대", "uncertain": "판단 유보"}
STANCES = {"concede": "철회", "hold": "유지", "revise": "부분 수정"}


def stages_in(directory: Path) -> list[str]:
    """Derive stages from the saved files so extra rounds are never silently dropped."""
    rounds = set()
    for path in directory.glob("cross-*-[AB].json"):
        parts = path.stem.split("-")
        if len(parts) == 3 and parts[1].isdigit():
            rounds.add(int(parts[1]))
    for path in directory.glob("rebuttal-*-[AB].json"):
        parts = path.stem.split("-")
        if len(parts) == 3 and parts[1].isdigit():
            rounds.add(int(parts[1]))
    stages = ["independent"]
    for number in sorted(rounds):
        stages += [f"cross-{number}", f"rebuttal-{number}"]
    return stages


def stage_title(stage: str) -> str:
    if stage == "independent":
        return "독립 분석"
    kind, number = stage.split("-")
    return ("교차 검토" if kind == "cross" else "재반박") + f" {number}회차"


def readable_error(error: str) -> str:
    if "TimeoutExpired:" in error:
        match = re.search(r"timed out after ([\d.]+) seconds", error)
        if match:
            return error.split("TimeoutExpired:", 1)[0] + f"응답 제한 시간 {match[1]}초 초과"
    return error


def resolve_run(directory: Path | None, output: Path | None, repository: Path) -> Path:
    if directory:
        path = directory.resolve()
        if not (path / "run.json").is_file():
            raise ValueError("실행 폴더 안에 run.json이 없습니다.")
        return path
    records = find_runs(run_base(repository, output))
    if not records:
        raise ValueError("실행 기록이 없습니다. --output 또는 실행 폴더를 지정하세요.")
    return Path(records[0]["path"])


def read_metadata(directory):
    data = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    RunSummary.model_validate(data)
    return data


def evidence_lines(items):
    lines = []
    for evidence in items:
        lines += [
            f"- 근거: {evidence.source} · {evidence.line_start}–{evidence.line_end}행",
            f"  설명: {evidence.detail}",
            "",
        ]
        # Indented code preserves literal quotations, including Markdown fences.
        lines += ["    " + line for line in evidence.quote.splitlines()]
        lines += [""]
    return lines


def export_transcript(directory: Path) -> Path:
    metadata = read_metadata(directory)
    lines = [
        "# 분석·교차 검토 대화록",
        "",
        f"상태: {STATES.get(metadata.get('status'), metadata.get('status', '미상'))}",
        "",
        "## 요청",
        "",
        metadata.get("question", ""),
        "",
        (
            "> 저장된 구조화 응답을 순서대로 펼친 문서입니다. 모델의 내부 사고 과정이나 전체 CLI "
            "대화 기록은 아닙니다. 인용은 모델이 제시한 것이며 검사 결과는 report.md를 확인하세요."
        ),
        "",
    ]
    if metadata.get("demo"):
        lines += ["> DEMO: 사전 작성한 가상 응답입니다.", ""]
    providers = metadata.get("providers", {})
    models = metadata.get("requested_models", {})
    titles = {}
    count = 0
    for stage in stages_in(directory):
        for participant in ("A", "B"):
            path = directory / f"{stage}-{participant}.json"
            if not path.exists():
                continue
            phase = stage_title(stage)
            provider = providers.get(participant) if isinstance(providers, dict) else None
            author = f"참가자 {participant}" + (f" · {provider}" if isinstance(provider, str) else "")
            model = models.get(participant) if isinstance(models, dict) else None
            if isinstance(model, str):
                author += f" · {model}"
            lines += [f"## {phase} — {author}", ""]
            try:
                result = Analysis.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                lines += [f"이 단계의 파일을 읽을 수 없습니다 ({type(exc).__name__}).", ""]
                continue
            count += 1
            lines += [result.summary, ""]
            for claim in result.claims:
                key = f"{participant}:{claim.id}"
                titles[key] = claim.statement
                lines += [
                    f"### {key}",
                    "",
                    claim.statement,
                    "",
                    (
                        f"심각도: {claim.severity} · 모델 자기 평가: {claim.status} "
                        f"· 신뢰도: {claim.confidence:.2f}"
                    ),
                    "",
                ]
                lines += evidence_lines(claim.evidence)
                lines += [f"개선 제안: {claim.recommendation}", ""]
            for review in result.reviews:
                lines += [
                    f"### {VERDICTS[review.verdict]} — {review.claim_id}",
                    "",
                    "검토 대상: " + titles.get(review.claim_id, "원 주장 파일을 확인하세요."),
                    "",
                    review.reason,
                    "",
                ]
                lines += evidence_lines(review.evidence)
            for answer in result.rebuttals:
                lines += [
                    f"### 재반박 {STANCES[answer.stance]} — {answer.claim_id}",
                    "",
                    "원 주장: " + titles.get(answer.claim_id, "원 주장 파일을 확인하세요."),
                    "",
                    answer.reason,
                    "",
                ]
                lines += evidence_lines(answer.evidence)
    if not count:
        lines += ["아직 완료된 분석이 없습니다.", ""]
    if metadata.get("status") == "running":
        lines += ["> 실행 중인 시점의 기록입니다. 완료된 단계만 표시합니다.", ""]
    for error in metadata.get("errors", []):
        lines += ["실행 오류: " + readable_error(error), ""]
    destination = directory / "conversation.md"
    temporary = destination.with_suffix(f".{uuid4().hex}.tmp")
    temporary.write_text("\n".join(lines), encoding="utf-8")
    temporary.replace(destination)
    return destination


def status_text(directory: Path) -> tuple[str, bool]:
    metadata = read_metadata(directory)
    state = metadata.get("status", "unknown")
    lines = [
        f"실행: {directory.name}",
        f"상태: {STATES.get(state, state)}",
        f"완료된 교차 검토: {metadata.get('rounds_completed', 0)}회",
    ]
    current = metadata.get("current_stage")
    if current and state == "running":
        lines.append(f"현재 단계: {current}")
    progress_path = directory / "progress.json"
    if state == "running" and progress_path.is_file():
        try:
            from datetime import UTC, datetime

            progress = json.loads(progress_path.read_text(encoding="utf-8"))
            age = max(0, (datetime.now(UTC) - datetime.fromisoformat(progress["updated_at"])).total_seconds())
            lines += [progress["message"], f"진행 신호 갱신: {age:.0f}초 전"]
            if age > 30:
                lines.append("진행 신호가 오래되었습니다. 프로세스 생존 여부는 확인되지 않았습니다.")
        except (OSError, ValueError, TypeError, KeyError):
            lines.append("진행 신호를 읽을 수 없습니다.")
    elif state == "running":
        lines.append("상세 진행 신호가 없습니다. 이전 버전 실행이거나 단계 전환 중일 수 있습니다.")
    lines += [f"오류: {len(metadata.get('errors', []))}건", f"결과 폴더: {directory}"]
    return "\n".join(lines), state != "running"
