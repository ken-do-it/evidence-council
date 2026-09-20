"""Read-only dashboard projections; stored model results are never rewritten here."""

import json
from pathlib import Path


def read_object(path: Path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def application_view(directory: Path, output: Path):
    app = read_object(directory / "application.json")
    if not app:
        return None
    result = dict(app)
    result["changes"] = read_object(directory / "apply-changes.json")
    result["verification"] = read_object(directory / "verification.json")
    child_id = app.get("recheck_run_id")
    if app.get("status") == "rechecking" and isinstance(child_id, str):
        child = (output / child_id).resolve()
        if child.parent == output.resolve():
            metadata = read_object(child / "run.json")
            state = metadata.get("status")
            result["recheck_status"] = state or "unknown"
            if state == "completed":
                result["status"] = "reviewed"
            elif state in {"partial", "failed", "cancelled"}:
                result["status"] = "recheck_failed"
    try:
        result["summary"] = (directory / "apply-summary.md").read_text(encoding="utf-8")[:20000]
    except OSError:
        result["summary"] = ""
    return result


def diagnostics(directory: Path):
    notices = []
    # Recognize specific failures without exposing raw tool output or credentials in the UI.
    for file in directory.glob("*-claude.raw.json"):
        try:
            if file.stat().st_size > 1000000:
                continue
        except OSError:
            continue
        envelope = read_object(file)
        message = str(envelope.get("result", "")).lower()
        if "oauth session expired" in message or "failed to authenticate" in message:
            notices.append(
                {
                    "title": "Claude 재로그인이 필요합니다",
                    "message": "로그인 세션이 만료되어 Claude 분석을 시작하지 못했습니다. 터미널에서 로그인한 뒤 재검토하세요.",
                    "command": "claude auth login",
                }
            )
        elif "usage limit" in message or "rate limit" in message:
            notices.append(
                {
                    "title": "Claude 사용량 한도에 도달했습니다",
                    "message": "한도가 회복된 뒤 재검토하세요. 기존 코드와 완료된 결과는 보존됩니다.",
                    "command": "",
                }
            )
    return list({item["title"]: item for item in notices}.values())
