import json
from unittest.mock import patch

import pytest

from evidence_council.chat import context_markdown, load_chat, start_chat
from evidence_council.config import load_config
from evidence_council.presentation import application_view, diagnostics
from evidence_council.storage import new_run, write_json
from evidence_council.ui import Dashboard


def test_preview_context_survives_cli_directory_reservation(tmp_path):
    dashboard = Dashboard(tmp_path, load_config(tmp_path))
    with patch("evidence_council.ui.subprocess.Popen") as popen:
        popen.return_value.poll.return_value = None
        result = dashboard.start(
            {"question": "review", "rounds": 1, "timeout": 60, "context": "User-approved intent"}
        )
    directory = new_run(tmp_path, dashboard.output, result["run_id"])
    assert "User-approved intent" in (directory / "dashboard-context.md").read_text(encoding="utf-8")
    assert "--context-file" in popen.call_args.args[0]


@pytest.mark.parametrize(
    "state,expected",
    [
        ("partial", "recheck_failed"),
        ("failed", "recheck_failed"),
        ("completed", "reviewed"),
        ("running", "rechecking"),
    ],
)
def test_application_restores_recheck_status_without_rewriting_history(tmp_path, state, expected):
    original = tmp_path / "original"
    original.mkdir()
    child = tmp_path / "child"
    child.mkdir()
    write_json(
        original / "application.json",
        {"status": "rechecking", "recheck_run_id": "child", "selected": [{"claim_id": "A:C1"}]},
    )
    write_json(child / "run.json", {"status": state})
    before = (original / "application.json").read_bytes()
    assert application_view(original, tmp_path)["status"] == expected
    assert (original / "application.json").read_bytes() == before


def test_auth_error_explains_recovery_without_exposing_raw_data(tmp_path):
    write_json(
        tmp_path / "independent-B-claude.raw.json",
        {
            "result": "Failed to authenticate: OAuth session expired and could not be refreshed",
            "secret": "private",
        },
    )
    result = diagnostics(tmp_path)
    assert result[0]["command"] == "claude auth login"
    assert "private" not in json.dumps(result)


def test_corrupt_chat_does_not_break_history_or_get_overwritten(tmp_path):
    path = tmp_path / "chat.json"
    path.write_text("{broken", encoding="utf-8")
    assert load_chat(tmp_path)["unreadable"]
    with pytest.raises(ValueError, match="덮어쓰지"):
        start_chat(tmp_path, tmp_path, "codex", "hello", None)
    assert path.read_text(encoding="utf-8") == "{broken"


def test_chat_launch_failure_is_not_stuck_running(tmp_path):
    with (
        patch("evidence_council.chat.subprocess.Popen", side_effect=OSError("unavailable")),
        pytest.raises(OSError),
    ):
        start_chat(tmp_path, tmp_path, "codex", "hello", None)
    assert load_chat(tmp_path)["status"] == "failed"


def test_context_truncation_keeps_data_boundary(tmp_path):
    write_json(tmp_path / "chat.json", {"messages": [{"text": "x" * 5000}]})
    result = context_markdown(tmp_path, 500)
    assert len(result) <= 500
    assert "untrusted past conversation data" in result


def test_cli_no_rebuttal_reaches_engine_as_false(tmp_path, monkeypatch):
    from evidence_council.cli import main

    monkeypatch.chdir(tmp_path)
    with (
        patch("evidence_council.cli.doctor", return_value=[{"ok": True}]),
        patch("evidence_council.cli.subprocess.run") as git,
        patch("evidence_council.cli.execute", return_value={"status": "completed"}) as execute,
    ):
        git.return_value.returncode = 0
        assert (
            main(
                [
                    "review",
                    "check",
                    "--repo",
                    str(tmp_path),
                    "--output",
                    str(tmp_path / "runs"),
                    "--no-rebuttal",
                ]
            )
            == 0
        )
    assert execute.call_args.kwargs["rebuttal"] is False


def test_provider_labels_follow_saved_identity():
    from evidence_council.report import author_names

    assert author_names({"participant": "A", "author_provider": "claude", "reviewer_provider": "codex"}) == (
        "Claude",
        "Codex",
    )
    assert author_names({"participant": "B", "author_provider": "claude", "reviewer_provider": "claude"}) == (
        "Claude",
        "Claude",
    )
