import json
import os
import re
import time
from pathlib import Path
from uuid import UUID, uuid4

from . import usage
from .models import Analysis, schema
from .process import ProviderError, executable, run_process


class Adapter:
    def __init__(
        self,
        name: str,
        repository: Path,
        run_dir: Path,
        timeout: int,
        *,
        participant: str | None = None,
        model: str | None = None,
    ):
        if name not in {"codex", "claude"}:
            raise ValueError("Unsupported provider")
        self.participant = participant if participant is not None else uuid4().hex
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.participant):
            raise ValueError("Invalid participant ID")
        if model is not None and (not model.strip() or len(model) > 200 or any(c in model for c in "\r\n\0")):
            raise ValueError("Invalid model name")
        self.name, self.repository, self.run_dir, self.timeout = name, repository, run_dir, timeout
        self.model = model
        self.session_id: str | None = None
        # One entry per attempt. `calls` inside it counts provider-reported turns,
        # so a failed call stays visible with 0 billable turns instead of disappearing.
        self.usage: list[dict] = []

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
            if os.name == "nt":
                # --ignore-user-config also drops the native Windows sandbox selection.
                # Select the stronger backend explicitly; do not widen filesystem permissions.
                command += ["-c", 'windows.sandbox="elevated"']
            if self.model:
                command += ["--model", self.model]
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
        if self.model:
            command += ["--model", self.model]
        if self.session_id:
            command += ["--resume", self.session_id]
        return command

    def _record_usage(self, stage: str, raw: str, seconds: float) -> None:
        """Best effort: a call that consumed tokens must be recorded even if parsing fails."""
        try:
            if self.name == "codex":
                record = usage.from_codex_events(raw)
            else:
                record = usage.from_claude_envelope(json.loads(raw))
        except (ValueError, TypeError):
            record = usage.blank()
        record.update(
            stage=stage,
            participant=self.participant,
            provider=self.name,
            requested_model=self.model,
            wall_ms=int(seconds * 1000),
        )
        self.usage.append(record)

    def analyze(self, prompt: str, stage: str) -> Analysis:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", stage):
            raise ValueError("Invalid stage ID")
        prefix = f"{stage}-{self.participant}-{self.name}"
        destination = self.run_dir / f"{prefix}.json"
        started = time.monotonic()
        try:
            raw = run_process(
                self.command(destination),
                prompt,
                self.repository,
                self.timeout,
                self.run_dir / f"{prefix}.raw.json",
                self.run_dir / f"{prefix}.stderr.log",
            )
        except BaseException:
            # A timeout or a non-zero exit still consumed budget; record the attempt.
            self._record_usage(stage, "", time.monotonic() - started)
            raise
        self._record_usage(stage, raw, time.monotonic() - started)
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
            stderr_path = self.run_dir / f"{prefix}.stderr.log"
            if not analysis.claims and not analysis.reviews and stderr_path.is_file():
                with stderr_path.open("r", encoding="utf-8", errors="replace") as diagnostic:
                    blocked = any("blocked by policy" in line for line in diagnostic)
                if blocked:
                    raise ProviderError(
                        "Codex returned no findings after a command was blocked by policy. "
                        "Repository access is unverified; inspect the sandbox configuration and stderr log."
                    )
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
