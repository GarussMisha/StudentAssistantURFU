"""Аккаунты и оценки: `sessions`, `message_ratings`, удаление служебного пользователя.

Revision ID: 0003_accounts_and_ratings
Revises: 0002_chat_tables
Create Date: 2026-12-05

M3 делает аккаунт единственным входом: появляются серверные сессии (SHA-256 токена)
и оценки ответов, а служебный пользователь с демо-историей удаляется каскадом.
Адрес служебной записи — литерал `system@urfu.local`, независимый от настроек.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_accounts_and_ratings"
down_revision: str | None = "0002_chat_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SERVICE_USER_EMAIL = "system@urfu.local"
DISABLED_PASSWORD_HASH = "!disabled"
CONSENT_VERSION = "2026-11-25"


def upgrade() -> None:
    op.create_table(
        "sessions",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=True), primary_key=True
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False, unique=True),
        sa.Column("csrf_token", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sessions_user", "sessions", ["user_id"])
    op.create_index("ix_sessions_expires", "sessions", ["expires_at"])

    op.create_table(
        "message_ratings",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=True), primary_key=True
        ),
        sa.Column(
            "message_id",
            sa.BigInteger(),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("comment", sa.String(length=1000), nullable=True),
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
            "value IN ('like','dislike')",
            name="ck_message_ratings_value",
        ),
    )
    op.create_index("ix_ratings_user", "message_ratings", ["user_id"])

    # Служебный пользователь и его демо-история больше не нужны: каскад чистит
    # чаты, сообщения и (на будущее) оценки.
    op.execute(
        sa.text("DELETE FROM users WHERE email = :email").bindparams(
            email=SERVICE_USER_EMAIL
        )
    )


def downgrade() -> None:
    op.drop_index("ix_ratings_user", table_name="message_ratings")
    op.drop_table("message_ratings")
    op.drop_index("ix_sessions_expires", table_name="sessions")
    op.drop_index("ix_sessions_user", table_name="sessions")
    op.drop_table("sessions")

    # Вернуть служебную запись с заведомо невалидным хешем; удалённые чаты
    # не восстанавливаются (это были демонстрационные данные).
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
