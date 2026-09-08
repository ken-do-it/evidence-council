import os
import shutil
import signal
import subprocess
from pathlib import Path


class ProviderError(RuntimeError):
    pass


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
    command: list[str], prompt: str, cwd: Path, timeout: int, stdout_path: Path, stderr_path: Path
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
        try:
            proc.communicate(prompt, timeout=timeout)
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
