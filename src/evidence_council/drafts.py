"""Isolated edit drafts and explicit, conflict-checked publication of a sealed patch."""

import hashlib
import json
import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .changes import comparison, snapshot
from .storage import write_json


def git(directory, *args):
    return subprocess.run(
        [
            "git",
            "-c",
            "core.autocrlf=false",
            "-c",
            "core.quotePath=false",
            "-c",
            "core.hooksPath=" + str(directory / ".git" / "disabled-hooks"),
            "-C",
            str(directory),
            *args,
        ],
        capture_output=True,
        check=True,
    ).stdout


def safe_file(root, name):
    parts = PurePosixPath(name).parts
    if (
        PurePosixPath(name).is_absolute()
        or not parts
        or any(p in {".", "..", ".git", ".codex", ".agents"} for p in parts)
        or ":" in name
        or "\\" in name
    ):
        raise ValueError(f"반영할 수 없는 경로입니다: {name}")
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError(f"저장소 밖의 파일 또는 링크입니다: {name}")
    for parent in path.parents:
        if parent == root:
            break
        if parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction()):
            raise ValueError(f"링크 경로는 반영할 수 없습니다: {name}")
    return path


def digest(path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create(repository, run_dir):
    before = snapshot(repository, run_dir)
    if before["warnings"]:
        raise ValueError("완전한 수정 복사본을 만들 수 없습니다: " + "; ".join(before["warnings"][:5]))
    workspace = run_dir / "draft-workspace"
    workspace.mkdir(exist_ok=False)
    for name, item in before["files"].items():
        # Copy project configuration too, but Git metadata is never copied.
        source = repository / name
        target = workspace / name
        if not target.resolve().is_relative_to(workspace.resolve()):
            raise ValueError("복사 경로가 작업공간을 벗어납니다.")
        if digest(source) != item["sha256"]:
            raise ValueError("복사 중 원본 파일이 바뀌었습니다. 새 검토에서 다시 시작하세요.")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if digest(target) != item["sha256"]:
            raise ValueError("복사 중 파일 내용이 바뀌었습니다.")
    git(workspace, "init")
    git(workspace, "add", "--all")
    git(
        workspace,
        "-c",
        "user.name=Evidence Council",
        "-c",
        "user.email=local@localhost",
        "-c",
        "commit.gpgSign=false",
        "commit",
        "--allow-empty",
        "-m",
        "Draft baseline",
    )
    write_json(run_dir / "draft-before.json", before)
    write_json(
        run_dir / "draft-state.json", {"baseline": git(workspace, "rev-parse", "HEAD").decode().strip()}
    )
    return workspace


def seal(run_dir):
    workspace = run_dir / "draft-workspace"
    before = json.loads((run_dir / "draft-before.json").read_text(encoding="utf-8"))
    after = snapshot(workspace, run_dir / "not-a-workspace-path")
    changes = comparison(before, after)
    if changes["warnings"]:
        raise ValueError("수정안에 비교할 수 없는 파일이 있습니다: " + "; ".join(changes["warnings"][:5]))
    if any(row["binary"] or row["truncated"] for row in changes["files"]):
        raise ValueError("바이너리 또는 표시 한도를 넘는 수정안은 현재 화면에서 반영할 수 없습니다.")
    for row in changes["files"]:
        safe_file(workspace, row["path"])
    state = json.loads((run_dir / "draft-state.json").read_text(encoding="utf-8"))
    git(workspace, "add", "--all")
    patch = git(
        workspace, "diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv", state["baseline"], "--"
    )
    names = (
        git(workspace, "diff", "--cached", "--name-only", "-z", state["baseline"], "--").decode().split("\0")
    )
    if set(names) - {""} != {row["path"] for row in changes["files"]}:
        raise ValueError("내용 비교와 Git 변경 목록이 다릅니다. 파일 권한 변경 등을 직접 확인하세요.")
    (run_dir / "draft.patch").write_bytes(patch)
    patch_hash = hashlib.sha256(patch).hexdigest()
    state.update(patch_hash=patch_hash, changes=changes)
    write_json(run_dir / "draft-state.json", state)
    write_json(run_dir / "apply-changes.json", changes)
    return state


def publish(repository, run_dir, expected_hash):
    state = json.loads((run_dir / "draft-state.json").read_text(encoding="utf-8"))
    patch = (run_dir / "draft.patch").read_bytes()
    if (
        not expected_hash
        or expected_hash != state.get("patch_hash")
        or hashlib.sha256(patch).hexdigest() != expected_hash
    ):
        raise ValueError("미리본 수정안과 현재 수정안이 다릅니다. 다시 확인하세요.")
    rows = state["changes"]["files"]
    if not rows:
        raise ValueError("원본에 반영할 변경이 없습니다.")
    for row in rows:
        path = safe_file(repository, row["path"])
        if digest(path) != row["before_hash"]:
            raise ValueError(
                f"원본이 변경되어 덮어쓰지 않았습니다: {row['path']}. 새 검토에서 다시 시작하세요."
            )
    # No --reject: Git checks the entire patch and refuses ordinary conflicts as a unit.
    for extra in (["--check"], []):
        subprocess.run(
            ["git", "-C", str(repository), "apply", "--binary", "--whitespace=nowarn", *extra, "-"],
            input=patch,
            capture_output=True,
            check=True,
        )
    for row in rows:
        if digest(safe_file(repository, row["path"])) != row["after_hash"]:
            raise RuntimeError("반영 후 파일 내용이 예상과 다릅니다. 수동 확인이 필요합니다.")
    return state["changes"]


@contextmanager
def publication_lock(repository):
    directory = Path(git(repository, "rev-parse", "--absolute-git-dir").decode().strip())
    with (directory / "evidence-council-publish.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
