import pytest

from evidence_council.evidence import check_evidence
from evidence_council.models import Evidence


def evidence(**changes):
    return Evidence(
        **{
            "kind": "file",
            "source": "app.py",
            "line_start": 1,
            "line_end": 1,
            "quote": "return True because authenticated",
            "detail": "test",
            **changes,
        }
    )


def test_exact_citation_and_fabricated_quote(tmp_path):
    (tmp_path / "app.py").write_text("return True because authenticated\n", encoding="utf-8")
    assert check_evidence(tmp_path, evidence())["matched"]
    assert not check_evidence(tmp_path, evidence(quote="return False because unauthenticated"))["matched"]


def test_short_quote_is_rejected(tmp_path):
    (tmp_path / "app.py").write_text("return True because authenticated\n", encoding="utf-8")
    result = check_evidence(tmp_path, evidence(quote="return True"))
    assert not result["matched"]
    assert "20 non-whitespace" in result["reason"]


def test_encoding_failure_is_distinguished_from_quote_mismatch(tmp_path):
    (tmp_path / "app.py").write_bytes(b"return True because authenticated\xff\n")
    result = check_evidence(tmp_path, evidence(quote="different text that is definitely long enough"))
    assert not result["matched"]
    assert result["verification_error"] == "encoding"


@pytest.mark.parametrize(
    "changes",
    [
        {"source": "../private.txt"},
        {"quote": ""},
        {"line_start": 0},
        {"line_end": 999},
        {"source": "missing.py"},
        {"kind": "command", "source": "delete everything", "line_start": 0, "line_end": 0},
        {"kind": "test", "line_start": 0, "line_end": 0},
    ],
)
def test_unverifiable_evidence(tmp_path, changes):
    (tmp_path / "app.py").write_text("return True because authenticated\n", encoding="utf-8")
    assert not check_evidence(tmp_path, evidence(**changes))["matched"]


def test_absolute_path_rejected(tmp_path):
    assert not check_evidence(tmp_path, evidence(source=str(tmp_path / "app.py")))["matched"]


@pytest.mark.parametrize("kind", ["command", "test"])
def test_non_file_evidence_rejects_file_line_numbers(kind):
    with pytest.raises(ValueError, match="line_start=line_end=0"):
        evidence(kind=kind)


def test_outside_symlink_rejected(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("return True because authenticated", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    try:
        (repo / "app.py").symlink_to(outside)
    except OSError:
        pytest.skip("Symlink privilege unavailable")
    assert not check_evidence(repo, evidence())["matched"]
