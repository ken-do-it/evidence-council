"""Loopback-only dashboard for starting and reading reviews."""

import json
import secrets
import socket
import subprocess
import sys
import webbrowser
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from .applications import launch as launch_application
from .applications import load_application, prepare, publish_draft
from .chat import context_markdown, load_chat, start_chat
from .config import LoadedConfig, load_config, resolve_scope
from .dashboard import PAGE
from .decisions import record_ruling
from .followups import history as question_history
from .followups import start as start_question
from .presentation import application_view, diagnostics
from .storage import find_runs, write_json
from .transcripts import CONTEXT_WARNING, conversations, scan_text
from .usage import for_run as usage_for_run
from .usage import total as usage_total


class LocalDashboardServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Dashboard:
    def __init__(self, repository: Path, config: LoadedConfig):
        self.repository = repository.resolve()
        self.config = config
        self.config_path = config.path
        self.output = config.output
        self.token = secrets.token_urlsafe(24)
        self.jobs: dict[str, subprocess.Popen] = {}
        self.lock = Lock()

    def _launch_text(self, run_id: str) -> str:
        try:
            return (self.output / run_id / "launch.log").read_text(encoding="utf-8", errors="replace")[-8000:]
        except OSError:
            return ""

    def _directory(self, run_id: str) -> Path:
        if not isinstance(run_id, str) or not run_id or any(c in run_id for c in "/\\\0"):
            raise ValueError("실행 ID가 올바르지 않습니다.")
        path = (self.output / run_id).resolve()
        if path.parent != self.output.resolve() or not path.is_dir():
            raise ValueError("실행 폴더를 찾을 수 없습니다.")
        return path

    def state(self):
        self.config = load_config(self.repository, self.config_path)
        self.output = self.config.output
        runs = find_runs(self.output) if self.output.is_dir() else []
        known = {item["run_id"] for item in runs}
        with self.lock:
            jobs = []
            for run_id, process in self.jobs.items():
                returncode = process.poll()
                launch = self._launch_text(run_id)
                jobs.append(
                    {
                        "run_id": run_id,
                        "running": returncode is None,
                        "returncode": returncode,
                        "launch_error": launch if returncode not in (None, 0) else "",
                    }
                )
                existing = next((item for item in runs if item["run_id"] == run_id), None)
                if existing and existing["status"] == "unreadable":
                    existing.update(
                        status="running" if returncode is None else "failed",
                        question="검토 시작 단계",
                        errors=0 if returncode is None else 1,
                        inspection_error=None,
                    )
                if run_id not in known:
                    runs.insert(
                        0,
                        {
                            "run_id": run_id,
                            "status": "running" if returncode is None else "failed",
                            "created_at": "",
                            "repository": str(self.repository),
                            "question": "검토 시작 단계",
                            "rounds_completed": 0,
                            "demo": False,
                            "errors": 0 if returncode is None else 1,
                            "stop_reason": "launch_failure" if returncode not in (None, 0) else None,
                            "path": str(self.output / run_id),
                            "inspection_error": None,
                        },
                    )
        return {
            "config": self.config.values.model_dump(),
            "repository": str(self.repository),
            "chat": load_chat(self.output),
            "runs": runs,
            "jobs": jobs,
        }

    def run(self, run_id: str):
        matches = [item for item in self.state()["runs"] if item["run_id"] == run_id]
        path = Path(matches[0]["path"]) if matches else self.output / run_id
        if path.resolve().parent != self.output.resolve():
            raise ValueError("실행 경로가 출력 폴더 밖입니다.")
        result = {
            "run_id": run_id,
            "metadata": {},
            "report": [],
            "plan": [],
            "application": None,
            "progress": None,
            "launch_error": "",
        }
        for name, key in (
            ("run.json", "metadata"),
            ("report.json", "report"),
            ("progress.json", "progress"),
        ):
            file = path / name
            if file.is_file():
                result[key] = json.loads(file.read_text(encoding="utf-8"))
        if isinstance(result["report"], dict):
            envelope = result["report"]
            result["metadata"] = envelope.get("metadata") or result["metadata"]
            result["plan"] = envelope.get("plan") or []
            result["report"] = envelope.get("findings") or []
        elif not isinstance(result["report"], list):
            result["report"] = []
        if not isinstance(result["plan"], list):
            result["plan"] = []
        try:
            result["application"] = application_view(path, self.output)
        except (OSError, ValueError, json.JSONDecodeError):
            result["application"] = {"status": "failed", "error": "수정 상태를 읽을 수 없습니다."}
        result["launch_error"] = self._launch_text(run_id) if not result["metadata"] else ""
        result["questions"] = question_history(path)
        result["diagnostics"] = diagnostics(path)
        result["context"] = ""
        try:
            result["context"] = (path / "dashboard-context.md").read_text(encoding="utf-8")[:40000]
        except OSError:
            pass
        result["ledger"] = ""
        try:
            result["ledger"] = (path / "ledger.md").read_text(encoding="utf-8")[:40000]
        except OSError:
            pass
        # Runs recorded before usage tracking still have it in their raw output.
        if result["metadata"] and not (result["metadata"].get("usage_total") or {}).get("calls"):
            records = usage_for_run(path, result["metadata"])
            if records:
                result["metadata"]["usage"] = records
                result["metadata"]["usage_total"] = usage_total(records)
        result["context_warnings"] = []
        try:
            stored = json.loads((path / "context-warnings.json").read_text(encoding="utf-8"))
            result["context_warnings"] = stored.get("warnings") or []
        except (OSError, ValueError):
            pass
        result["source_run_id"] = None
        for item in self.state()["runs"]:
            candidate = Path(item["path"])
            if candidate.resolve().parent != self.output.resolve():
                continue
            try:
                parent = load_application(candidate)
            except (OSError, ValueError):
                continue
            if parent and parent.get("recheck_run_id") == run_id:
                result["source_run_id"] = item["run_id"]
                break
        return result

    def prepare_application(self, data):
        run_id = data.get("run_id")
        claim_ids = data.get("claim_ids")
        if (
            not isinstance(run_id, str)
            or not isinstance(claim_ids, list)
            or not all(isinstance(item, str) for item in claim_ids)
        ):
            raise ValueError("실행과 적용 항목을 올바르게 선택하세요.")
        directory = self._directory(run_id)
        return prepare(
            directory,
            claim_ids,
            self.config.values.verification_commands,
            self.config.values.verification_timeout,
        )

    def launch_application(self, data):
        run_id = data.get("run_id")
        if not isinstance(run_id, str):
            raise ValueError("실행을 올바르게 선택하세요.")  # noqa: TRY004
        directory = self._directory(run_id)
        report = self.run(run_id)
        model = ((report.get("metadata") or {}).get("requested_models") or {}).get("A")
        return launch_application(directory, self.repository, model)

    def publish_draft(self, data):
        with self.lock:
            return publish_draft(self._directory(data.get("run_id")), self.repository, data.get("patch_hash"))

    def recheck_application(self, data):
        run_id = data.get("run_id")
        directory = self._directory(run_id)
        application = application_view(directory, self.output)
        if not application or application.get("status") not in {
            "applied_needs_review",
            "recheck_failed",
            "reviewed",
        }:
            raise ValueError("코드 수정이 완료된 항목만 재검토할 수 있습니다.")
        actions = "; ".join(item["action"] for item in application.get("selected") or [])
        result = self.start(
            {
                "question": "승인하여 적용한 변경을 다시 검토해줘. 실제 코드와 테스트를 확인하고, "
                f"수정이 올바른지 판단해줘. 적용 항목: {actions}",
                "rounds": self.config.values.rounds,
                "timeout": self.config.values.timeout,
                "scope": ",".join(
                    name
                    for name in (application.get("changed_files") or application.get("files") or [])
                    if (self.repository / name).is_file()
                ),
            }
        )
        application = load_application(directory)
        application.update(
            status="rechecking",
            recheck_run_id=result["run_id"],
            updated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        write_json(directory / "application.json", application)
        return {**application, **result}

    def decide(self, data):
        directory = self._directory(data.get("run_id"))
        decisions, errors = record_ruling(
            directory,
            data.get("claim_id"),
            data.get("ruling"),
            str(data.get("note") or "")[:2000],
            "",
            self.repository,
            300,
        )
        return {"plan": decisions, "errors": errors}

    def ask(self, data):
        directory = self._directory(data.get("run_id"))
        with self.lock:
            return start_question(
                directory,
                self.repository,
                data.get("claim_id"),
                data.get("question"),
                min(self.config.values.timeout, 900),
            )

    def chat(self, data):
        provider = data.get("provider")
        model = self.config.values.codex_model if provider == "codex" else self.config.values.claude_model
        return start_chat(self.output, self.repository, provider, data.get("text"), model)

    def scan(self, data):
        """Warn before anything is sent. Known shapes only: no warning never means no secret."""
        text = data.get("text")
        if not isinstance(text, str) or len(text) > 40000:
            raise ValueError("검토 배경은 40000자 이내로 입력하세요.")
        return {"warnings": scan_text(text)}

    def start(self, data):
        question = data.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > 12000:
            raise ValueError("질문은 1~12000자로 입력하세요.")
        rounds, timeout = data.get("rounds"), data.get("timeout")
        if rounds not in (1, 2) or not isinstance(timeout, int) or not 1 <= timeout <= 7200:
            raise ValueError("교차 검토 또는 제한 시간 값이 올바르지 않습니다.")
        context = data.get("context", "")
        if not isinstance(context, str) or len(context) > 40000:
            raise ValueError("검토 배경은 40000자 이내로 입력하세요.")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        run_id = f"{stamp}-{uuid4().hex[:12]}"
        command = [
            sys.executable,
            "-m",
            "evidence_council",
            "review",
            question,
            "--repo",
            str(self.repository),
            "--output",
            str(self.output),
            "--rounds",
            str(rounds),
            "--timeout",
            str(timeout),
            "--run-id",
            run_id,
        ]
        for flag, key in (("--codex-model", "codex_model"), ("--claude-model", "claude_model")):
            value = data.get(key)
            if value is not None:
                if not isinstance(value, str) or len(value) > 100:
                    raise ValueError("모델 이름이 올바르지 않습니다.")
                if value.strip():
                    command += [flag, value.strip()]
        scope = data.get("scope") or ""
        if not isinstance(scope, str) or len(scope) > 2000:
            raise ValueError("검토 범위 값이 올바르지 않습니다.")
        entries = [part.strip() for part in scope.replace("\n", ",").split(",") if part.strip()]
        for entry in resolve_scope(self.repository, entries):
            command += ["--scope", entry]
        run_directory = self.output / run_id
        run_directory.mkdir(parents=True, exist_ok=False)
        if context or data.get("include_chat"):
            context_file = run_directory / "dashboard-context.md"
            body = context + ("\n" + context_markdown(self.output) if data.get("include_chat") else "")
            context_file.write_text(
                "Past project context and conversation. " + CONTEXT_WARNING + "\n" + body,
                encoding="utf-8",
            )
            # Secondary defence, same detector as --intent. The preview dialog warns before
            # this point; this is the durable record of what actually left the machine.
            write_json(
                run_directory / "context-warnings.json",
                {
                    "warnings": scan_text(body),
                    "characters": len(body),
                    "scanned_at": datetime.now(UTC).isoformat(timespec="seconds"),
                },
            )
            command += ["--context-file", str(context_file)]
        launch_log = (run_directory / "launch.log").open("w", encoding="utf-8")
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=launch_log,
                stderr=subprocess.STDOUT,
                shell=False,
                creationflags=creationflags,
            )
        finally:
            launch_log.close()
        with self.lock:
            self.jobs[run_id] = process
        return {"run_id": run_id}


