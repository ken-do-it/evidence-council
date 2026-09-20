from pathlib import Path

from .models import Evidence


def check_evidence(repository: Path, evidence: Evidence) -> dict:
    """Match cited text inside the requested line window; never execute supplied commands."""
    result = {
        "evidence": evidence.model_dump(),
        "matched": False,
        "reason": "",
        "verification_error": None,
    }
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
        if len("".join(evidence.quote.split())) < 20:
            raise ValueError("Quote is too short; at least 20 non-whitespace characters are required.")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            text = path.read_text(encoding="utf-8", errors="replace")
            result["verification_error"] = "encoding"
        lines = text.splitlines()
        start, end = evidence.line_start, evidence.line_end
        if not (1 <= start <= end <= len(lines)):
            raise ValueError("Invalid citation line range.")
        quote = evidence.quote.replace("\r\n", "\n")
        if quote not in "\n".join(lines[start - 1 : end]):
            if result["verification_error"] == "encoding":
                raise UnicodeError("Encoding issue prevented exact quote verification.")
            raise ValueError("Quoted text does not match the cited lines.")
        reason = "Quoted text matched; semantic claim is not proven."
        if result["verification_error"] == "encoding":
            reason += " File required replacement decoding."
        result.update(matched=True, reason=reason)
    except (OSError, UnicodeError, ValueError) as exc:
        if isinstance(exc, UnicodeError):
            result["verification_error"] = "encoding"
        result["reason"] = str(exc)
    return result
