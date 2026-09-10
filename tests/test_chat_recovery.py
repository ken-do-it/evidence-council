import json
import subprocess
import sys
from unittest.mock import patch

from evidence_council.chat import chat_path, load_chat, start_chat, worker
from evidence_council.process import process_alive
from evidence_council.storage import write_json


def envelope(**extra):
    return json.dumps({"subtype": "success", "is_error": False, "result": "답변", **extra})


def queued(tmp_path, provider="claude"):
    write_json(
        chat_path(tmp_path),
        {
            "status": "running",
            "sessions": {},
            "messages": [{"role": "user", "provider": provider, "text": "질문", "at": "now"}],
        },
    )


def test_missing_session_id_is_recorded_not_crashed(tmp_path):
    """A provider that returns no session used to raise TypeError and leave chat.json running."""
    queued(tmp_path)
    with (
        patch("evidence_council.chat.executable", return_value=["claude"]),
        patch("evidence_council.chat.run_process", return_value=envelope(session_id=None)),
    ):
        assert worker(tmp_path, tmp_path, "claude") == 1
    chat = load_chat(tmp_path)
    assert chat["status"] == "failed"
    assert "세션 ID" in chat["error"]
    # The user's own turn must survive the failure so the retry has something to send.
    assert chat["messages"][-1]["text"] == "질문"


def test_malformed_codex_event_line_is_recorded_not_crashed(tmp_path):
    queued(tmp_path, "codex")
    with (
        patch("evidence_council.chat.executable", return_value=["codex"]),
        patch("evidence_council.chat.run_process", return_value='"unexpected string"'),
    ):
        assert worker(tmp_path, tmp_path, "codex") == 1
    assert load_chat(tmp_path)["status"] == "failed"


def test_dead_worker_does_not_block_chat_forever(tmp_path):
    """chat.json cannot record its own kill, so a confirmed dead PID has to clear it."""
    queued(tmp_path)
    write_json(tmp_path / "chat-worker.json", {"pid": 4242})
    with patch("evidence_council.chat.process_alive", return_value=True):
        assert load_chat(tmp_path)["status"] == "running"
    with patch("evidence_council.chat.process_alive", return_value=None):
        assert load_chat(tmp_path)["status"] == "running", "알 수 없는 상태는 실행 중으로 둔다."
    with patch("evidence_council.chat.process_alive", return_value=False):
        chat = load_chat(tmp_path)
        assert chat["status"] == "failed"
        assert chat["messages"][-1]["text"] == "질문"
    # And a cleared status must actually let the next message through.
    with (
        patch("evidence_council.chat.process_alive", return_value=False),
        patch("evidence_council.chat.subprocess.Popen") as popen,
    ):
        popen.return_value.pid = 999
        start_chat(tmp_path, tmp_path, "claude", "다시 질문", None)
    assert json.loads((tmp_path / "chat-worker.json").read_text(encoding="utf-8"))["pid"] == 999


def test_stale_pid_is_cleared_before_the_new_worker_starts(tmp_path):
    """A leftover PID from an earlier chat must never be read as this worker being dead."""
    write_json(tmp_path / "chat-worker.json", {"pid": 4242})
    with patch("evidence_council.chat.subprocess.Popen", side_effect=OSError("nope")):
        try:
            start_chat(tmp_path, tmp_path, "claude", "질문", None)
        except OSError:
            pass
    assert json.loads((tmp_path / "chat-worker.json").read_text(encoding="utf-8"))["pid"] is None


def test_damaged_history_is_never_overwritten_by_the_worker(tmp_path):
    """start_chat already refuses to clobber a damaged history; the worker must match it."""
    chat_path(tmp_path).write_text("{ truncated", encoding="utf-8")
    with (
        patch("evidence_council.chat.executable", return_value=["claude"]),
        patch("evidence_council.chat.run_process", return_value=envelope(session_id=None)),
    ):
        assert worker(tmp_path, tmp_path, "claude") == 1
    assert chat_path(tmp_path).read_text(encoding="utf-8") == "{ truncated"


def test_process_alive_reports_a_finished_process_as_dead():
    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    finished.wait()
    assert process_alive(finished.pid) is False
    assert process_alive(None) is None
    assert process_alive(-1) is None
