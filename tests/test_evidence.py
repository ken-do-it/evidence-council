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
            "quote": "return True",
            "detail": "test",
            **changes,
        }
    )


def test_exact_citation_and_fabricated_quote(tmp_path):
    (tmp_path / "app.py").write_text("return True\n", encoding="utf-8")
    assert check_evidence(tmp_path, evidence())["matched"]
    assert not check_evidence(tmp_path, evidence(quote="return False"))["matched"]


@pytest.mark.parametrize(
    "changes",
    [
        {"source": "../private.txt"},
        {"quote": ""},
        {"line_start": 0},
        {"line_end": 999},
        {"source": "missing.py"},
        {"kind": "command", "source": "delete everything"},
        {"kind": "test"},
    ],
)
def test_unverifiable_evidence(tmp_path, changes):
    (tmp_path / "app.py").write_text("return True\n", encoding="utf-8")
    assert not check_evidence(tmp_path, evidence(**changes))["matched"]


def test_absolute_path_rejected(tmp_path):
    assert not check_evidence(tmp_path, evidence(source=str(tmp_path / "app.py")))["matched"]


def test_outside_symlink_rejected(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("return True", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    try:
        (repo / "app.py").symlink_to(outside)
    except OSError:
        pytest.skip("Symlink privilege unavailable")
    assert not check_evidence(repo, evidence())["matched"]
