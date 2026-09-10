import json
import os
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
        assert 'approval_policy="never"' in calls[1]
        for call in calls:
            assert ('windows.sandbox="elevated"' in call) == (os.name == "nt")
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


@pytest.mark.parametrize("name", ["codex", "claude"])
@pytest.mark.parametrize("explicit_participants", [True, False])
def test_same_provider_artifacts_and_sessions_are_separate(
    tmp_path, monkeypatch, name, explicit_participants
):
    monkeypatch.setattr(adapters, "executable", lambda name: [name])
    sessions = {"first": str(uuid4()), "second": str(uuid4())}
    paths = []

    def fake(command, prompt, cwd, timeout, stdout_path, stderr_path):
        from pathlib import Path

        paths.extend([stdout_path, stderr_path])
        payload = {"summary": prompt, "claims": [], "reviews": []}
        stdout_path.write_text(prompt, encoding="utf-8")
        stderr_path.write_text(prompt, encoding="utf-8")
        if name == "codex":
            destination = Path(command[command.index("-o") + 1])
            paths.append(destination)
            destination.write_text(json.dumps(payload), encoding="utf-8")
            return json.dumps({"type": "thread.started", "thread_id": sessions[prompt]})
        return json.dumps(
            {"subtype": "success", "session_id": sessions[prompt], "structured_output": payload}
        )

    monkeypatch.setattr(adapters, "run_process", fake)
    first = Adapter(name, tmp_path, tmp_path, 10, **({"participant": "A"} if explicit_participants else {}))
    second = Adapter(name, tmp_path, tmp_path, 10, **({"participant": "B"} if explicit_participants else {}))
    first.analyze("first", "independent")
    original = {path: path.read_bytes() for path in paths}
    second.analyze("second", "independent")
    assert len(paths) == len(set(paths))
    assert all(path.read_bytes() == data for path, data in original.items())
    assert first.session_id == sessions["first"]
    assert second.session_id == sessions["second"]
    assert sessions["first"] in first.command(tmp_path / "next.json")
    assert sessions["second"] in second.command(tmp_path / "next2.json")


@pytest.mark.parametrize("participant", ["../outside", "A/B", "", "C:\\temp"])
def test_invalid_participant_path_rejected(tmp_path, participant):
    with pytest.raises(ValueError, match="participant"):
        Adapter("claude", tmp_path, tmp_path, 10, participant=participant)


@pytest.mark.parametrize("blocked", [True, False])
def test_empty_codex_result_with_policy_failure_is_not_success(tmp_path, monkeypatch, blocked):
    from pathlib import Path

    monkeypatch.setattr(adapters, "executable", lambda name: [name])

    def fake(command, prompt, cwd, timeout, stdout_path, stderr_path):
        Path(command[command.index("-o") + 1]).write_text(
            '{"summary":"No findings","claims":[],"reviews":[]}', encoding="utf-8"
        )
        stderr_path.write_text("rejected: blocked by policy" if blocked else "", encoding="utf-8")
        return json.dumps({"type": "thread.started", "thread_id": str(uuid4())})

    monkeypatch.setattr(adapters, "run_process", fake)
    adapter = Adapter("codex", tmp_path, tmp_path, 10)
    if blocked:
        with pytest.raises(ProviderError, match="access is unverified"):
            adapter.analyze("review", "independent")
    else:
        assert adapter.analyze("review", "independent").claims == []


@pytest.mark.parametrize("name,model", [("codex", "gpt-test"), ("claude", "sonnet")])
def test_requested_model_is_passed_as_single_argument(tmp_path, monkeypatch, name, model):
    monkeypatch.setattr(adapters, "executable", lambda provider: [provider])
    command = Adapter(name, tmp_path, tmp_path, 10, participant="A", model=model).command(
        tmp_path / "result.json"
    )
    index = command.index("--model")
    assert command[index + 1] == model


@pytest.mark.parametrize("model", ["", " ", "bad\nmodel", "bad\0model", "x" * 201])
def test_invalid_model_name_rejected(tmp_path, model):
    with pytest.raises(ValueError, match="model"):
        Adapter("codex", tmp_path, tmp_path, 10, model=model)


def test_schema_requires_every_property():
    """OpenAI structured outputs reject a schema whose `required` omits any property."""
    from evidence_council.models import Analysis, schema

    document = schema()
    for node in [document, *document.get("$defs", {}).values()]:
        if node.get("type") == "object" and node.get("properties"):
            assert set(node["required"]) == set(node["properties"]), node.get("title")
            assert node.get("additionalProperties") is False
    assert "rebuttals" in document["required"]
    assert "answers" in document["required"]
    # Parsing stays lenient so runs saved before those fields existed still load.
    old = Analysis.model_validate({"summary": "", "claims": [], "reviews": []})
    assert old.rebuttals == [] and old.answers == []
