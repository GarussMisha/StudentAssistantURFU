"""Создание таблиц базы знаний: kb_documents и kb_chunks.

Revision ID: 0001_kb_tables
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_kb_tables"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "kb_documents",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=True), primary_key=True
        ),
        sa.Column("doc_key", sa.String(length=120), nullable=False, unique=True),
        sa.Column("file", sa.String(length=260), nullable=False, unique=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("material_type", sa.Text(), nullable=False),
        sa.Column("source_sha256", sa.LargeBinary(), nullable=True),
        sa.Column("content_sha256", sa.LargeBinary(), nullable=True),
        sa.Column("md_path", sa.String(length=300), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("chunks_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_mtime", sa.DateTime(timezone=True), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "material_type IN ('gost','standard','book','article','methodical','other')",
            name="ck_kb_documents_material_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending','converting','chunking','embedding',"
            "'indexed','failed','removed')",
            name="ck_kb_documents_status",
        ),
        sa.CheckConstraint(
            "status <> 'indexed' OR source_sha256 IS NOT NULL",
            name="ck_kb_documents_indexed_sha",
        ),
    )

    op.create_table(
        "kb_chunks",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=True), primary_key=True
        ),
        sa.Column(
            "document_id",
            sa.BigInteger(),
            sa.ForeignKey("kb_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chunk_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("heading_path", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("text_sha256", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "document_id", "chunk_index", name="uq_kb_chunks_doc_index"
        ),
    )
    op.create_index("ix_kb_chunks_doc", "kb_chunks", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_kb_chunks_doc", table_name="kb_chunks")
    op.drop_table("kb_chunks")
    op.drop_table("kb_documents")
