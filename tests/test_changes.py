import subprocess

from evidence_council.changes import comparison, snapshot
from evidence_council.presentation import application_view
from evidence_council.storage import write_json


def test_snapshot_detects_further_edits_to_already_dirty_file(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    source = repo / "code.py"
    source.write_text("original\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "code.py"], check=True)
    source.write_text("user edit\n", encoding="utf-8")
    run = repo / "output"
    run.mkdir()
    before = snapshot(repo, run)
    source.write_text("user edit\nAI edit\n", encoding="utf-8")
    (run / "generated.json").write_text("{}")
    result = comparison(before, snapshot(repo, run))
    assert len(result["files"]) == 1
    row = result["files"][0]
    assert row["path"] == "code.py"
    assert "+AI edit" in row["diff"]
    assert "-original" not in row["diff"]


def test_added_deleted_binary_and_limits():
    def file(text, digest):
        return {"text": text, "sha256": digest}

    before = {"files": {"deleted": file("gone\n", "a"), "binary": file(None, "b")}, "warnings": []}
    after = {"files": {"added": file("new\n" * 10000, "c"), "binary": file(None, "d")}, "warnings": []}
    rows = {r["path"]: r for r in comparison(before, after)["files"]}
    assert rows["added"]["status"] == "added" and rows["added"]["truncated"]
    assert len(rows["added"]["diff"]) <= 20000
    assert rows["deleted"]["status"] == "deleted"
    assert rows["binary"]["binary"]


def test_unreadable_file_is_not_reported_as_deleted():
    before = {"files": {"private": {"sha256": "x", "text": "data"}}, "warnings": []}
    after = {"files": {}, "warnings": ["private: 파일을 읽을 수 없음"]}
    assert comparison(before, after)["files"] == []


def test_saved_changes_survive_dashboard_reload(tmp_path):
    write_json(tmp_path / "application.json", {"status": "failed"})
    write_json(tmp_path / "apply-changes.json", {"schema_version": 1, "files": [{"path": "code.py"}]})
    assert application_view(tmp_path, tmp_path)["changes"]["files"][0]["path"] == "code.py"
