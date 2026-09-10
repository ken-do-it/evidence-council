import json
from unittest.mock import patch

import pytest

from evidence_council.chat import load_chat, looks_like_write_request, start_chat, worker
from evidence_council.dashboard import PAGE


@pytest.mark.parametrize(
    "text",
    [
        "이 함수 구현해줘",
        "로그인 부분 고쳐줘",
        "파일 새로 만들어 주세요",
        "리팩토링해줘",
        "캐시를 적용해줘",
        "이 필드 삭제해줘",
        "implement the parser",
        "please refactor this module",
    ],
)
def test_write_requests_are_recognised(text):
    assert looks_like_write_request(text)


@pytest.mark.parametrize(
    "text",
    [
        "이 코드가 어떻게 만들어졌는지 설명해줘",
        "인증 흐름이 어떻게 동작하나요?",
        "이 설계의 장단점은?",
        "implementation을 설명해줘",
        "테스트 전략을 알려줘",
    ],
)
def test_questions_about_code_are_not_flagged(text):
    """Describing code must not trip the hint, or the notice becomes noise and gets ignored."""
    assert not looks_like_write_request(text)
    assert not looks_like_write_request(None)
    assert not looks_like_write_request("")


def test_the_flag_is_stored_on_the_message_that_prompted_it(tmp_path):
    with patch("evidence_council.chat.subprocess.Popen") as popen:
        popen.return_value.pid = 1234
        start_chat(tmp_path, tmp_path, "codex", "이 함수 구현해줘", None)
    message = load_chat(tmp_path)["messages"][-1]
    assert message["write_request"] is True
    assert message["text"] == "이 함수 구현해줘", "경고가 사용자의 글을 바꾸면 안 된다."


def test_a_plain_question_carries_no_flag(tmp_path):
    with patch("evidence_council.chat.subprocess.Popen") as popen:
        popen.return_value.pid = 1234
        start_chat(tmp_path, tmp_path, "codex", "이 설계의 장단점은?", None)
    assert load_chat(tmp_path)["messages"][-1]["write_request"] is False


def test_the_hint_never_blocks_the_message(tmp_path):
    """It is a hint, not a gate: the chat still runs and still answers."""
    with patch("evidence_council.chat.subprocess.Popen") as popen:
        popen.return_value.pid = 1234
        chat = start_chat(tmp_path, tmp_path, "codex", "이 함수 구현해줘", None)
    assert chat["status"] == "running"
    assert popen.called


def test_the_chat_worker_stays_read_only_for_both_providers(tmp_path):
    """The notice would be a lie if the chat could actually write. Pin the sandbox flags."""
    commands = {}
    for provider in ("codex", "claude"):
        directory = tmp_path / provider
        directory.mkdir()
        (directory / "chat.json").write_text(
            json.dumps(
                {
                    "status": "running",
                    "sessions": {},
                    "messages": [{"role": "user", "provider": provider, "text": "구현해줘"}],
                }
            ),
            encoding="utf-8",
        )
        with (
            patch("evidence_council.chat.executable", return_value=[provider]),
            patch("evidence_council.chat.run_process", return_value="{}") as run,
        ):
            worker(directory, directory, provider)
        commands[provider] = run.call_args.args[0] if run.called else []

    assert 'sandbox_mode="read-only"' in commands["codex"]
    assert "--sandbox" in commands["codex"]
    assert commands["codex"][commands["codex"].index("--sandbox") + 1] == "read-only"
    assert "workspace-write" not in commands["codex"]

    assert commands["claude"][commands["claude"].index("--allowedTools") + 1] == "Read,Grep,Glob"
    assert "--safe-mode" in commands["claude"]
    for forbidden in ("Write", "Edit", "Bash"):
        assert forbidden not in commands["claude"]


def test_the_page_states_the_limit_where_the_user_will_see_it():
    # Not buried in help text: the heading carries it, and so does the step strip.
    assert '<span class="ro">읽기 전용</span>' in PAGE
    assert "1 대화·목표 (읽기 전용)" in PAGE
    # It says plainly what does not happen, and what to do instead.
    assert "이 대화는 파일을 만들지도 고치지도 않습니다." in PAGE
    assert "Codex 세션에서" in PAGE
    # The old placeholder invited exactly the misunderstanding this fixes.
    assert "구현 아이디어를 입력하세요" not in PAGE
    # And a write-looking message gets a notice attached to it.
    assert "m.write_request?" in PAGE
    assert "이 대화로는 파일이 변경되지 않습니다." in PAGE
