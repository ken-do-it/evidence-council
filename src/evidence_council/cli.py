import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .adapters import Adapter
from .demo import DemoAdapter
from .engine import execute
from .process import executable
from .reading import export_transcript, resolve_run, status_text
from .storage import find_runs, new_run, run_base, runs_root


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


def shorten(text, width=76):
    single = " ".join(text.split())
    if not single:
        return "(없음)"
    return single if len(single) <= width else single[: width - 1] + "…"


def render_runs(records, limit):
    shown = records[:limit]
    header = f"총 {len(records)}개 실행"
    if len(records) > len(shown):
        header += f" (최근 {len(shown)}개 표시)"
    blocks = [header]
    for record in shown:
        marks = []
        if record["demo"]:
            marks.append("DEMO")
        if record["errors"]:
            marks.append(f"오류 {record['errors']}건")
        if record.get("inspection_error"):
            marks.append(record["inspection_error"])
        created = record["created_at"][:19].replace("T", " ") if record["created_at"] else "시각 미상"
        blocks.append(
            f"\n[{record['status']}] {record['run_id']}"
            f"\n  시각: {created} UTC · 교차 검토 {record['rounds_completed']}회"
            + ("".join(f" · {mark}" for mark in marks))
            + f"\n  질문: {shorten(record['question'])}"
            f"\n  경로: {record['path']}"
        )
    return "\n".join(blocks)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Evidence Council · 로컬 근거 기반 교차 검토")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="CLI 설치·호환성 확인 (모델 호출 없음)")
    for name, help_text in [
        ("show", "저장된 분석을 Markdown 대화록으로 변환"),
        ("status", "실행 상태·최근 진행 신호 확인"),
    ]:
        view = commands.add_parser(name, help=help_text)
        view.add_argument("directory", type=Path, nargs="?", help="run.json이 있는 실행 폴더")
        view.add_argument("--output", type=Path, help="이 출력 위치의 최신 실행 선택")
        view.add_argument("--repo", type=Path, default=Path.cwd())
        if name == "status":
            view.add_argument("--watch", action="store_true", help="5초마다 갱신, Ctrl+C로 조회만 종료")
    listing = commands.add_parser("list", help="지난 실행 목록 조회 (모델 호출 없음)")
    listing.add_argument("--repo", type=Path, default=Path.cwd(), help="이 저장소의 실행만 조회")
    listing.add_argument("--output", type=Path, help="review에 지정했던 --output 위치를 조회")
    listing.add_argument("--all", action="store_true", help="모든 저장소의 실행 조회")
    listing.add_argument("--limit", type=int, default=20, help="표시할 최대 개수")
    listing.add_argument("--json", action="store_true", help="JSON으로 출력")
    demo = commands.add_parser("demo", help="가상 데이터로 전체 흐름 체험 (모델 호출 없음)")
    demo.add_argument("--output", type=Path)
    review = commands.add_parser("review", help="Codex와 Claude로 저장소 읽기 전용 검토")
    review.add_argument("question")
    review.add_argument("--repo", type=Path, default=Path.cwd())
    review.add_argument("--output", type=Path)
    review.add_argument("--rounds", type=int, choices=[1, 2], default=2, help="최대 교차 검토 횟수")
    review.add_argument("--timeout", type=int, default=300, help="각 CLI 호출 제한 시간(초)")
    review.add_argument("--codex-model", help="Codex CLI에 전달할 모델 이름")
    review.add_argument("--claude-model", help="Claude Code에 전달할 모델 이름 또는 별칭")
    args = parser.parse_args(argv)
    try:
        if args.command in {"show", "status"}:
            if args.directory and args.output:
                parser.error("실행 폴더와 --output 중 하나만 지정하세요.")
            directory = resolve_run(args.directory, args.output, args.repo)
            if args.command == "show":
                print(f"대화록: {export_transcript(directory)}")
                if (directory / "report.md").is_file():
                    print(f"최종 보고서: {directory / 'report.md'}")
                return 0
            while True:
                message, finished = status_text(directory)
                print(message, flush=True)
                if finished or not args.watch:
                    return 0
                time.sleep(5)
        if args.command == "doctor":
            results = doctor()
            print(json.dumps(results, ensure_ascii=False, indent=2))
            return 0 if all(r["ok"] for r in results) else 1
        if args.command == "list":
            if args.all and args.output:
                parser.error("--all and --output are mutually exclusive")
            if args.limit < 1:
                parser.error("--limit must be positive")
            base = runs_root() if args.all else run_base(args.repo, args.output)
            records = find_runs(base) if base.is_dir() else []
            if args.json:
                print(json.dumps(records, ensure_ascii=False, indent=2))
            elif records:
                print(render_runs(records, args.limit))
            else:
                print(f"실행 기록이 없습니다. 조회 위치: {base}")
                if not args.all and not args.output:
                    print("다른 저장소는 --all, 사용자 지정 위치는 --output으로 조회하세요.")
            return 0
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
                detail = git.stderr.strip() or "Git returned no diagnostic output."
                parser.error(f"Git repository check failed:\n{detail}")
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
                "A": Adapter(
                    "codex",
                    repository,
                    run_dir,
                    args.timeout,
                    participant="A",
                    model=args.codex_model,
                ),
                "B": Adapter(
                    "claude",
                    repository,
                    run_dir,
                    args.timeout,
                    participant="B",
                    model=args.claude_model,
                ),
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
    except KeyboardInterrupt:
        print("조회 또는 실행을 중단했습니다.")
        return 130
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"실행 오류: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
