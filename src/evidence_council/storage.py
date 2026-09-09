import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from platformdirs import user_data_path
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class RunSummary(BaseModel):
    """Validate fields consumed by listing without rejecting newer metadata fields."""

    model_config = ConfigDict(strict=True, extra="ignore")
    run_id: str = ""
    status: str = "unknown"
    created_at: str = ""
    repository: str = ""
    question: str = ""
    rounds_completed: int = Field(default=0, ge=0)
    demo: bool = False
    errors: list[str] = Field(default_factory=list)
    stop_reason: str | None = None


def write_json(path: Path, data: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def runs_root() -> Path:
    return user_data_path("evidence-council", appauthor=False) / "runs"


def run_base(repository: Path, output: Path | None) -> Path:
    if output:
        return output.resolve()
    digest = hashlib.sha256(os.path.normcase(str(repository.resolve())).encode()).hexdigest()[:16]
    return runs_root() / digest


def new_run(repository: Path, output: Path | None) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = run_base(repository, output) / f"{stamp}-{uuid4().hex[:12]}"
    path.mkdir(parents=True, mode=0o700)
    return path


def find_runs(base: Path) -> list[dict]:
    """Collect run.json summaries under base. Unreadable runs are listed, never hidden."""
    records = []
    # One level under an --output directory, two under the per-repository default root.
    for pattern in ("*/run.json", "*/*/run.json"):
        for path in sorted(base.glob(pattern)):
            inspection_error = None
            try:
                summary = RunSummary.model_validate_json(path.read_text(encoding="utf-8"))
            except ValidationError as exc:
                fields = {".".join(map(str, error["loc"])) or "JSON" for error in exc.errors()}
                inspection_error = "Invalid run metadata: " + ", ".join(sorted(fields))
                summary = RunSummary(status="unreadable")
            except (OSError, UnicodeError) as exc:
                inspection_error = f"Cannot read run metadata: {type(exc).__name__}"
                summary = RunSummary(status="unreadable")
            data = summary.model_dump()
            records.append(
                {
                    "run_id": data.get("run_id") or path.parent.name,
                    "status": data.get("status") or "unknown",
                    "created_at": data.get("created_at") or "",
                    "repository": data.get("repository") or "",
                    "question": data.get("question") or "",
                    "rounds_completed": data.get("rounds_completed") or 0,
                    "demo": bool(data.get("demo")),
                    "errors": len(data.get("errors") or []),
                    "stop_reason": data.get("stop_reason"),
                    "path": str(path.parent),
                    "inspection_error": inspection_error,
                }
            )
    records.sort(key=lambda record: (record["created_at"], record["run_id"]), reverse=True)
    return records
