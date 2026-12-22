"""Размышления модели: `messages.reasoning_md`.

Revision ID: 0004_message_reasoning
Revises: 0003_accounts_and_ratings
Create Date: 2026-12-22

Веб-чат показывает «этап думать» модели отдельным сворачиваемым блоком: размышления
сохраняются в сообщение (`reasoning_md`, nullable) и отдаются в ленте рядом с
`content_md`. На историю диалога для LLM поле не влияет.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_message_reasoning"
down_revision: str | None = "0003_accounts_and_ratings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("reasoning_md", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "reasoning_md")