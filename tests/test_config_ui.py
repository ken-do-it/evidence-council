import json
import subprocess
from argparse import Namespace
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from evidence_council.config import effective_review_options, load_config
from evidence_council.ui import Dashboard


def test_project_config_and_cli_precedence(tmp_path):
    config = tmp_path / "evidence-council.toml"
    config.write_text(
        '[review]\ncodex_model="configured"\nclaude_model="sonnet"\nrounds=1\ntimeout=700\n'
        'output="reviews"\nscope=["src"]\n',
        encoding="utf-8",
    )
    loaded = load_config(tmp_path)
    args = Namespace(
        codex_model="override",
        claude_model=None,
        rounds=None,
        timeout=30,
        output=None,
        scope=None,
        no_rebuttal=False,
        rebuttal=None,
    )
    options = effective_review_options(args, loaded)
    assert options["codex_model"] == "override"
    assert options["claude_model"] == "sonnet"
    assert options["rounds"] == 1
    assert options["timeout"] == 30
    assert options["output"] == (tmp_path / "reviews").resolve()
    assert options["scope"] == ["src"]
    args.scope = ["tests"]
    assert effective_review_options(args, loaded)["scope"] == ["tests"]
    assert effective_review_options(args, loaded)["rebuttal"] is True
    args.rebuttal = False
    assert effective_review_options(args, loaded)["rebuttal"] is False
    args.rebuttal = True
    loaded.values.rebuttal = False
    assert effective_review_options(args, loaded)["rebuttal"] is True
    # Reading past sessions is CLI-only: a config file must never be able to turn it on.
    assert "intent" not in effective_review_options(args, loaded)
    assert not hasattr(loaded.values, "intent")
    sneaky = tmp_path / "intent.toml"
    sneaky.write_text("[review]\nintent=true\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(tmp_path, sneaky)


def test_invalid_or_missing_explicit_config_is_clear(tmp_path):
    with pytest.raises(ValueError, match="찾을 수 없습니다"):
        load_config(tmp_path, tmp_path / "missing.toml")
    (tmp_path / "evidence-council.toml").write_text("[review]\nunknown=true", encoding="utf-8")
    with pytest.raises(ValueError, match="unknown"):
        load_config(tmp_path)


def test_verification_commands_are_explicit_argument_arrays(tmp_path):
    (tmp_path / "evidence-council.toml").write_text(
        '[review]\nverification_commands=[["python", "-m", "pytest", "-q"]]\nverification_timeout=45\n',
        encoding="utf-8",
    )
    loaded = load_config(tmp_path)
    assert loaded.values.verification_commands == [["python", "-m", "pytest", "-q"]]
    assert loaded.values.verification_timeout == 45

    (tmp_path / "evidence-council.toml").write_text(
        '[review]\nverification_commands=[["python", "bad\\nargument"]]\n', encoding="utf-8"
    )
    with pytest.raises((ValueError, ValidationError)):
        load_config(tmp_path)


def test_dashboard_starts_review_with_argument_array(tmp_path):
    (tmp_path / "evidence-council.toml").write_text('[review]\noutput=".aireview"\n', encoding="utf-8")
    dashboard = Dashboard(tmp_path, load_config(tmp_path))
    with patch("evidence_council.ui.subprocess.Popen") as popen:
        popen.return_value.poll.return_value = None
        result = dashboard.start(
            {
                "question": "검토해줘",
                "codex_model": "gpt-test",
                "claude_model": "sonnet",
                "rounds": 1,
                "timeout": 60,
            }
        )
    command = popen.call_args.args[0]
    assert command[:3] == [command[0], "-m", "evidence_council"]
    assert "--codex-model" in command
    assert "--run-id" in command
    assert result["run_id"].startswith("20")
    assert popen.call_args.kwargs["shell"] is False


def test_dashboard_rejects_invalid_values(tmp_path):
    dashboard = Dashboard(tmp_path, load_config(tmp_path))
    with pytest.raises(ValueError):
        dashboard.start({"question": "", "rounds": 1, "timeout": 30})
    with pytest.raises(ValueError):
        dashboard.start({"question": "ok", "rounds": 3, "timeout": 30})


def test_dashboard_unwraps_report_envelope(tmp_path):
    dashboard = Dashboard(tmp_path, load_config(tmp_path))
    run_id = "20260909T120000Z-abcdef123456"
    run = dashboard.output / run_id
    run.mkdir(parents=True)
    metadata = {"run_id": run_id, "status": "failed", "question": "q"}
    (run / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
    (run / "report.json").write_text(
        json.dumps({"metadata": metadata, "findings": [{"id": "A:x"}]}), encoding="utf-8"
    )
    result = dashboard.run(run_id)
    assert result["metadata"]["status"] == "failed"
    assert result["report"] == [{"id": "A:x"}]


def test_dashboard_serves_the_plan_and_survives_a_missing_one(tmp_path):
    dashboard = Dashboard(tmp_path, load_config(tmp_path))
    run_id = "20260909T130000Z-abcdef123456"
    run = dashboard.output / run_id
    run.mkdir(parents=True)
    metadata = {"run_id": run_id, "status": "completed", "question": "q"}
    (run / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
    decision = {
        "claim_id": "A:C1",
        "status": "needs_user",
        "severity": "high",
        "action": "결정 필요",
        "rationale": "두 참가자가 합의하지 못했습니다.",
        "evidence_matched": 1,
        "evidence_total": 2,
    }
    (run / "report.json").write_text(
        json.dumps({"metadata": metadata, "findings": [{"id": "A:C1"}], "plan": [decision]}),
        encoding="utf-8",
    )
    assert dashboard.run(run_id)["plan"] == [decision]
    # Runs written before the plan existed must still open.
    (run / "report.json").write_text(
        json.dumps({"metadata": metadata, "findings": [{"id": "A:C1"}]}), encoding="utf-8"
    )
    assert dashboard.run(run_id)["plan"] == []


def test_intent_preview_does_not_send_and_send_requires_the_second_flag(tmp_path, capsys):
    """Past conversations leave the machine only after the user has seen intent.md."""
    from evidence_council.cli import main

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    sessions = tmp_path / "sessions" / "d"
    sessions.mkdir(parents=True)
    (sessions / "rollout-a.jsonl").write_text(
        "\n".join(
            json.dumps(record, ensure_ascii=False)
            for record in (
                {"type": "session_meta", "payload": {"cwd": str(repo), "id": "a"}},
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": "인증을 단순화하자"}],
                    },
                },
            )
        ),
        encoding="utf-8",
    )
    git_ok = SimpleNamespace(returncode=0, stdout=str(repo), stderr="")
    with (
        patch.dict("os.environ", {"CODEX_HOME": str(tmp_path / "sessions" / "..")}),
        patch("evidence_council.cli.subprocess.run", return_value=git_ok),
        patch("evidence_council.cli.doctor", return_value=[{"provider": "x", "ok": True}]),
        patch("evidence_council.cli.execute") as execute,
    ):
        assert main(["review", "질문", "--repo", str(repo), "--intent"]) == 0
        assert not execute.called, "미리보기 단계에서 모델을 호출해서는 안 됩니다."
    out = capsys.readouterr().out
    assert "아무것도 전송하지 않았습니다" in out
    assert "--intent --intent-send" in out


def test_dashboard_passes_scope_and_keeps_launch_output(tmp_path):
    (tmp_path / "evidence-council.toml").write_text('[review]\noutput=".aireview"\n', encoding="utf-8")
    (tmp_path / "src").mkdir()
    dashboard = Dashboard(tmp_path, load_config(tmp_path))
    with patch("evidence_council.ui.subprocess.Popen") as popen:
        popen.return_value.poll.return_value = None
        result = dashboard.start({"question": "검토해줘", "rounds": 1, "timeout": 60, "scope": "src, src"})
    command = popen.call_args.args[0]
    assert command.count("--scope") == 1, "중복 경로는 한 번만 전달되어야 합니다."
    assert command[command.index("--scope") + 1] == "src"
    # A start-up failure happens before run.json exists, so its output must not go to DEVNULL.
    assert popen.call_args.kwargs["stdout"] is not subprocess.DEVNULL
    assert (dashboard.output / result["run_id"] / "launch.log").is_file()


def test_dashboard_rejects_a_scope_outside_the_repository(tmp_path):
    dashboard = Dashboard(tmp_path, load_config(tmp_path))
    with patch("evidence_council.ui.subprocess.Popen") as popen:
        for bad in ("../outside", "missing", str(tmp_path / "src")):
            with pytest.raises(ValueError):
                dashboard.start({"question": "q", "rounds": 1, "timeout": 60, "scope": bad})
    assert not popen.called, "잘못된 범위로 하위 프로세스를 띄우면 안 됩니다."


def test_progress_card_is_gated_on_a_running_status(tmp_path):
    """progress.json outlives the run, so a finished run must not show a live signal."""
    from evidence_council.ui import PAGE

    # The renderer is browser code; this pins the guard rather than exercising it.
    assert "if(d.progress&&m.status==='running')" in PAGE

    # The API still hands progress over so `status` and diagnostics keep working.
    dashboard = Dashboard(tmp_path, load_config(tmp_path))
    run_id = "20260909T140000Z-abcdef123456"
    run = dashboard.output / run_id
    run.mkdir(parents=True)
    metadata = {"run_id": run_id, "status": "completed", "question": "q"}
    (run / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
    (run / "progress.json").write_text(
        json.dumps({"message": "[대기] 마지막 신호", "updated_at": "2026-09-09T14:00:00+00:00"}),
        encoding="utf-8",
    )
    served = dashboard.run(run_id)
    assert served["progress"]["message"] == "[대기] 마지막 신호"
    assert served["metadata"]["status"] == "completed"


def test_dashboard_explains_locked_history_and_auto_selects_latest():
    from evidence_council.ui import PAGE

    assert "Windows 권한 때문에 내용을 읽을 수 없습니다" in PAGE
    assert "if(!selected&&readable.length)" in PAGE
    assert "제안됨 · 아직 적용 안 됨" in PAGE
    assert "Evidence Council은 코드를 자동으로 수정하지 않습니다" in PAGE
    assert "선택한 제안 수정 계획 확인" in PAGE
    assert "별도 작업공간에서 수정안 만들기" in PAGE
    assert "변경 내용 승인 및 원본에 반영" in PAGE
    assert "두 AI에게 변경 재검토 요청" in PAGE
    assert "현재 프로젝트" in PAGE
    assert "다크 모드" in PAGE
    assert "AI 대화" in PAGE
    assert "채택" in PAGE and "기각" in PAGE and "보류" in PAGE