def handler_for(app: Dashboard):
    class Handler(BaseHTTPRequestHandler):
        def valid_host(self):
            host = self.headers.get("Host", "").partition(":")[0].strip("[]").lower()
            return host in {"127.0.0.1", "localhost"}

        def valid_origin(self):
            origin = self.headers.get("Origin")
            if not origin:
                return True
            return origin in {
                f"http://127.0.0.1:{self.server.server_port}",
                f"http://localhost:{self.server.server_port}",
            }

        def valid_token(self):
            return self.headers.get("X-Evidence-Token") == app.token

        def send_json(self, value, status=200):
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.valid_host():
                return self.send_json({"error": "로컬 호스트 요청만 허용됩니다."}, 403)
            parsed = urlparse(self.path)
            try:
                if parsed.path == "/":
                    body = PAGE.replace("__TOKEN__", app.token).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header(
                        "Content-Security-Policy",
                        "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
                    )
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(body)
                elif not self.valid_token():
                    self.send_json({"error": "요청 토큰이 올바르지 않습니다."}, 403)
                elif parsed.path == "/api/state":
                    self.send_json(app.state())
                elif parsed.path == "/api/run":
                    self.send_json(app.run(parse_qs(parsed.query).get("id", [""])[0]))
                else:
                    self.send_json({"error": "찾을 수 없습니다."}, 404)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                self.send_json({"error": str(exc)}, 400)

        def do_POST(self):
            if not self.valid_host() or not self.valid_origin() or not self.valid_token():
                return self.send_json({"error": "요청 토큰이 올바르지 않습니다."}, 403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if (
                    self.path
                    not in {
                        "/api/review",
                        "/api/prepare",
                        "/api/apply",
                        "/api/publish",
                        "/api/recheck",
                        "/api/decide",
                        "/api/chat",
                        "/api/ask",
                        "/api/scan",
                        "/api/conversations",
                    }
                    or not 0 < length <= 200000
                ):
                    raise ValueError("잘못된 요청입니다.")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("JSON 객체를 보내세요.")  # noqa: TRY004
                if self.path == "/api/review":
                    result = app.start(data)
                elif self.path == "/api/prepare":
                    result = app.prepare_application(data)
                elif self.path == "/api/apply":
                    result = app.launch_application(data)
                elif self.path == "/api/publish":
                    result = app.publish_draft(data)
                elif self.path == "/api/recheck":
                    result = app.recheck_application(data)
                elif self.path == "/api/ask":
                    result = app.ask(data)
                elif self.path == "/api/decide":
                    result = app.decide(data)
                elif self.path == "/api/conversations":
                    result = conversations(app.repository, data.get("id"))
                elif self.path == "/api/scan":
                    result = app.scan(data)
                else:
                    result = app.chat(data)
                self.send_json(result)
            except (ValueError, json.JSONDecodeError, OSError) as exc:
                self.send_json({"error": str(exc)}, 400)

        def log_message(self, format, *args):
            return

    return Handler


def serve(repository: Path, config: LoadedConfig, port=8765, open_browser=True):
    app = Dashboard(repository, config)
    server = LocalDashboardServer(("127.0.0.1", port), handler_for(app))
    url = f"http://127.0.0.1:{server.server_port}"
    print(f"대시보드: {url}", flush=True)
    print("종료: Ctrl+C", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        server.server_close()
