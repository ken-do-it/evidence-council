import json
import subprocess
from unittest.mock import patch

import pytest
from test_applications import make_review

from evidence_council import drafts
from evidence_council.applications import prepare, publish_draft, worker


def build(tmp_path, fail=False):
    repo, run = make_review(tmp_path)
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    (repo / "keep.txt").write_text("user changes\n", encoding="utf-8")
    prepare(run, ["A:C1"])

    def edit(command, prompt, workspace, *args, **kwargs):
        assert workspace != repo
        (workspace / "app.py").write_text("value = 2\n", encoding="utf-8")
        (workspace / "new.py").write_text("new = True\n", encoding="utf-8")
        if fail:
            raise RuntimeError("model stopped")
        return json.dumps(
            {"type": "item.completed", "item": {"type": "agent_message", "text": "draft summary"}}
        )

    with (
        patch("evidence_council.applications.executable", return_value=["codex"]),
        patch("evidence_council.applications.run_process", side_effect=edit),
    ):
        code = worker(run)
    manifest = json.loads((run / "application.json").read_text(encoding="utf-8"))
    return repo, run, manifest, code


def test_draft_keeps_original_until_explicit_publish(tmp_path):
    repo, run, manifest, code = build(tmp_path)
    assert code == 0 and manifest["status"] == "draft_ready"
    assert (repo / "app.py").read_text() == "value = 1\n"
    assert not (repo / "new.py").exists()
    assert (run / "apply-summary.md").read_text() == "draft summary"
    published = publish_draft(run, repo, manifest["patch_hash"])
    assert published["status"] == "applied_needs_review"
    assert (repo / "app.py").read_text() == "value = 2\n"
    assert (repo / "new.py").exists()
    assert (repo / "keep.txt").read_text() == "user changes\n"
    with pytest.raises(ValueError, match="수정안"):
        publish_draft(run, repo, manifest["patch_hash"])


def test_conflict_preserves_all_original_files(tmp_path):
    repo, run, manifest, _ = build(tmp_path)
    (repo / "app.py").write_text("new user edit\n", encoding="utf-8")
    with pytest.raises(ValueError, match="원본이 변경"):
        publish_draft(run, repo, manifest["patch_hash"])
    assert (repo / "app.py").read_text() == "new user edit\n"
    assert not (repo / "new.py").exists()


def test_failed_model_only_leaves_changes_in_draft(tmp_path):
    repo, run, manifest, code = build(tmp_path, fail=True)
    assert code == 1 and manifest["status"] == "draft_failed"
    assert (repo / "app.py").read_text() == "value = 1\n"
    with pytest.raises(ValueError):
        publish_draft(run, repo, "invalid")


def test_tampered_patch_cannot_be_published(tmp_path):
    repo, run, manifest, _ = build(tmp_path)
    with (run / "draft.patch").open("ab") as handle:
        handle.write(b"changed")
    with pytest.raises(ValueError, match="수정안"):
        publish_draft(run, repo, manifest["patch_hash"])
    assert (repo / "app.py").read_text() == "value = 1\n"


def test_revoked_proposal_cannot_be_published(tmp_path):
    repo, run, manifest, _ = build(tmp_path)
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    report["findings"][0]["category"] = "unverified"
    (run / "report.json").write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="상태가 변경"):
        publish_draft(run, repo, manifest["patch_hash"])
    assert (repo / "app.py").read_text() == "value = 1\n"


@pytest.mark.parametrize(
    "name", ["../outside", "/absolute", "C:/outside", ".git/config", ".codex/settings", "a\\b"]
)
def test_publication_rejects_unsafe_paths(tmp_path, name):
    with pytest.raises(ValueError):
        drafts.safe_file(tmp_path, name)
