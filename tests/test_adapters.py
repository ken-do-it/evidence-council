import json
import subprocess
import sys
from uuid import uuid4

import pytest
from pydantic import ValidationError

from evidence_council import adapters
from evidence_council.adapters import Adapter
from evidence_council.models import Analysis
from evidence_council.process import ProviderError, run_process


@pytest.mark.parametrize("name", ["codex", "claude"])
def test_structured_output_and_exact_resume(tmp_path, monkeypatch, name):
    session = str(uuid4())
    payload = {"summary": "ok", "claims": [], "reviews": []}
    monkeypatch.setattr(adapters, "executable", lambda name: [name])
    calls = []

    def fake(command, prompt, cwd, timeout, stdout_path, stderr_path):
        calls.append(command)
        if name == "codex":
            destination = command[command.index("-o") + 1]
            from pathlib import Path

            Path(destination).write_text(json.dumps(payload), encoding="utf-8")
            return json.dumps({"type": "thread.started", "thread_id": session})
        return json.dumps({"subtype": "success", "session_id": session, "structured_output": payload})

    monkeypatch.setattr(adapters, "run_process", fake)
    adapter = Adapter(name, tmp_path, tmp_path, 10)
    assert adapter.analyze("untrusted & input", "independent").summary == "ok"
    adapter.analyze("next", "cross-1")
    assert session in calls[1]
    assert not any(flag in calls[1] for flag in ["--last", "--continue"])
    assert "untrusted & input" not in calls[0]
    if name == "codex":
        assert 'sandbox_mode="read-only"' in calls[1]
    else:
        assert calls[0][calls[0].index("--tools") + 1] == "Read,Grep,Glob"
        assert "--safe-mode" in calls[0]


def test_claude_error_envelope_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(adapters, "executable", lambda name: [name])
    monkeypatch.setattr(adapters, "run_process", lambda *a: '{"is_error":true,"subtype":"error"}')
    with pytest.raises(ProviderError):
        Adapter("claude", tmp_path, tmp_path, 10).analyze("test", "independent")


def test_schema_rejects_extra_fields():
    with pytest.raises(ValidationError):
        Analysis.model_validate({"summary": "", "claims": [], "reviews": [], "secret": "x"})


def test_process_stdin_not_shell_interpreted(tmp_path):
    prompt = '$(echo nope) & special | " quoted 한글'
    command = [sys.executable, "-c", "import sys; print(sys.stdin.read())"]
    result = run_process(command, prompt, tmp_path, 5, tmp_path / "out", tmp_path / "err")
    assert result.strip() == prompt


def test_process_timeout(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        run_process(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            "",
            tmp_path,
            1,
            tmp_path / "out",
            tmp_path / "err",
        )


@pytest.mark.parametrize("raw", ["[]", "null", "not json"])
def test_bad_envelope_rejected(tmp_path, monkeypatch, raw):
    monkeypatch.setattr(adapters, "executable", lambda name: [name])
    monkeypatch.setattr(adapters, "run_process", lambda *a: raw)
    with pytest.raises((ProviderError, ValueError)):
        Adapter("claude", tmp_path, tmp_path, 10).analyze("test", "independent")


def test_session_switch_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(adapters, "executable", lambda name: [name])
    payload = {
        "subtype": "success",
        "session_id": str(uuid4()),
        "structured_output": {"summary": "", "claims": [], "reviews": []},
    }
    monkeypatch.setattr(adapters, "run_process", lambda *a: json.dumps(payload))
    adapter = Adapter("claude", tmp_path, tmp_path, 10)
    adapter.session_id = str(uuid4())
    with pytest.raises(ProviderError, match="different session"):
        adapter.analyze("test", "cross-1")
