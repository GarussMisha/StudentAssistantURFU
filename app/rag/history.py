"""История диалога: подготовка реплик для промпта.

Контракт — `docs/research/05-rag-answering.md` FR-11, RAG-18, RAG-20: последние
`HISTORY_MESSAGES` реплик, каждая не длиннее `HISTORY_MESSAGE_MAX_CHARS`, без строки
предупреждения; `no_reply` и `stopped` не передаются в контекст следующих вопросов.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.core.config import Settings, get_settings
from app.rag.warnings import strip_warning

Role = Literal["user", "assistant"]
MessageStatus = Literal["ok", "no_reply", "stopped"]

SKIPPED_STATUSES = frozenset({"no_reply", "stopped"})
ELLIPSIS = "…"


@dataclass(frozen=True)
class ChatMessage:
    """Реплика диалога, пригодная для промпта или БД (M2)."""

    role: Role
    content: str
    status: MessageStatus = "ok"


def truncate(text: str, limit: int) -> str:
    """Обрезать текст до `limit` символов по границе слова с многоточием."""
    if len(text) <= limit:
        return text
    cut = text[: max(limit - 1, 0)]
    space = cut.rfind(" ")
    if space > 0:
        cut = cut[:space]
    return cut.rstrip() + ELLIPSIS


def prepare_history(
    messages: Sequence[ChatMessage] | None,
    settings: Settings | None = None,
) -> list[ChatMessage]:
    """Оставить последние пригодные реплики и применить лимиты промпта."""
    if not messages:
        return []
    settings = settings or get_settings()

    prepared: list[ChatMessage] = []
    for message in messages:
        if message.status in SKIPPED_STATUSES:
            continue
        content = message.content
        if message.role == "assistant":
            content = strip_warning(content)
        content = truncate(content.strip(), settings.HISTORY_MESSAGE_MAX_CHARS)
        if not content:
            continue
        prepared.append(ChatMessage(role=message.role, content=content))

    return prepared[-settings.HISTORY_MESSAGES :]
