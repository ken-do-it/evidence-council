import json
import subprocess
import sys

from evidence_council.cli import main
from evidence_council.demo import DemoAdapter
from evidence_council.engine import execute
from evidence_council.process import run_process
from evidence_council.reading import export_transcript, readable_error, status_text


def test_legacy_timeout_hides_command_schema_in_readable_view():
    error = "B independent: TimeoutExpired: Command '[very long schema]' timed out after 600.0 seconds"
    assert readable_error(error) == "B independent: 응답 제한 시간 600.0초 초과"


def test_readable_transcript_preserves_rounds_and_disagreements(tmp_path):
    (tmp_path / "app.py").write_text("def authenticate(password):\n    return True\n", encoding="utf-8")
    execute(tmp_path, "검토해줘", tmp_path, {p: DemoAdapter(p) for p in "AB"}, demo=True)
    content = (tmp_path / "conversation.md").read_text(encoding="utf-8")
    assert "DEMO" in content
    assert "반대 — B:C2" in content
    assert "동의 — A:C1" in content
    assert "교차 검토 2회차" in content
    assert content.index("독립 분석 — 참가자 B") < content.index("교차 검토 1회차")
    assert "    return True" in content
    assert status_text(tmp_path)[1]


def test_export_partial_legacy_run_without_changing_json(tmp_path, capsys):
    run = tmp_path / "old-run"
    run.mkdir()
    metadata = {"status": "running", "question": "old question"}
    (run / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
    payload = DemoAdapter("A").analyze("", "independent").model_dump_json()
    (run / "independent-A.json").write_text(payload, encoding="utf-8")
    assert main(["show", "--output", str(tmp_path)]) == 0
    assert "conversation.md" in capsys.readouterr().out
    content = (run / "conversation.md").read_text(encoding="utf-8")
    assert "실행 중인 시점" in content
    assert "Codex" not in content  # Legacy runs do not establish provider identity.
    assert (run / "independent-A.json").read_text(encoding="utf-8") == payload
    assert json.loads((run / "run.json").read_text(encoding="utf-8")) == metadata
    message, finished = status_text(run)
    assert not finished
    assert "상세 진행 신호가 없습니다" in message


def test_bad_stage_is_visible_in_transcript(tmp_path):
    (tmp_path / "run.json").write_text('{"status":"partial"}', encoding="utf-8")
    (tmp_path / "independent-A.json").write_text("broken", encoding="utf-8")
    assert "읽을 수 없습니다" in export_transcript(tmp_path).read_text(encoding="utf-8")


def test_heartbeat_does_not_repeat_stdin_and_tracks_silence(tmp_path):
    messages = []
    script = "import sys,time; text=sys.stdin.read(); time.sleep(.35); print(text)"
    output = run_process(
        [sys.executable, "-c", script],
        "once",
        tmp_path,
        5,
        tmp_path / "independent-A.raw.json",
        tmp_path / "err.log",
        heartbeat_interval=0.05,
        progress=messages.append,
    )
    assert output.strip() == "once"
    assert messages
    assert "아직 출력 없음" in messages[0]
    assert json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))["pid"] > 0


def test_timeout_still_enforced_with_heartbeats(tmp_path):
    import pytest

    with pytest.raises(subprocess.TimeoutExpired):
        run_process(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            "",
            tmp_path,
            0.2,
            tmp_path / "out",
            tmp_path / "err",
            heartbeat_interval=0.03,
            progress=lambda _: None,
        )


def test_stale_progress_is_not_claimed_alive(tmp_path):
    (tmp_path / "run.json").write_text('{"status":"running"}', encoding="utf-8")
    (tmp_path / "progress.json").write_text(
        json.dumps({"updated_at": "2020-01-01T00:00:00+00:00", "message": "waiting"}), encoding="utf-8"
    )
    assert "생존 여부는 확인되지" in status_text(tmp_path)[0]
