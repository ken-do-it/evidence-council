import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .adapters import Adapter
from .config import effective_review_options, load_config, resolve_scope
from .decisions import RULING_CHOICES, record_ruling, unresolved
from .demo import DemoAdapter
from .engine import execute
from .ledger import as_markdown as ledger_markdown
from .ledger import as_prompt_block as ledger_block
from .ledger import collect as collect_ledger
from .process import executable
from .reading import export_transcript, resolve_run, status_text
from .stats import as_json as stats_json
from .stats import collect as collect_stats
from .stats import render as render_stats
from .storage import find_runs, new_run, run_base, runs_root
from .transcripts import as_markdown, as_prompt_block, collect
from .usage import describe as describe_usage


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
    decide = commands.add_parser("decide", help="합의되지 않은 항목에 사용자가 결정을 기록")
    decide.add_argument("directory", type=Path, nargs="?", help="run.json이 있는 실행 폴더")
    decide.add_argument("--output", type=Path, help="이 출력 위치의 최신 실행 선택")
    decide.add_argument("--repo", type=Path, default=Path.cwd())
    decide.add_argument("--claim", help="결정할 주장 ID (예: A:C1)")
    decide.add_argument("--ruling", choices=RULING_CHOICES, help="채택·기각·보류")
    decide.add_argument("--note", default="", help="결정 이유")
    decide.add_argument("--ask", default="", help="두 참가자에게 보낼 추가 질문 (세션 재개, 모델 호출)")
    decide.add_argument("--timeout", type=int, default=300, help="추가 질문의 호출 제한 시간(초)")
    listing = commands.add_parser("list", help="지난 실행 목록 조회 (모델 호출 없음)")
    listing.add_argument("--repo", type=Path, default=Path.cwd(), help="이 저장소의 실행만 조회")
    listing.add_argument("--output", type=Path, help="review에 지정했던 --output 위치를 조회")
    listing.add_argument("--all", action="store_true", help="모든 저장소의 실행 조회")
    listing.add_argument("--limit", type=int, default=20, help="표시할 최대 개수")
    listing.add_argument("--json", action="store_true", help="JSON으로 출력")
    summary = commands.add_parser("stats", help="지난 실행을 합산해 공급자 행동·사용량 확인 (모델 호출 없음)")
    summary.add_argument("--repo", type=Path, default=Path.cwd(), help="이 저장소의 실행만 합산")
    summary.add_argument("--output", type=Path, help="review에 지정했던 --output 위치를 합산")
    summary.add_argument("--all", action="store_true", help="모든 저장소의 실행 합산")
    summary.add_argument("--json", action="store_true", help="JSON으로 출력")
    dashboard = commands.add_parser("ui", help="로컬 웹 대시보드 실행")
    dashboard.add_argument("--repo", type=Path, default=Path.cwd())
    dashboard.add_argument("--config", type=Path, help="사용할 TOML 설정 파일")
    dashboard.add_argument("--port", type=int, default=8765)
    dashboard.add_argument("--no-open", action="store_true", help="브라우저를 자동으로 열지 않음")
    demo = commands.add_parser("demo", help="가상 데이터로 전체 흐름 체험 (모델 호출 없음)")
    demo.add_argument("--output", type=Path)
    review = commands.add_parser("review", help="Codex와 Claude로 저장소 읽기 전용 검토")
    review.add_argument("question")
    review.add_argument("--repo", type=Path, default=Path.cwd())
    review.add_argument("--output", type=Path)
    review.add_argument("--config", type=Path, help="사용할 TOML 설정 파일")
    review.add_argument("--rounds", type=int, choices=[1, 2], help="최대 교차 검토 횟수")
    review.add_argument("--timeout", type=int, help="각 CLI 호출 제한 시간(초)")
    review.add_argument(
        "--scope",
        action="append",
        metavar="경로",
        help="검토 범위를 저장소 상대 경로로 제한 (여러 번 지정 가능)",
    )
    review.add_argument(
        "--discoveries",
        type=int,
        choices=range(6),
        metavar="0-5",
        help="교차 검토 중 새로 제기할 수 있는 주장 수 (0이면 기존 주장 판정만)",
    )
    rebuttal_group = review.add_mutually_exclusive_group()
    rebuttal_group.add_argument(
        "--rebuttal",
        action="store_true",
        dest="rebuttal",
        default=None,
        help="설정 파일과 무관하게 재반박 라운드를 실행",
    )
    rebuttal_group.add_argument(
        "--no-rebuttal",
        action="store_false",
        dest="rebuttal",
        help="재반박 라운드를 건너뜀 (호출 수는 줄지만 반박이 답변되지 않은 채 남음)",
    )
    review.add_argument(
        "--intent",
        action="store_true",
        help="지난 Codex 세션의 사용자 발화를 intent.md로 미리보기 (전송하지 않고 종료)",
    )
    review.add_argument(
        "--intent-send",
        action="store_true",
        help="미리본 설계 의도를 실제로 두 공급자에게 전송 (--intent와 함께 지정)",
    )
    review.add_argument(
        "--no-ledger",
        action="store_true",
        help="이전 실행에서 내린 결정을 전달하지 않음 (기본값은 전달)",
    )
    review.add_argument(
        "--swap-roles",
        action="store_true",
        help="A와 B의 공급자를 바꿔 실행 (역할 효과와 공급자 효과를 분리해 비교할 때 사용)",
    )
    review.add_argument("--codex-model", help="Codex CLI에 전달할 모델 이름")
    review.add_argument("--claude-model", help="Claude Code에 전달할 모델 이름 또는 별칭")
    review.add_argument("--run-id", help=argparse.SUPPRESS)
    review.add_argument("--context-file", type=Path, help=argparse.SUPPRESS)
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
        if args.command == "decide":
            if args.directory and args.output:
                parser.error("실행 폴더와 --output 중 하나만 지정하세요.")
            if bool(args.claim) != bool(args.ruling):
                parser.error("--claim과 --ruling은 함께 지정해야 합니다.")
            directory = resolve_run(args.directory, args.output, args.repo)
            if not args.claim:
                items = unresolved(directory)
                if not items:
                    print(f"사용자 결정이 필요한 항목이 없습니다. 실행: {directory}")
                    return 0
                print(f"사용자 결정이 필요한 항목 {len(items)}건 · 실행: {directory}\n")
                for item in items:
                    print(f"[{item['severity']}] {item['claim_id']}")
                    print(f"  조치: {item['action']}")
                    print(f"  상황: {item['rationale']}")
                    print(
                        "  결정: evidence-council decide "
                        f'--claim {item["claim_id"]} --ruling accept --note "이유"\n'
                    )
                return 0
            decisions, errors = record_ruling(
                directory,
                args.claim,
                args.ruling,
                args.note,
                args.ask,
                args.repo.resolve(),
                args.timeout,
                progress=lambda message: print(message, flush=True),
            )
            for error in errors:
                print(f"추가 질문 오류: {error}", file=sys.stderr)
            remaining = len([d for d in decisions if d["status"] == "needs_user" and not d["ruling"]])
            print(f"결정을 기록했습니다: {args.claim} → {args.ruling}")
            print(f"남은 결정 필요 항목: {remaining}건\n보고서: {directory / 'report.md'}")
            return 2 if errors else 0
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
        if args.command == "stats":
            if args.all and args.output:
                parser.error("--all and --output are mutually exclusive")
            base = runs_root() if args.all else run_base(args.repo, args.output)
            if not base.is_dir():
                print(f"실행 기록이 없습니다. 조회 위치: {base}")
                return 0
            data = collect_stats(base)
            print(
                json.dumps(stats_json(data), ensure_ascii=False, indent=2)
                if args.json
                else render_stats(data)
            )
            return 0
        if args.command == "ui":
            repository = args.repo.resolve()
            if not repository.is_dir():
                parser.error("--repo must be an existing directory")
            if not 0 <= args.port <= 65535:
                parser.error("--port must be between 0 and 65535")
            from .ui import serve

            serve(repository, load_config(repository, args.config), args.port, not args.no_open)
            return 0
        is_demo = args.command == "demo"
        repository = Path.cwd() if is_demo else args.repo.resolve()
        if not repository.is_dir():
            parser.error("--repo must be an existing directory")
        if not is_demo:
            options = effective_review_options(args, load_config(repository, args.config))
            args.codex_model = options["codex_model"]
            args.claude_model = options["claude_model"]
            args.rounds = options["rounds"]
            args.timeout = options["timeout"]
            args.output = options["output"]
            args.rebuttal = options["rebuttal"]
            args.discoveries = options["discoveries"]
            try:
                args.scope = resolve_scope(repository, options["scope"])
            except ValueError as exc:
                parser.error(str(exc))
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
        run_dir = new_run(repository, args.output, None if is_demo else args.run_id)
        if is_demo:
            repository = run_dir / "fixture"
            repository.mkdir()
            (repository / "app.py").write_text(
                "def authenticate(password):\n    return True\n", encoding="utf-8"
            )
            adapters = {p: DemoAdapter(p) for p in ("A", "B")}
            question, rounds = "인증 함수의 문제를 검토해줘 (가상 데모)", 2
        else:
            # Roles are attached to the slot, not the provider, so swapping separates
            # "this provider thinks X" from "whoever holds role A thinks X".
            order = ("claude", "codex") if args.swap_roles else ("codex", "claude")
            requested = {"codex": args.codex_model, "claude": args.claude_model}
            adapters = {
                slot: Adapter(
                    name,
                    repository,
                    run_dir,
                    args.timeout,
                    participant=slot,
                    model=requested[name],
                )
                for slot, name in zip(("A", "B"), order, strict=True)
            }
            question, rounds = args.question, args.rounds
        decisions_block, decisions_count = "", 0
        if not is_demo and not args.no_ledger:
            # Past decisions are the user's own, about this repository, derived from output the
            # same providers already produced. Disclosed rather than gated behind a second flag.
            past = collect_ledger(args.output, repository, exclude=run_dir.name)
            if past["entries"]:
                (run_dir / "ledger.md").write_text(ledger_markdown(past, repository), encoding="utf-8")
                decisions_block, decisions_count = ledger_block(past), len(past["entries"])
                print(
                    f"이전 결정 {len(past['entries'])}건을 실행 {past['runs']}개에서 전달합니다"
                    + (f" (예산 초과 제외 {past['dropped']}건)" if past["dropped"] else "")
                    + f". 전달 내용: {run_dir / 'ledger.md'}",
                    flush=True,
                )
        intent_block = ""
        if not is_demo and args.context_file:
            context_path = args.context_file.resolve()
            if not context_path.is_file() or context_path.parent != run_dir.resolve():
                parser.error("--context-file must be inside the current run directory")
            intent_block = context_path.read_text(encoding="utf-8")[:40000]
        if not is_demo and args.intent:
            collected = collect(repository)
            if not collected["messages"]:
                parser.error("이 저장소를 작업 디렉터리로 기록한 Codex 세션의 사용자 발화를 찾지 못했습니다.")
            preview = run_dir / "intent.md"
            preview.write_text(as_markdown(collected, repository), encoding="utf-8")
            summary = (
                f"세션 {collected['sessions']}개에서 사용자 발화 "
                f"{collected['turns_used']}/{collected['turns_available']}개, "
                f"{collected['characters']}자"
            )
            warnings = collected.get("warnings") or []
            if warnings:
                # A secondary defence: narrow where to look. It never blocks and never masks.
                turns = ", ".join(f"발화 {w['turn']}({', '.join(w['patterns'])})" for w in warnings)
                print(
                    f"경고: {len(warnings)}건에서 비밀값으로 보이는 형태를 찾았습니다 — {turns}.\n"
                    "내용은 바꾸지 않았습니다. 알려진 형태만 검사하므로 경고가 없어도 안전하다는 뜻은 아닙니다.",
                    file=sys.stderr,
                )
            # Sending past conversations is irreversible, so preview and consent are separate steps.
            if not args.intent_send:
                print(
                    f"설계 의도 미리보기를 저장했습니다: {preview}\n"
                    f"전송 대상: {summary}\n"
                    "내용에 비밀값이 없는지 확인한 뒤 --intent --intent-send 로 다시 실행하세요. "
                    "이번 실행에서는 아무것도 전송하지 않았습니다."
                )
                return 0
            intent_block = as_prompt_block(collected)
            print(f"설계 의도 전송: {summary}. 전송 내용은 {preview}에 있습니다.", flush=True)
        print(f"결과 저장: {run_dir}", flush=True)
        metadata = execute(
            repository,
            question,
            run_dir,
            adapters,
            rounds,
            demo=is_demo,
            progress=lambda message: print(message, flush=True),
            scope=[] if is_demo else args.scope,
            rebuttal=True if is_demo else args.rebuttal,
            discoveries=0 if is_demo else args.discoveries,
            intent=intent_block,
            ledger=decisions_block,
            ledger_entries=decisions_count,
        )
        summary = metadata.get("usage_total") or {}
        if summary.get("calls"):
            print(f"사용량(공급자 자체 보고): {describe_usage(summary)}")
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
