"""Bounded local before/after evidence; never changes repository contents."""

import difflib
import hashlib
import subprocess
from pathlib import Path

from .storage import write_json


def snapshot(repository: Path, run_dir: Path) -> dict:
    result = subprocess.run(
        ["git", "-C", str(repository), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        check=True,
    )
    files, warnings, used = {}, [], 0
    names = sorted(set(result.stdout.decode("utf-8", errors="strict").split("\0")) - {""})
    if len(names) > 10000:
        raise ValueError("변경 확인 대상이 10,000개 파일을 초과합니다.")
    for name in names:
        path = repository / name
        resolved = path.resolve()
        if not resolved.is_relative_to(repository.resolve()) or resolved.is_relative_to(run_dir.resolve()):
            continue
        if path.is_symlink():
            warnings.append(f"{name}: 심볼릭 링크 내용 비교 제외")
            continue
        try:
            with path.open("rb") as handle:
                data = handle.read(2_000_001)
        except FileNotFoundError:
            continue
        except OSError:
            warnings.append(f"{name}: 파일을 읽을 수 없음")
            continue
        if len(data) > 2_000_000 or used + len(data) > 20_000_000:
            warnings.append(f"{name}: 크기 제한으로 내용 비교 제외")
            continue
        used += len(data)
        try:
            text = data.decode("utf-8") if b"\0" not in data else None
        except UnicodeError:
            text = None
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "text": text}
    return {"files": files, "warnings": warnings}


def comparison(before: dict, after: dict) -> dict:
    rows, budget = [], 100000
    for name in sorted(before["files"].keys() | after["files"].keys()):
        old, new = before["files"].get(name), after["files"].get(name)
        if old == new:
            continue
        # An unreadable/excluded file is not evidence of deletion or addition.
        if any(w.startswith(name + ":") for w in before["warnings"] + after["warnings"]):
            continue
        old_text, new_text = (old or {}).get("text", ""), (new or {}).get("text", "")
        patch = ""
        if old_text is not None and new_text is not None:
            patch = "".join(
                difflib.unified_diff(
                    old_text.splitlines(keepends=True),
                    new_text.splitlines(keepends=True),
                    fromfile="before/" + name,
                    tofile="after/" + name,
                )
            )
        limit = min(20000, budget)
        rows.append(
            {
                "path": name,
                "status": "added" if old is None else "deleted" if new is None else "modified",
                "before_hash": (old or {}).get("sha256"),
                "after_hash": (new or {}).get("sha256"),
                "diff": patch[:limit],
                "truncated": len(patch) > limit,
                "binary": old_text is None or new_text is None,
            }
        )
        budget -= min(len(patch), limit)
    return {"schema_version": 1, "files": rows, "warnings": before["warnings"] + after["warnings"]}


def save_comparison(repository: Path, run_dir: Path, before: dict) -> dict:
    result = comparison(before, snapshot(repository, run_dir))
    write_json(run_dir / "apply-changes.json", result)
    return result
