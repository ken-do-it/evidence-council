import json
import os
import sys

from evidence_council.verification import run_commands


def test_verification_records_real_exit_codes_and_output(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    result = run_commands(
        tmp_path,
        run,
        [
            [sys.executable, "-c", "print('verified')"],
            [sys.executable, "-c", "import sys; print('broken'); sys.exit(3)"],
        ],
        10,
    )
    assert result["passed"] is False
    assert [row["exit_code"] for row in result["commands"]] == [0, 3]
    assert result["commands"][0]["status"] == "passed"
    assert "verified" in result["commands"][0]["stdout"]
    assert json.loads((run / "verification.json").read_text()) == result


def test_verification_never_uses_a_shell(tmp_path, monkeypatch):
    calls = []
    (tmp_path / "src").mkdir()

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return type("Done", (), {"returncode": 0, "stdout": b"", "stderr": b""})()

    monkeypatch.setattr("evidence_council.verification.subprocess.run", fake_run)
    run_commands(tmp_path, tmp_path, [["tool", "$(unsafe)"]], 5)
    assert calls[0][0] == ["tool", "$(unsafe)"]
    assert calls[0][1]["shell"] is False
    assert calls[0][1]["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(tmp_path / "src")
