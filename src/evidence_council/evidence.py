from pathlib import Path

from .models import Evidence


def check_evidence(repository: Path, evidence: Evidence) -> dict:
    """Check citation bytes only; never execute model-supplied commands."""
    result = {"evidence": evidence.model_dump(), "matched": False, "reason": ""}
    if evidence.kind != "file":
        result["reason"] = "Command/test execution was not independently performed."
        return result
    try:
        root = repository.resolve()
        path = (root / evidence.source).resolve()
        if Path(evidence.source).is_absolute() or not path.is_relative_to(root):
            raise ValueError("Citation escapes the repository or is not relative.")
        if not path.is_file() or path.stat().st_size > 2_000_000:
            raise ValueError("File missing or exceeds 2 MB verification limit.")
        lines = path.read_text(encoding="utf-8").splitlines()
        start, end = evidence.line_start, evidence.line_end
        if not (1 <= start <= end <= len(lines)):
            raise ValueError("Invalid citation line range.")
        quote = evidence.quote.replace("\r\n", "\n")
        if not quote.strip() or quote not in "\n".join(lines[start - 1 : end]):
            raise ValueError("Quoted text does not match the cited lines.")
        result.update(matched=True, reason="Quoted text matched; semantic claim is not proven.")
    except (OSError, UnicodeError, ValueError) as exc:
        result["reason"] = str(exc)
    return result
