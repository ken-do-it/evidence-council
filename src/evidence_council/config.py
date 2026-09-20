"""Project-local configuration with explicit CLI override precedence."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProjectConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    codex_model: str | None = None
    claude_model: str | None = None
    rounds: int = Field(default=1, ge=1, le=2)
    timeout: int = Field(default=600, ge=1)
    output: str = ".aireview"
    scope: list[str] = Field(default_factory=list, max_length=50)
    rebuttal: bool = True
    # New claims a participant may raise while cross-reviewing. 0 restores the
    # original contract where cross-review can only judge existing claims.
    discoveries: int = Field(default=3, ge=0, le=5)
    verification_commands: list[list[str]] = Field(default_factory=list, max_length=10)
    verification_timeout: int = Field(default=300, ge=1, le=1800)

    @field_validator("verification_commands")
    @classmethod
    def valid_verification_commands(cls, commands):
        for command in commands:
            if not command or len(command) > 30:
                raise ValueError("verification command must contain 1-30 arguments")
            if any(
                not isinstance(argument, str)
                or not argument
                or len(argument) > 1000
                or any(character in argument for character in "\r\n\0")
                for argument in command
            ):
                raise ValueError("verification command contains an invalid argument")
        return commands


@dataclass(frozen=True)
class LoadedConfig:
    values: ProjectConfig
    path: Path | None
    directory: Path

    @property
    def output(self) -> Path:
        path = Path(self.values.output)
        return path if path.is_absolute() else (self.directory / path).resolve()


def resolve_scope(repository, entries):
    """Normalise --scope entries to existing repository-relative paths."""
    root = repository.resolve()
    resolved = []
    for entry in entries or []:
        text = str(entry).strip()
        if not text:
            raise ValueError("--scope 값이 비어 있습니다.")
        if Path(text).is_absolute():
            raise ValueError(f"--scope는 저장소 상대 경로여야 합니다: {text}")
        target = (root / text).resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"--scope가 저장소를 벗어납니다: {text}")
        if not target.exists():
            raise ValueError(f"--scope 경로를 찾을 수 없습니다: {text}")
        relative = target.relative_to(root).as_posix()
        if relative not in resolved:
            resolved.append(relative)
    return resolved


def load_config(repository: Path, path: Path | None = None) -> LoadedConfig:
    """Load evidence-council.toml. Missing default config is valid."""
    selected = path.resolve() if path else repository.resolve() / "evidence-council.toml"
    if not selected.is_file():
        if path:
            raise ValueError(f"설정 파일을 찾을 수 없습니다: {selected}")
        return LoadedConfig(ProjectConfig(), None, repository.resolve())
    try:
        data = tomllib.loads(selected.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"설정 파일 형식이 잘못되었습니다: {exc}") from exc
    section = data.get("review", data)
    if not isinstance(section, dict):
        raise TypeError("설정의 [review] 항목은 TOML 테이블이어야 합니다.")
    return LoadedConfig(ProjectConfig.model_validate(section), selected, selected.parent)


def effective_review_options(args, loaded: LoadedConfig) -> dict:
    values = loaded.values
    return {
        "codex_model": args.codex_model if args.codex_model is not None else values.codex_model,
        "claude_model": args.claude_model if args.claude_model is not None else values.claude_model,
        "rounds": args.rounds if args.rounds is not None else values.rounds,
        "timeout": args.timeout if args.timeout is not None else values.timeout,
        "output": args.output.resolve() if args.output is not None else loaded.output,
        "scope": list(args.scope) if args.scope else list(values.scope),
        "discoveries": (
            args.discoveries if getattr(args, "discoveries", None) is not None else values.discoveries
        ),
        "rebuttal": (
            args.rebuttal
            if getattr(args, "rebuttal", None) is not None
            else (False if getattr(args, "no_rebuttal", False) else values.rebuttal)
        ),
    }
