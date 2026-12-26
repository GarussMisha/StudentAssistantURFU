"""Домен чатов: заголовок, курсор, пары сообщений, лента и снимок источников."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from app.db.base import Base
from app.db.models import Chat, Message, MessageRating, User
from app.db.session import normalize_database_url
from app.services.conversations import (
    ChatLimitReached,
    ChatNotFound,
    ConversationService,
    decode_cursor,
    encode_cursor,
    make_chat_title,
)
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
requires_db = pytest.mark.requires_db


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(normalize_database_url(TEST_DATABASE_URL or ""))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        db.add(
            User(
                email="student@urfu.ru",
                password_hash="hash",
                consent_at=datetime.now(UTC),
                consent_version="2026-11-25",
            )
        )
        await db.commit()
        yield db
    await engine.dispose()


@pytest.fixture
async def user(session: AsyncSession) -> User:
    return (await session.scalars(select(User))).one()


def test_title_keeps_short_text():
    assert make_chat_title("Что такое Scrum?") == "Что такое Scrum?"


def test_title_strips_markdown():
    assert make_chat_title("## **Что** такое `Scrum`?") == "Что такое Scrum?"


def test_title_for_uninformative_question():
    assert make_chat_title("🎉🎉") == "Новый чат"
    assert make_chat_title("..") == "Новый чат"


def test_title_cuts_by_word_before_limit():
    text = "Как правильно составить техническое задание на проект по ГОСТу"
    title = make_chat_title(text)

    assert len(title) <= 61
    assert title.endswith("…")
    assert text.startswith(title[:-1])
    assert " " not in title[-2:]


def test_title_cuts_exactly_when_word_is_too_far():
    text = "ОченьДлинноеСловоБезПробелов" * 4
    title = make_chat_title(text)

    assert title == text[:60] + "…"


def test_title_is_unchanged_when_it_fits():
    text = "К" * 60
    assert make_chat_title(text) == text


def test_title_cuts_by_word_when_space_is_far_from_limit():
    text = "А" * 45 + " " + "Б" * 20

    assert make_chat_title(text) == "А" * 45 + "…"


def test_title_cuts_exactly_when_space_is_near_limit():
    text = "А" * 55 + " " + "Б" * 10

    assert make_chat_title(text) == "А" * 55 + " " + "Б" * 4 + "…"


def test_cursor_roundtrip():
    chat = Chat(
        id=42,
        user_id=1,
        title="Чат",
        messages_count=2,
        created_at=datetime.now(UTC),
        updated_at=datetime(2026, 12, 2, 10, 30, tzinfo=UTC),
    )

    cursor = decode_cursor(encode_cursor(chat))

    assert cursor.chat_id == 42
    assert cursor.updated_at == chat.updated_at


@pytest.mark.parametrize("value", ["", "not-base64", "eyJ4IjoxfQ"])
def test_invalid_cursor_is_rejected(value):
    with pytest.raises(ValueError):
        decode_cursor(value)


@requires_db
async def test_first_turn_creates_chat_and_pair(session: AsyncSession, user: User):
    service = ConversationService(session)

    turn = await service.create_turn("Что такое Scrum?", None, user_id=user.id)

    assert turn.chat.title == "Что такое Scrum?"
    assert turn.chat.messages_count == 2
    assert turn.user_message.seq == 1
    assert turn.assistant_message.seq == 2
    assert turn.assistant_message.status == "no_reply"
    assert turn.assistant_message.content_md is None

    assert turn.chat.user_id == user.id


@requires_db
async def test_second_turn_keeps_title_and_increments_seq(session: AsyncSession, user: User):
    service = ConversationService(session)
    first = await service.create_turn("Первый вопрос", None, user_id=user.id)

    second = await service.create_turn("Второй вопрос", first.chat.id, user_id=user.id)

    assert second.chat.id == first.chat.id
    assert second.chat.title == "Первый вопрос"
    assert second.chat.messages_count == 4
    assert (second.user_message.seq, second.assistant_message.seq) == (3, 4)


@requires_db
async def test_chat_limit_is_enforced_without_partial_write(session: AsyncSession, user: User):
    service = ConversationService(session)
    turn = await service.create_turn("Вопрос", None, user_id=user.id)
    chat = turn.chat
    for seq in range(3, 39):
        session.add(
            Message(
                chat_id=chat.id,
                seq=seq,
                role="user" if seq % 2 else "assistant",
                content_md="текст" if seq % 2 else None,
                status=None if seq % 2 else "grounded",
            )
        )
    chat.messages_count = 38
    await session.commit()

    full = await service.create_turn("Последний", chat.id, user_id=user.id)
    assert full.chat.messages_count == 40

    with pytest.raises(ChatLimitReached):
        await service.create_turn("Лишний", chat.id, user_id=user.id)

    count = len((await session.scalars(select(Message).where(Message.chat_id == chat.id))).all())
    assert count == 40


@requires_db
async def test_unknown_chat_is_not_found(session: AsyncSession, user: User):
    service = ConversationService(session)

    with pytest.raises(ChatNotFound):
        await service.create_turn("Вопрос", 9999, user_id=user.id)

    with pytest.raises(ChatNotFound):
        await service.list_messages(9999, user.id)


@requires_db
async def test_chat_list_is_sorted_and_paginated(session: AsyncSession, user: User):
    service = ConversationService(session)
    now = datetime.now(UTC)
    chats = [
        Chat(
            user_id=user.id,
            title=f"Чат {index}",
            messages_count=2,
            created_at=now,
            updated_at=now - timedelta(hours=index),
        )
        for index in range(3)
    ]
    session.add_all(chats)
    await session.commit()

    first, cursor = await service.list_chats(user.id, limit=2)
    assert [chat.title for chat in first] == ["Чат 0", "Чат 1"]
    assert cursor is not None

    second, next_cursor = await service.list_chats(user.id, limit=2, cursor=cursor)
    assert [chat.title for chat in second] == ["Чат 2"]
    assert next_cursor is None


@requires_db
async def test_chat_list_skips_empty_chats(session: AsyncSession, user: User):
    service = ConversationService(session)
    session.add(
        Chat(
            user_id=user.id,
            title="Пустой",
            messages_count=0,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await session.commit()

    chats, cursor = await service.list_chats(user.id)

    assert chats == []
    assert cursor is None


@requires_db
async def test_message_page_and_before_seq(session: AsyncSession, user: User):
    service = ConversationService(session)
    turn = await service.create_turn("Вопрос", None, user_id=user.id)
    chat = turn.chat
    for seq in range(3, 7):
        session.add(
            Message(
                chat_id=chat.id,
                seq=seq,
                role="user" if seq % 2 else "assistant",
                content_md="текст" if seq % 2 else None,
                status=None if seq % 2 else "grounded",
            )
        )
    chat.messages_count = 6
    await session.commit()

    page = await service.list_messages(chat.id, user.id, limit=2)
    assert [message.seq for message in page.items] == [5, 6]
    assert page.has_more is True
    assert page.oldest_seq == 5

    older = await service.list_messages(chat.id, user.id, limit=2, before_seq=5)
    assert [message.seq for message in older.items] == [3, 4]
    assert older.has_more is True
    assert older.oldest_seq == 3


@requires_db
async def test_finish_message_is_idempotent_and_keeps_snapshot(session: AsyncSession, user: User):
    service = ConversationService(session)
    turn = await service.create_turn("Вопрос", None, user_id=user.id)
    sources = [
        {
            "source_no": 1,
            "chunk_id": "chunk-1",
            "doc_key": "doc",
            "document_title": "Документ",
            "material_type": "book",
            "heading_path": "Документ > Раздел",
            "snippet": "фрагмент",
        }
    ]

    finished = await service.finish_message(
        turn.assistant_message.id,
        user_id=user.id,
        content_md="Ответ [1].",
        status="grounded",
        sources=sources,
        meta={"attempts": 1},
    )
    assert finished.status == "grounded"
    assert finished.sources == sources
    assert finished.meta == {"attempts": 1}

    again = await service.finish_message(
        turn.assistant_message.id,
        user_id=user.id,
        content_md="Другой",
        status="ungrounded",
    )
    assert again.status == "grounded"
    assert again.content_md == "Ответ [1]."
    assert again.sources == sources


@requires_db
async def test_stopped_empty_message_is_saved(session: AsyncSession, user: User):
    service = ConversationService(session)
    turn = await service.create_turn("Вопрос", None, user_id=user.id)

    stopped = await service.finish_message(
        turn.assistant_message.id,
        user_id=user.id,
        content_md="",
        status="stopped",
        sources=[],
        meta={},
    )

    assert stopped.status == "stopped"
    assert stopped.content_md is None
    assert stopped.sources == []


@requires_db
async def test_terminal_stopped_write_replaces_stop_snapshot(session: AsyncSession, user: User):
    service = ConversationService(session)
    turn = await service.create_turn("Вопрос", None, user_id=user.id)

    snapshot = await service.finish_message(
        turn.assistant_message.id,
        user_id=user.id,
        content_md="Частичный ответ",
        status="stopped",
        sources=[],
        meta={},
    )
    assert snapshot.content_md == "Частичный ответ"

    final = await service.finish_message(
        turn.assistant_message.id,
        user_id=user.id,
        content_md="Частичный ответ целиком",
        status="stopped",
        sources=[],
        meta={"attempts": 1},
    )

    assert final.content_md == "Частичный ответ целиком"
    assert final.status == "stopped"
    assert final.meta == {"attempts": 1}


@requires_db
async def test_finish_message_serializes_competing_writes(db_factory):
    async with db_factory() as setup:
        user = User(
            email="student@urfu.ru",
            password_hash="hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        setup.add(user)
        await setup.commit()
        turn = await ConversationService(setup).create_turn("Вопрос", None, user_id=user.id)
    message_id = turn.assistant_message.id
    chat_id = turn.chat.id
    user_id = user.id

    async def stop_write():
        async with db_factory() as session:
            return await ConversationService(session).finish_message(
                message_id,
                user_id=user_id,
                content_md="Частичный ответ",
                status="stopped",
                sources=[],
                meta={},
            )

    async with db_factory() as terminal:
        # Терминальное событие уже держит строку чата, но ещё не закоммитило статус.
        await terminal.execute(
            select(Chat).where(Chat.id == chat_id).with_for_update()
        )
        pending = asyncio.create_task(stop_write())
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(pending), timeout=0.1)
        assert not pending.done()

        await terminal.execute(
            update(Message)
            .where(Message.id == message_id)
            .values(content_md="Полный ответ", status="grounded")
        )
        await terminal.commit()

    result = await pending
    assert result.status == "grounded"
    assert result.content_md == "Полный ответ"


@requires_db
async def test_history_skips_current_turn_and_maps_statuses(session: AsyncSession, user: User):
    service = ConversationService(session)
    first = await service.create_turn("Первый", None, user_id=user.id)
    await service.finish_message(
        first.assistant_message.id,
        user_id=user.id,
        content_md="Первый ответ",
        status="grounded",
    )
    second = await service.create_turn("Второй", first.chat.id, user_id=user.id)

    history = await service.load_history(first.chat.id, before_seq=second.user_message.seq)

    assert [message.role for message in history] == ["user", "assistant"]
    assert history[0].content == "Первый"
    assert history[1].content == "Первый ответ"


@requires_db
async def test_other_user_cannot_read_or_finish_foreign_chat(session: AsyncSession, user: User):
    service = ConversationService(session)
    turn = await service.create_turn("Вопрос", None, user_id=user.id)
    other = User(
        email="other@urfu.ru",
        password_hash="hash",
        consent_at=datetime.now(UTC),
        consent_version="2026-11-25",
    )
    session.add(other)
    await session.commit()

    with pytest.raises(ChatNotFound):
        await service.get_chat(turn.chat.id, other.id)
    with pytest.raises(ChatNotFound):
        await service.list_messages(turn.chat.id, other.id)
    with pytest.raises(ChatNotFound):
        await service.finish_message(
            turn.assistant_message.id,
            user_id=other.id,
            content_md="Чужой ответ",
            status="grounded",
        )

    assert await service.get_chat(turn.chat.id, user.id) is not None


@requires_db
async def test_delete_history_removes_only_owner_chats(session: AsyncSession, user: User):
    service = ConversationService(session)
    first = await service.create_turn("Первый", None, user_id=user.id)
    second = await service.create_turn("Второй", None, user_id=user.id)
    other = User(
        email="other@urfu.ru",
        password_hash="hash",
        consent_at=datetime.now(UTC),
        consent_version="2026-11-25",
    )
    session.add(other)
    await session.commit()
    await service.create_turn("Чужой", None, user_id=other.id)

    stopped: list[int] = []
    removed = await service.delete_history(user.id, on_chat=stopped.append)

    assert removed == 2
    assert set(stopped) == {first.chat.id, second.chat.id}
    remaining = (await session.scalars(select(Chat))).all()
    assert [chat.user_id for chat in remaining] == [other.id]
    other_chats, _ = await service.list_chats(other.id)
    assert len(other_chats) == 1


@requires_db
async def test_delete_chat_removes_one_owner_chat_with_cascade(
    session: AsyncSession, user: User
):
    service = ConversationService(session)
    first = await service.create_turn("Первый", None, user_id=user.id)
    second = await service.create_turn("Второй", None, user_id=user.id)
    other = User(
        email="other@urfu.ru",
        password_hash="hash",
        consent_at=datetime.now(UTC),
        consent_version="2026-11-25",
    )
    session.add(other)
    await session.commit()
    foreign = await service.create_turn("Чужой", None, user_id=other.id)
    session.add(
        MessageRating(message_id=first.assistant_message.id, user_id=user.id, value="like")
    )
    await session.commit()

    stopped: list[int] = []
    await service.delete_chat(first.chat.id, user.id, on_chat=stopped.append)

    assert stopped == [first.chat.id]
    assert await session.scalar(select(Chat).where(Chat.id == first.chat.id)) is None
    assert (
        await session.scalar(
            select(func.count()).select_from(Message).where(Message.chat_id == first.chat.id)
        )
    ) == 0
    assert (
        await session.scalar(
            select(func.count())
            .select_from(MessageRating)
            .where(MessageRating.message_id == first.assistant_message.id)
        )
    ) == 0
    remaining = set((await session.scalars(select(Chat.id))).all())
    assert remaining == {second.chat.id, foreign.chat.id}
    assert (
        await session.scalar(
            select(func.count()).select_from(Message).where(Message.chat_id == second.chat.id)
        )
    ) == 2
    with pytest.raises(ChatNotFound):
        await service.finish_message(
            first.assistant_message.id,
            user_id=user.id,
            content_md="Поздний ответ",
            status="grounded",
        )


@requires_db
async def test_delete_chat_rejects_foreign_and_repeated(
    session: AsyncSession, user: User
):
    service = ConversationService(session)
    own = await service.create_turn("Свой", None, user_id=user.id)
    other = User(
        email="other@urfu.ru",
        password_hash="hash",
        consent_at=datetime.now(UTC),
        consent_version="2026-11-25",
    )
    session.add(other)
    await session.commit()
    foreign = await service.create_turn("Чужой", None, user_id=other.id)
    stopped: list[int] = []

    with pytest.raises(ChatNotFound):
        await service.delete_chat(foreign.chat.id, user.id, on_chat=stopped.append)
    with pytest.raises(ChatNotFound):
        await service.delete_chat(999_999, user.id, on_chat=stopped.append)
    assert stopped == []
    assert await session.scalar(select(Chat).where(Chat.id == foreign.chat.id)) is not None
    assert await session.scalar(select(Chat).where(Chat.id == own.chat.id)) is not None

    await service.delete_chat(own.chat.id, user.id, on_chat=stopped.append)
    assert stopped == [own.chat.id]
    with pytest.raises(ChatNotFound):
        await service.delete_chat(own.chat.id, user.id, on_chat=stopped.append)
    assert stopped == [own.chat.id]
    assert await session.scalar(select(Chat).where(Chat.id == foreign.chat.id)) is not None


@requires_db
async def test_delete_chat_waits_for_chat_lock(db_factory):
    async with db_factory() as setup:
        user = User(
            email="student@urfu.ru",
            password_hash="hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        setup.add(user)
        await setup.commit()
        turn = await ConversationService(setup).create_turn(
            "Вопрос", None, user_id=user.id
        )
    chat_id = turn.chat.id
    user_id = user.id

    async def delete():
        async with db_factory() as session:
            await ConversationService(session).delete_chat(chat_id, user_id)

    async with db_factory() as locker:
        await locker.execute(select(Chat).where(Chat.id == chat_id).with_for_update())
        pending = asyncio.create_task(delete())
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(pending), timeout=0.1)
        assert not pending.done()
        await locker.commit()

    await pending
    async with db_factory() as check:
        assert await check.get(Chat, chat_id) is None


@requires_db
async def test_create_turn_waits_for_delete_chat_lock_and_gets_not_found(db_factory):
    async with db_factory() as setup:
        user = User(
            email="student@urfu.ru",
            password_hash="hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        setup.add(user)
        await setup.commit()
        turn = await ConversationService(setup).create_turn(
            "Вопрос", None, user_id=user.id
        )
    chat_id = turn.chat.id
    user_id = user.id

    async def create_turn():
        async with db_factory() as session:
            return await ConversationService(session).create_turn(
                "Ещё вопрос", chat_id, user_id=user_id
            )

    async with db_factory() as deleting:
        await deleting.execute(
            select(Chat).where(Chat.id == chat_id).with_for_update()
        )
        pending = asyncio.create_task(create_turn())
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(pending), timeout=0.1)
        assert not pending.done()
        await ConversationService(deleting).delete_chat(chat_id, user_id)

    with pytest.raises(ChatNotFound):
        await pending
