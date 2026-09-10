import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from .storage import write_json


class ProviderError(RuntimeError):
    pass


def print_progress(message):
    try:
        print(message, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(message.encode(encoding, errors="backslashreplace").decode(encoding), flush=True)


def executable(name: str) -> list[str]:
    resolved = shutil.which(name)
    if not resolved:
        raise ProviderError(f"{name} CLI not found. Install it and log in separately.")
    path = Path(resolved)
    if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat", ".ps1"}:
        # Never pass untrusted prompts through cmd.exe or PowerShell shims.
        if name == "claude":
            native = path.parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
            script = path.parent / "node_modules/@anthropic-ai/claude-code/cli.js"
        else:
            native = path.parent / "node_modules/@openai/codex/bin/codex.exe"
            script = path.parent / "node_modules/@openai/codex/bin/codex.js"
        if native.is_file():
            return [str(native)]
        node = shutil.which("node")
        if node and script.is_file():
            return [node, str(script)]
        raise ProviderError(f"Cannot safely resolve {name} shell shim; install a native CLI.")
    return [str(path)]


def process_alive(pid):
    """True/False when the answer is certain, None when the OS will not say.

    Callers must treat None as "still running": a stuck job is safer than a duplicate one.
    """
    if not isinstance(pid, int) or pid < 1:
        return None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False if ctypes.get_last_error() == 87 else None
        try:
            code = wintypes.DWORD()
            return code.value == 259 if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) else None
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return None


def terminate_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def run_process(
    command: list[str],
    prompt: str,
    cwd: Path,
    timeout: int,
    stdout_path: Path,
    stderr_path: Path,
    *,
    heartbeat_interval: float = 10.0,
    progress=print_progress,
) -> str:
    kwargs = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    with stdout_path.open("w", encoding="utf-8") as stdout, stderr_path.open("w", encoding="utf-8") as stderr:
        proc = subprocess.Popen(
            command,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=stdout,
            stderr=stderr,
            text=True,
            encoding="utf-8",
            shell=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            **kwargs,
        )
        started = time.monotonic()
        last_output = started
        last_size = 0
        first = True
        try:
            write_json(
                stdout_path.parent / "progress.json",
                {
                    "updated_at": datetime.now(UTC).isoformat(),
                    "pid": proc.pid,
                    "message": f"{stdout_path.name.removesuffix('.raw.json')} 시작 · 응답 대기",
                    "elapsed_seconds": 0,
                    "output_bytes": 0,
                },
            )
            while True:
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                try:
                    proc.communicate(prompt if first else None, timeout=min(heartbeat_interval, remaining))
                    break
                except subprocess.TimeoutExpired:
                    first = False
                    now = time.monotonic()
                    size = stdout_path.stat().st_size + stderr_path.stat().st_size
                    if size != last_size:
                        last_output, last_size = now, size
                    elapsed = int(now - started)
                    silence = int(now - last_output)
                    message = (
                        f"[대기] {stdout_path.name.removesuffix('.raw.json')} · {elapsed}초 경과 "
                        f"/ 제한 {timeout}초 · 최근 출력 {silence}초 전 · 수신 {size}바이트"
                    )
                    if size == 0:
                        message += " · 아직 출력 없음"
                    message += " (출력 없음만으로 멈춤을 판단할 수 없습니다)"
                    progress(message)
                    write_json(
                        stdout_path.parent / "progress.json",
                        {
                            "updated_at": datetime.now(UTC).isoformat(),
                            "message": message,
                            "pid": proc.pid,
                            "elapsed_seconds": elapsed,
                            "output_bytes": size,
                        },
                    )
        except BaseException:
            terminate_tree(proc)
            raise
    if proc.returncode:
        raise ProviderError(
            f"CLI exited with code {proc.returncode}; inspect {stderr_path.name} and raw output."
        )
    if stdout_path.stat().st_size > 20_000_000:
        raise ProviderError("CLI output exceeded 20 MB parsing limit.")
    return stdout_path.read_text(encoding="utf-8")
