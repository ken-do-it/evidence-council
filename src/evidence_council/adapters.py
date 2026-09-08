import json
from pathlib import Path
from uuid import UUID

from .models import Analysis, schema
from .process import ProviderError, executable, run_process


class Adapter:
    def __init__(self, name: str, repository: Path, run_dir: Path, timeout: int):
        self.name, self.repository, self.run_dir, self.timeout = name, repository, run_dir, timeout
        self.session_id: str | None = None

    def command(self, destination: Path) -> list[str]:
        if self.name == "codex":
            command = executable("codex") + [
                "exec",
                "--ignore-user-config",
                "--ignore-rules",
                "-c",
                'approval_policy="never"',
                "-c",
                'sandbox_mode="read-only"',
                "--json",
                "--output-schema",
                str(self.run_dir / "schema.json"),
                "-o",
                str(destination),
            ]
            if self.session_id:
                command += ["resume", self.session_id, "-"]
            else:
                command += ["--sandbox", "read-only", "-"]
            return command
        command = executable("claude") + [
            "-p",
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(schema(), separators=(",", ":")),
            "--tools",
            "Read,Grep,Glob",
            "--allowedTools",
            "Read,Grep,Glob",
            "--permission-mode",
            "dontAsk",
            "--safe-mode",
            "--strict-mcp-config",
            "--mcp-config",
            '{"mcpServers":{}}',
            "--disable-slash-commands",
            "--no-chrome",
        ]
        if self.session_id:
            command += ["--resume", self.session_id]
        return command

    def analyze(self, prompt: str, stage: str) -> Analysis:
        destination = self.run_dir / f"{stage}-{self.name}.json"
        raw = run_process(
            self.command(destination),
            prompt,
            self.repository,
            self.timeout,
            self.run_dir / f"{stage}-{self.name}.raw.json",
            self.run_dir / f"{stage}-{self.name}.stderr.log",
        )
        if self.name == "codex":
            session = None
            for line in raw.splitlines():
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ProviderError("Invalid Codex event object.")
                if event.get("type") == "thread.started":
                    session = event.get("thread_id")
                if event.get("type") in {"error", "turn.failed"}:
                    raise ProviderError("Codex reported a failed turn; inspect raw output.")
            if not destination.is_file():
                raise ProviderError("Codex produced no structured result.")
            analysis = Analysis.model_validate_json(destination.read_text(encoding="utf-8"))
        else:
            envelope = json.loads(raw)
            if not isinstance(envelope, dict):
                raise ProviderError("Invalid Claude result envelope.")
            if envelope.get("is_error") or envelope.get("subtype") != "success":
                raise ProviderError("Claude reported a failed turn; inspect raw output.")
            session = envelope.get("session_id")
            analysis = Analysis.model_validate(envelope.get("structured_output"))
        if not session:
            raise ProviderError(f"{self.name} did not return a session ID; refusing ambiguous continuation.")
        try:
            UUID(session)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ProviderError("Invalid provider session ID.") from exc
        if self.session_id and session != self.session_id:
            raise ProviderError("Provider resumed a different session.")
        self.session_id = session
        return analysis
