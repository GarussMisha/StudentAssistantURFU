"""Оценки ответов ассистента: идемпотентный upsert и выборка страницы.

Контракт — docs/research/06 FR-2 и документация 03 §5.1: одна оценка на
сообщение, `like`/`dislike`, необязательный комментарий до 1000 символов,
оценивать можно только ответы ассистента своих чатов и не `no_reply`.
"""

from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chat, Message, MessageRating

COMMENT_MAX_LENGTH = 1000


class RatingNotFound(Exception):
    """Сообщение не найдено, чужое или не является ответом ассистента."""


class RatingCommentTooLong(Exception):
    """Комментарий длиннее допустимого."""


def rating_payload(rating: MessageRating | None) -> dict | None:
    """Контракт `{value, comment, updated_at}` или `null`."""
    if rating is None:
        return None
    updated = rating.updated_at
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    return {
        "value": rating.value,
        "comment": rating.comment,
        "updated_at": updated.astimezone(UTC).isoformat(timespec="seconds").replace(
            "+00:00", "Z"
        ),
    }


class RatingService:
    """Операции с оценками в рамках одной async-сессии."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(
        self,
        *,
        user_id: int,
        message_id: int,
        value: str | None,
        comment: str | None = None,
    ) -> MessageRating | None:
        """Создать/изменить оценку или удалить её при `value=None`."""
        message = await self.session.scalar(
            select(Message)
            .join(Chat, Chat.id == Message.chat_id)
            .where(
                Message.id == message_id,
                Message.role == "assistant",
                Chat.user_id == user_id,
            )
        )
        if message is None or message.status == "no_reply":
            raise RatingNotFound(message_id)

        if comment is not None and len(comment) > COMMENT_MAX_LENGTH:
            raise RatingCommentTooLong

        if value is None:
            await self.session.execute(
                delete(MessageRating).where(
                    MessageRating.message_id == message_id
                )
            )
            await self.session.commit()
            return None

        now = datetime.now(UTC)
        stored_comment = comment or None
        stmt = (
            pg_insert(MessageRating)
            .values(
                message_id=message_id,
                user_id=user_id,
                value=value,
                comment=stored_comment,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=[MessageRating.message_id],
                set_={
                    "value": value,
                    "comment": stored_comment,
                    "updated_at": now,
                },
            )
            .returning(MessageRating)
            .execution_options(populate_existing=True)
        )
        rating = await self.session.scalar(stmt)
        await self.session.commit()
        return rating

    async def by_message_ids(
        self, message_ids: list[int]
    ) -> dict[int, MessageRating]:
        """Оценки страницы одним запросом — без N+1."""
        if not message_ids:
            return {}
        rows = (
            await self.session.scalars(
                select(MessageRating).where(
                    MessageRating.message_id.in_(message_ids)
                )
            )
        ).all()
        return {row.message_id: row for row in rows}
