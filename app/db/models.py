"""Модели базы знаний: `kb_documents` и `kb_chunks`.

DDL — docs/research/04-knowledge-base.md FR-2/FR-3 (KB-03, KB-12, KB-23).
Текст чанка в PostgreSQL не хранится: источник — `md/` и payload Qdrant.
"""

from datetime import datetime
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
)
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
