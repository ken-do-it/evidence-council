import json
from unittest.mock import patch

import pytest

from evidence_council.config import load_config
from evidence_council.storage import new_run
from evidence_council.transcripts import CONTEXT_WARNING, as_prompt_block, scan_text
from evidence_council.ui import Dashboard

SECRET = "배포 토큰은 ghp_ABCDEFGHIJKLMNOPQRST0123 이야"


def dashboard(tmp_path):
    (tmp_path / "evidence-council.toml").write_text(
        f'[review]{chr(10)}output=".aireview"{chr(10)}', encoding="utf-8"
    )
    return Dashboard(tmp_path, load_config(tmp_path))


def test_scan_text_reuses_the_same_detector_as_intent():
    blank = chr(10) * 2
    found = scan_text("로그인을 단순화하자" + blank + SECRET)
    assert found == [{"turn": 2, "patterns": ["GitHub 토큰"]}]
    # Never masks and never claims completeness: ordinary Korean must not trip it.
    assert scan_text("실패 시 False를 반환하게 하자") == []
    assert scan_text("") == []


def test_dashboard_scan_endpoint_warns_before_anything_is_sent(tmp_path):
    app = dashboard(tmp_path)
    assert app.scan({"text": SECRET})["warnings"][0]["patterns"] == ["GitHub 토큰"]
    assert app.scan({"text": "평범한 요구사항"})["warnings"] == []
    with pytest.raises(ValueError):
        app.scan({"text": "x" * 40001})
    with pytest.raises(ValueError):
        app.scan({"text": None})


def test_started_review_records_what_it_scanned_and_sent(tmp_path):
    app = dashboard(tmp_path)
    with patch("evidence_council.ui.subprocess.Popen") as popen:
        popen.return_value.poll.return_value = None
        result = app.start({"question": "검토", "rounds": 1, "timeout": 60, "context": SECRET})
    run = app.output / result["run_id"]
    stored = json.loads((run / "context-warnings.json").read_text(encoding="utf-8"))
    assert stored["warnings"] == [{"turn": 1, "patterns": ["GitHub 토큰"]}]
    sent = (run / "dashboard-context.md").read_text(encoding="utf-8")
    # The detector warns; it must not alter what the user approved.
    assert "ghp_ABCDEFGHIJKLMNOPQRST0123" in sent
    # Same boundary wording the --intent path sends.
    assert CONTEXT_WARNING in sent
    assert CONTEXT_WARNING in as_prompt_block({"messages": ["의도"]})
    assert app.run(result["run_id"])["context_warnings"] == stored["warnings"]
    # The extra file must not break the CLI's run-directory reservation check.
    assert new_run(tmp_path, app.output, result["run_id"]).name == result["run_id"]


def test_preview_dialog_scans_before_the_user_consents():
    from evidence_council.dashboard import PAGE

    assert "/api/scan" in PAGE
    # Scanning must happen when the dialog opens and on every edit, not only on send.
    assert "$('reviewPreview').showModal();scanPreview()" in PAGE
    assert "$('previewContext').oninput" in PAGE
    assert "경고가 없어도 안전하다는 뜻은 아닙니다" in PAGE
    # A failed scan warns instead of silently letting the send look clean.
    assert "비밀값 검사를 실행하지 못했습니다" in PAGE
