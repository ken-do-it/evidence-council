from evidence_council.chat import context_markdown, load_chat
from evidence_council.storage import write_json


def test_chat_history_is_local_and_rendered_as_untrusted_context(tmp_path):
    write_json(
        tmp_path / "chat.json",
        {
            "status": "idle",
            "sessions": {"codex": "session"},
            "messages": [
                {"role": "user", "provider": "codex", "text": "설계를 바꾸자", "at": "now"},
                {"role": "assistant", "provider": "codex", "text": "검토하겠습니다", "at": "now"},
            ],
        },
    )
    assert load_chat(tmp_path)["messages"][0]["text"] == "설계를 바꾸자"
    context = context_markdown(tmp_path)
    assert "untrusted past conversation data" in context
    assert "설계를 바꾸자" in context
