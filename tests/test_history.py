"""История диалога: лимиты, предупреждение и пропуск пустых реплик."""

from app.core.config import get_settings
from app.rag.history import ChatMessage, prepare_history, truncate
from app.rag.prompts import UNGROUNDED_WARNING


def _settings(**overrides):
    return get_settings().model_copy(update=overrides)


def test_empty_history_stays_empty():
    assert prepare_history(None) == []
    assert prepare_history([]) == []


def test_history_keeps_order_and_skips_empty_statuses():
    history = [
        ChatMessage("user", "Что такое проект?"),
        ChatMessage("assistant", "Ответ [1].", status="ok"),
        ChatMessage("assistant", "", status="no_reply"),
        ChatMessage("assistant", "Оборванный ответ", status="stopped"),
        ChatMessage("user", "А что такое фаза?"),
    ]

    prepared = prepare_history(history)

    assert [(item.role, item.content) for item in prepared] == [
        ("user", "Что такое проект?"),
        ("assistant", "Ответ [1]."),
        ("user", "А что такое фаза?"),
    ]


def test_warning_is_stripped_from_assistant_reply():
    history = [
        ChatMessage("assistant", f"{UNGROUNDED_WARNING}\n\nОтвет из общих знаний."),
    ]

    prepared = prepare_history(history)

    assert prepared == [ChatMessage("assistant", "Ответ из общих знаний.")]


def test_warning_only_reply_is_dropped():
    prepared = prepare_history([ChatMessage("assistant", UNGROUNDED_WARNING)])

    assert prepared == []


def test_last_messages_limit_applies():
    history = [ChatMessage("user", f"вопрос {index}") for index in range(1, 9)]

    prepared = prepare_history(history, _settings(HISTORY_MESSAGES=6))

    assert [item.content for item in prepared] == [f"вопрос {index}" for index in range(3, 9)]


def test_message_is_truncated_by_word_boundary():
    history = [ChatMessage("user", "слово " * 100)]

    prepared = prepare_history(history, _settings(HISTORY_MESSAGE_MAX_CHARS=20))

    content = prepared[0].content
    assert len(content) <= 20
    assert content.endswith("…")
    assert "слов" in content
    assert not content.rstrip("…").endswith("сло")


def test_truncate_keeps_short_text_untouched():
    assert truncate("короткий текст", 50) == "короткий текст"


def test_settings_are_read_from_configuration():
    history = [ChatMessage("user", "вопрос " * 20)]

    prepared = prepare_history(history, _settings(HISTORY_MESSAGE_MAX_CHARS=10))

    assert len(prepared[0].content) <= 10
