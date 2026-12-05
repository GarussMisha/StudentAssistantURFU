"""Чаты и сообщения: users, chats, messages и служебный пользователь.

Revision ID: 0002_chat_tables
Revises: 0001_kb_tables
Create Date: 2026-12-02

До появления аутентификации (M3) все чаты принадлежат служебной записи
`system@urfu.local`; войти под ней нельзя, пароль — заведомо невалидный хеш.
Адрес и версия согласия зафиксированы литералами, чтобы ревизия не зависела от
настроек приложения (M3 удаляет `SERVICE_USER_EMAIL`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_chat_tables"
down_revision: str | None = "0001_kb_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SERVICE_USER_EMAIL = "system@urfu.local"
DISABLED_PASSWORD_HASH = "!disabled"
CONSENT_VERSION = "2026-11-25"


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=True), primary_key=True
        ),
        sa.Column("email", sa.String(length=254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consent_version", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "chats",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=True), primary_key=True
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column(
            "messages_count", sa.Integer(), nullable=False, server_default="0"
        ),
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
    )
    op.create_index(
        "ix_chats_user_activity",
        "chats",
        ["user_id", "updated_at", "id"],
    )

    op.create_table(
        "messages",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=True), primary_key=True
        ),
        sa.Column(
            "chat_id",
            sa.BigInteger(),
            sa.ForeignKey("chats.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column(
            "sources",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "meta",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "role IN ('user','assistant')", name="ck_messages_role"
        ),
        sa.CheckConstraint(
            "status IS NULL OR status IN "
            "('grounded','ungrounded','no_answer','no_reply','stopped')",
            name="ck_messages_status",
        ),
        sa.CheckConstraint(
            "(role = 'user' AND content_md IS NOT NULL AND status IS NULL) OR "
            "(role = 'assistant' AND status IS NOT NULL)",
            name="ck_messages_user_content",
        ),
        sa.UniqueConstraint("chat_id", "seq", name="uq_messages_seq"),
    )
    op.create_index("ix_messages_chat_seq", "messages", ["chat_id", "seq"])

    connection = op.get_bind()
    connection.execute(
        sa.text(
            "INSERT INTO users (email, password_hash, consent_at, consent_version) "
            "SELECT CAST(:email AS varchar(254)), :password_hash, now(), :version "
            "WHERE NOT EXISTS (SELECT 1 FROM users WHERE email = :email)"
        ),
        {
            "email": SERVICE_USER_EMAIL,
            "password_hash": DISABLED_PASSWORD_HASH,
            "version": CONSENT_VERSION,
        },
    )


def downgrade() -> None:
    op.drop_index("ix_messages_chat_seq", table_name="messages")
    op.drop_table("messages")
    op.drop_index("ix_chats_user_activity", table_name="chats")
    op.drop_table("chats")
    op.drop_table("users")
