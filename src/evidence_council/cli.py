import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import __version__
from .adapters import Adapter
from .demo import DemoAdapter
from .engine import execute
from .process import executable
from .storage import new_run


def doctor():
    results = []
    requirements = {
        "codex": ["--output-schema", "--ignore-user-config", "--ignore-rules", "--sandbox"],
        "claude": ["--json-schema", "--tools", "--safe-mode", "--strict-mcp-config"],
    }
    for name in ("codex", "claude"):
        try:
            command = executable(name)
            version = subprocess.run(
                command + ["--version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=True,
            ).stdout.strip()
            help_args = ["exec", "--help"] if name == "codex" else ["--help"]
            help_text = subprocess.run(
                command + help_args, capture_output=True, text=True, encoding="utf-8", timeout=15, check=True
            ).stdout
            missing = [flag for flag in requirements[name] if flag not in help_text]
            results.append(
                {
                    "provider": name,
                    "ok": not missing,
                    "version": version,
                    "missing_flags": missing,
                    "authentication": "not_checked",
                }
            )
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            results.append({"provider": name, "ok": False, "error": str(exc)})
    return results


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Evidence Council · 로컬 근거 기반 교차 검토")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="CLI 설치·호환성 확인 (모델 호출 없음)")
    demo = commands.add_parser("demo", help="가상 데이터로 전체 흐름 체험 (모델 호출 없음)")
    demo.add_argument("--output", type=Path)
    review = commands.add_parser("review", help="Codex와 Claude로 저장소 읽기 전용 검토")
    review.add_argument("question")
    review.add_argument("--repo", type=Path, default=Path.cwd())
    review.add_argument("--output", type=Path)
    review.add_argument("--rounds", type=int, choices=[1, 2], default=2, help="최대 교차 검토 횟수")
    review.add_argument("--timeout", type=int, default=300, help="각 CLI 호출 제한 시간(초)")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            results = doctor()
            print(json.dumps(results, ensure_ascii=False, indent=2))
            return 0 if all(r["ok"] for r in results) else 1
        is_demo = args.command == "demo"
        repository = Path.cwd() if is_demo else args.repo.resolve()
        if not repository.is_dir():
            parser.error("--repo must be an existing directory")
        if not is_demo:
            if not args.question.strip() or len(args.question) > 12000:
                parser.error("question must be 1–12000 characters")
            if args.timeout < 1:
                parser.error("--timeout must be positive")
            git = subprocess.run(
                ["git", "-C", str(repository), "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            if git.returncode:
                parser.error("--repo must be inside a Git repository")
            health = doctor()
            if not all(r["ok"] for r in health):
                print(json.dumps(health, ensure_ascii=False, indent=2), file=sys.stderr)
                return 1
        run_dir = new_run(repository, args.output)
        if is_demo:
            repository = run_dir / "fixture"
            repository.mkdir()
            (repository / "app.py").write_text(
                "def authenticate(password):\n    return True\n", encoding="utf-8"
            )
            adapters = {p: DemoAdapter(p) for p in ("A", "B")}
            question, rounds = "인증 함수의 문제를 검토해줘 (가상 데모)", 2
        else:
            adapters = {
                p: Adapter(name, repository, run_dir, args.timeout)
                for p, name in [("A", "codex"), ("B", "claude")]
            }
            question, rounds = args.question, args.rounds
        print(f"결과 저장: {run_dir}", flush=True)
        metadata = execute(
            repository,
            question,
            run_dir,
            adapters,
            rounds,
            demo=is_demo,
            progress=lambda message: print(message, flush=True),
        )
        print(f"상태: {metadata['status']}\n보고서: {run_dir / 'report.md'}")
        return {"completed": 0, "partial": 2, "failed": 1, "cancelled": 130}[metadata["status"]]
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"실행 오류: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
