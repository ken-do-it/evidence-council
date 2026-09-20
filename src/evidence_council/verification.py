"""Execute only user-configured argv commands and preserve their raw, bounded results."""

import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from .storage import write_json

OUTPUT_LIMIT = 20000


def _text(value):
    return (value or b"").decode("utf-8", errors="replace")[-OUTPUT_LIMIT:]


def run_commands(workspace: Path, run_dir: Path, commands: list[list[str]], timeout: int) -> dict:
    environment = os.environ.copy()
    source = workspace / "src"
    if source.is_dir():
        existing = environment.get("PYTHONPATH")
        environment["PYTHONPATH"] = str(source) + (os.pathsep + existing if existing else "")
    results = []
    for command in commands:
        started = time.monotonic()
        row = {
            "command": command,
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "timeout_seconds": timeout,
        }
        try:
            completed = subprocess.run(
                command,
                cwd=workspace,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout,
                shell=False,
                check=False,
                env=environment,
            )
            row.update(
                status="passed" if completed.returncode == 0 else "failed",
                exit_code=completed.returncode,
                stdout=_text(completed.stdout),
                stderr=_text(completed.stderr),
            )
        except subprocess.TimeoutExpired as exc:
            row.update(
                status="timeout",
                exit_code=None,
                stdout=_text(exc.stdout),
                stderr=_text(exc.stderr),
                error=f"제한 시간 {timeout}초를 초과했습니다.",
            )
        except OSError as exc:
            row.update(
                status="error",
                exit_code=None,
                stdout="",
                stderr="",
                error=f"{type(exc).__name__}: {exc}",
            )
        row["duration_ms"] = int((time.monotonic() - started) * 1000)
        results.append(row)
    payload = {
        "schema_version": 1,
        "source": "evidence-council",
        "workspace": "draft-workspace",
        "commands": results,
        "passed": bool(results) and all(row["status"] == "passed" for row in results),
    }
    write_json(run_dir / "verification.json", payload)
    return payload
