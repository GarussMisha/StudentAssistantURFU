"""Домен чатов: заголовки, пары сообщений, история и снимок источников.

Контракт — `openspec/specs/conversations` и docs/research/06: чат создаётся первым
вопросом, заголовок фиксируется, пара «вопрос + ответ» пишется одной транзакцией,
`seq` уникален в чате, а источники хранятся снимком.
"""

import base64
import binascii
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models import Chat, Message
from app.rag.history import ChatMessage

TITLE_LIMIT = 60
TITLE_MIN_CHARS = 3
TITLE_FALLBACK = "Новый чат"

_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_CODE_RE = re.compile(r"`([^`]*)`")
_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
_LIST_RE = re.compile(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+")
_QUOTE_RE = re.compile(r"(?m)^\s*>\s?")
_TAG_RE = re.compile(r"<[^>]+>")
_EMPHASIS_RE = re.compile(r"[*_~]{1,3}")
_SPACES_RE = re.compile(r"\s+")
_TRAILING_RE = re.compile(r"[\s,.;:!?—–-]+$")


class ChatNotFound(Exception):
    """Чат не существует или недоступен."""


class ChatLimitReached(Exception):
    """В чате уже нельзя создать пару сообщений."""


@dataclass(frozen=True)
class Cursor:
    """Позиция keyset-пагинации: время последнего сообщения и id чата."""

    updated_at: datetime
    chat_id: int


@dataclass(frozen=True)
class Turn:
    """Созданная пара «вопрос + плейсхолдер ответа»."""

    chat: Chat
    user_message: Message
    assistant_message: Message


@dataclass(frozen=True)
class MessagePage:
    """Страница ленты сообщений."""

    items: list[Message]
    has_more: bool
    oldest_seq: int | None


def strip_markdown(text: str) -> str:
    """Убрать разметку, которая мешает заголовку чата."""
    cleaned = _LINK_RE.sub(r"\1", text)
    cleaned = _CODE_RE.sub(r"\1", cleaned)
    cleaned = _TAG_RE.sub(" ", cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _LIST_RE.sub("", cleaned)
    cleaned = _QUOTE_RE.sub("", cleaned)
    cleaned = _EMPHASIS_RE.sub("", cleaned)
    return _SPACES_RE.sub(" ", cleaned).strip()


def make_chat_title(text: str, limit: int = TITLE_LIMIT) -> str:
    """Заголовок из первого вопроса: 60 символов по слову, `…` при обрезке.

    Если от границы слова до лимита остаётся не менее 10 символов, режем по слову;
    иначе режем ровно по лимиту, чтобы не потерять информативный хвост.
    """
    cleaned = strip_markdown(text)
    if len(cleaned) < TITLE_MIN_CHARS:
        return TITLE_FALLBACK
    if len(cleaned) <= limit:
        return cleaned

    cut = cleaned[:limit]
    space = cut.rfind(" ")
    if 0 <= space <= limit - 10:
        cut = cut[:space]
    cut = _TRAILING_RE.sub("", cut)
    if not cut:
        cut = cleaned[:limit].rstrip()
    return f"{cut}…"


def encode_cursor(chat: Chat) -> str:
    """Непрозрачный курсор `base64url(JSON {"u", "i"})` без padding."""
    payload = json.dumps(
        {"u": chat.updated_at.astimezone(UTC).isoformat(), "i": chat.id},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(value: str) -> Cursor:
    """Разобрать курсор; любая ошибка означает невалидный ввод."""
    try:
        padding = "=" * (-len(value) % 4)
        raw = base64.urlsafe_b64decode(value + padding)
        payload = json.loads(raw)
        updated_at = datetime.fromisoformat(payload["u"])
        chat_id = int(payload["i"])
    except (
        ValueError,
        TypeError,
        KeyError,
        json.JSONDecodeError,
        binascii.Error,
        UnicodeDecodeError,
    ) as exc:
        raise ValueError("невалидный курсор") from exc
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    if chat_id < 1:
        raise ValueError("невалидный курсор")
    return Cursor(updated_at=updated_at.astimezone(UTC), chat_id=chat_id)


class ConversationService:
    """Операции над чатами в рамках одной async-сессии."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()

    async def get_chat(self, chat_id: int, user_id: int) -> Chat:
        """Чат владельца или `ChatNotFound` (чужой объект тоже не найден)."""
        chat = await self.session.scalar(
            select(Chat).where(Chat.id == chat_id, Chat.user_id == user_id)
        )
        if chat is None:
            raise ChatNotFound(chat_id)
        return chat

    async def create_turn(self, text: str, chat_id: int | None, *, user_id: int) -> Turn:
        """Создать чат (если нужно) и пару «вопрос + no_reply» одной транзакцией."""
        max_messages = self.settings.CHAT_MAX_MESSAGES
        if max_messages < 2:
            raise ChatLimitReached(chat_id)

        if chat_id is None:
            chat = Chat(
                user_id=user_id,
                title=make_chat_title(text),
                messages_count=0,
            )
            self.session.add(chat)
            await self.session.flush()
        else:
            chat = await self.session.scalar(
                select(Chat).where(Chat.id == chat_id, Chat.user_id == user_id).with_for_update()
            )
            if chat is None:
                raise ChatNotFound(chat_id)
            if chat.messages_count + 2 > max_messages:
                raise ChatLimitReached(chat.id)

        seq = chat.messages_count + 1
        user_message = Message(
            chat_id=chat.id,
            seq=seq,
            role="user",
            content_md=text,
        )
        assistant_message = Message(
            chat_id=chat.id,
            seq=seq + 1,
            role="assistant",
            content_md=None,
            status="no_reply",
            sources=[],
            meta={},
        )
        self.session.add_all([user_message, assistant_message])
        chat.messages_count += 2
        chat.updated_at = datetime.now(UTC)
        await self.session.commit()
        return Turn(chat=chat, user_message=user_message, assistant_message=assistant_message)

    async def list_chats(
        self,
        user_id: int,
        *,
        limit: int = 15,
        cursor: str | None = None,
    ) -> tuple[list[Chat], str | None]:
        """Чаты владельца с сообщениями, сначала самые свежие."""
        stmt = select(Chat).where(Chat.user_id == user_id, Chat.messages_count > 0)
        if cursor:
            position = decode_cursor(cursor)
            stmt = stmt.where(
                tuple_(Chat.updated_at, Chat.id) < tuple_(position.updated_at, position.chat_id)
            )
        stmt = stmt.order_by(Chat.updated_at.desc(), Chat.id.desc()).limit(limit + 1)
        rows = list((await self.session.scalars(stmt)).all())
        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = encode_cursor(page[-1]) if has_more and page else None
        return page, next_cursor

    async def list_messages(
        self,
        chat_id: int,
        user_id: int,
        *,
        limit: int = 20,
        before_seq: int | None = None,
    ) -> MessagePage:
        """Лента чата владельца: последние `limit` или всё старше `before_seq`."""
        await self.get_chat(chat_id, user_id)
        stmt = select(Message).where(Message.chat_id == chat_id)
        if before_seq is not None:
            stmt = stmt.where(Message.seq < before_seq)
        stmt = stmt.order_by(Message.seq.desc()).limit(limit + 1)
        rows = list((await self.session.scalars(stmt)).all())
        has_more = len(rows) > limit
        page = list(reversed(rows[:limit]))
        oldest_seq = page[0].seq if page else None
        return MessagePage(items=page, has_more=has_more, oldest_seq=oldest_seq)

    async def finish_message(
        self,
        message_id: int,
        *,
        user_id: int,
        content_md: str | None,
        status: str,
        sources: Sequence[dict] | None = None,
        meta: dict | None = None,
        reasoning_md: str | None = None,
    ) -> Message:
        """Заменить плейсхолдер финальным статусом; повторный вызов безопасен.

        Stop-эндпоинт пишет снимок `stopped` сразу, а терминальное событие
        пайплайна приходит позже с более полным текстом — оно и должно
        победить. Уже финальные статусы (`grounded`, `ungrounded`, `no_answer`)
        повторно не перезаписываются.

        Сначала блокируется строка чата, затем сообщения: тот же порядок
        `Chat → Message`, что у `delete_chat` и `create_turn`. Без блокировки
        чата удаление и финиш ответа не сериализуются, а один `FOR UPDATE` по
        join не гарантирует свежесть строки сообщения под READ COMMITTED.
        """
        chat = await self.session.scalar(
            select(Chat)
            .join(Message, Message.chat_id == Chat.id)
            .where(Message.id == message_id, Chat.user_id == user_id)
            .with_for_update(of=Chat)
        )
        if chat is None:
            raise ChatNotFound(message_id)
        message = await self.session.scalar(
            select(Message).where(Message.id == message_id).with_for_update()
        )
        if message is None or message.role != "assistant":
            raise ChatNotFound(message_id)
        if message.status not in {"no_reply", "stopped"}:
            return message
        message.content_md = content_md or None
        message.reasoning_md = reasoning_md or None
        message.status = status
        message.sources = list(sources or [])
        message.meta = dict(meta or {})
        await self.session.commit()
        return message

    async def delete_chat(
        self, chat_id: int, user_id: int, *, on_chat: Callable[[int], None] | None = None
    ) -> None:
        """Жёстко удалить один чат владельца; `on_chat(chat_id)` до удаления.

        Строка чата блокируется `FOR UPDATE` до проверки владения и вызова
        `on_chat`: это сериализует удаление с `create_turn`/`finish_message`
        (порядок блокировок `Chat → Message`) и не даёт чужому запросу
        остановить чужой стрим. Каскад сообщений и оценок обеспечивает БД.
        """
        chat = await self.session.scalar(
            select(Chat)
            .where(Chat.id == chat_id, Chat.user_id == user_id)
            .with_for_update()
        )
        if chat is None:
            raise ChatNotFound(chat_id)
        if on_chat is not None:
            on_chat(chat.id)
        await self.session.execute(delete(Chat).where(Chat.id == chat.id))
        await self.session.commit()

    async def delete_history(
        self, user_id: int, *, on_chat: Callable[[int], None] | None = None
    ) -> int:
        """Жёстко удалить все чаты владельца; каскад чистит сообщения и оценки.

        `on_chat(chat_id)` вызывается до удаления (остановка активных стримов).
        Возвращает число удалённых чатов, включая `0`.
        """
        chat_ids = list(
            (await self.session.scalars(select(Chat.id).where(Chat.user_id == user_id))).all()
        )
        if on_chat is not None:
            for chat_id in chat_ids:
                on_chat(chat_id)
        if chat_ids:
            await self.session.execute(delete(Chat).where(Chat.user_id == user_id))
        await self.session.commit()
        return len(chat_ids)

    async def load_history(
        self, chat_id: int, *, before_seq: int, limit: int | None = None
    ) -> list[ChatMessage]:
        """Предыдущие реплики для промпта: старые → новые, без текущей пары."""
        limit = limit or self.settings.HISTORY_MESSAGES
        stmt = (
            select(Message)
            .where(Message.chat_id == chat_id, Message.seq < before_seq)
            .order_by(Message.seq.desc())
            .limit(limit)
        )
        rows = list((await self.session.scalars(stmt)).all())
        result: list[ChatMessage] = []
        for message in reversed(rows):
            if message.role == "assistant":
                status = message.status if message.status in {"no_reply", "stopped"} else "ok"
            else:
                status = "ok"
            result.append(
                ChatMessage(
                    role=message.role,  # type: ignore[arg-type]
                    content=message.content_md or "",
                    status=status,  # type: ignore[arg-type]
                )
            )
        return result
