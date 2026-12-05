"""Модели базы знаний: `kb_documents` и `kb_chunks`.

DDL — docs/research/04-knowledge-base.md FR-2/FR-3 (KB-03, KB-12, KB-23).
Текст чанка в PostgreSQL не хранится: источник — `md/` и payload Qdrant.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

MATERIAL_TYPES = ("gost", "standard", "book", "article", "methodical", "other")
DOCUMENT_STATUSES = (
    "pending",
    "converting",
    "chunking",
    "embedding",
    "indexed",
    "failed",
    "removed",
)
INTERMEDIATE_STATUSES = ("pending", "converting", "chunking", "embedding")

_MATERIAL_TYPES_SQL = ", ".join(f"'{value}'" for value in MATERIAL_TYPES)
_STATUSES_SQL = ", ".join(f"'{value}'" for value in DOCUMENT_STATUSES)


class KbDocument(Base):
    """Состояние обработки документа корпуса."""

    __tablename__ = "kb_documents"
    __table_args__ = (
        CheckConstraint(
            f"material_type IN ({_MATERIAL_TYPES_SQL})",
            name="ck_kb_documents_material_type",
        ),
        CheckConstraint(
            f"status IN ({_STATUSES_SQL})",
            name="ck_kb_documents_status",
        ),
        CheckConstraint(
            "status <> 'indexed' OR source_sha256 IS NOT NULL",
            name="ck_kb_documents_indexed_sha",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    doc_key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    file: Mapped[str] = mapped_column(String(260), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    material_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_sha256: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    content_sha256: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    md_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    chunks_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    source_mtime: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    indexed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    removed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    chunks: Mapped[list[KbChunk]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class KbChunk(Base):
    """Реестр метаданных чанков (без текста)."""

    __tablename__ = "kb_chunks"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "chunk_index", name="uq_kb_chunks_doc_index"
        ),
        Index("ix_kb_chunks_doc", "document_id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    document_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("kb_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), unique=True, nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    heading_path: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    text_sha256: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    document: Mapped[KbDocument] = relationship(back_populates="chunks")


MESSAGE_ROLES = ("user", "assistant")
MESSAGE_STATUSES = (
    "grounded",
    "ungrounded",
    "no_answer",
    "no_reply",
    "stopped",
)

_ROLES_SQL = ", ".join(f"'{value}'" for value in MESSAGE_ROLES)
_MESSAGE_STATUSES_SQL = ", ".join(f"'{value}'" for value in MESSAGE_STATUSES)


class User(Base):
    """Пользователь сервиса: email, Argon2id-хеш и согласие с обработкой ПДн."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    consent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    consent_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    chats: Mapped[list[Chat]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    sessions: Mapped[list[UserSession]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    ratings: Mapped[list[MessageRating]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class UserSession(Base):
    """Серверная сессия: SHA-256 токена, CSRF и абсолютный срок.

    Имя `UserSession`, а не `Session`, чтобы не путать с `AsyncSession` SQLAlchemy;
    DDL — docs/research/03 §5.1.
    """

    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_user", "user_id"),
        Index("ix_sessions_expires", "expires_at"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    token_hash: Mapped[bytes] = mapped_column(
        LargeBinary, unique=True, nullable=False
    )
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    user: Mapped[User] = relationship(back_populates="sessions")


class Chat(Base):
    """Чат пользователя; создаётся первым вопросом."""

    __tablename__ = "chats"
    __table_args__ = (
        Index("ix_chats_user_activity", "user_id", "updated_at", "id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    messages_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    user: Mapped[User] = relationship(back_populates="chats")
    messages: Mapped[list[Message]] = relationship(
        back_populates="chat",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Message(Base):
    """Сообщение чата; у ответа ассистента статус задаётся с рождения."""

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("chat_id", "seq", name="uq_messages_seq"),
        CheckConstraint(
            f"role IN ({_ROLES_SQL})",
            name="ck_messages_role",
        ),
        CheckConstraint(
            f"status IS NULL OR status IN ({_MESSAGE_STATUSES_SQL})",
            name="ck_messages_status",
        ),
        CheckConstraint(
            "(role = 'user' AND content_md IS NOT NULL AND status IS NULL) OR "
            "(role = 'assistant' AND status IS NOT NULL)",
            name="ck_messages_user_content",
        ),
        Index("ix_messages_chat_seq", "chat_id", "seq"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    chat_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("chats.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str | None] = mapped_column(Text, nullable=True)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    chat: Mapped[Chat] = relationship(back_populates="messages")
    rating: Mapped[MessageRating | None] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
        passive_deletes=True,
        uselist=False,
    )


RATING_VALUES = ("like", "dislike")

_RATING_VALUES_SQL = ", ".join(f"'{value}'" for value in RATING_VALUES)


class MessageRating(Base):
    """Оценка ответа ассистента; одна на сообщение (`UNIQUE(message_id)`)."""

    __tablename__ = "message_ratings"
    __table_args__ = (
        CheckConstraint(
            f"value IN ({_RATING_VALUES_SQL})",
            name="ck_message_ratings_value",
        ),
        Index("ix_ratings_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    message_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("messages.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    value: Mapped[str] = mapped_column(Text, nullable=False)
    comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    message: Mapped[Message] = relationship(back_populates="rating")
    user: Mapped[User] = relationship(back_populates="ratings")
