import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from platformdirs import user_data_path


def write_json(path: Path, data: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def new_run(repository: Path, output: Path | None) -> Path:
    digest = hashlib.sha256(os.path.normcase(str(repository.resolve())).encode()).hexdigest()[:16]
    base = (
        output.resolve() if output else user_data_path("evidence-council", appauthor=False) / "runs" / digest
    )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = base / f"{stamp}-{uuid4().hex[:12]}"
    path.mkdir(parents=True, mode=0o700)
    return path
