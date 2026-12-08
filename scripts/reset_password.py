"""CLI ручного сброса пароля.

Запуск: `uv run python scripts/reset_password.py --email user@urfu.ru`.
Коды возврата: 0 — пароль сброшен, 1 — пользователь не найден, 2 — ошибка
конфигурации/подключения. Пароль печатается один раз в stdout, в логи и БД в
открытом виде не попадает.
"""

import argparse
import asyncio
import secrets
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.models import User, UserSession  # noqa: E402
from app.db.session import dispose_engine, get_sessionmaker  # noqa: E402
from app.services.auth import normalize_email  # noqa: E402
from app.services.passwords import hash_password  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
)

EXIT_OK = 0
EXIT_NOT_FOUND = 1
EXIT_CONFIG = 2

PASSWORD_LENGTH = 16
# base58 без похожих символов: 0, O, 1, l, I.
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def generate_password(length: int = PASSWORD_LENGTH) -> str:
    """Случайный пароль из допустимого алфавита."""
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


async def reset_password(factory: async_sessionmaker[AsyncSession], email: str) -> str | None:
    """Сменить пароль и отозвать все сессии; `None`, если email не найден."""
    normalized = normalize_email(email)
    async with factory() as session:
        user = await session.scalar(select(User).where(User.email == normalized))
        if user is None:
            return None
        new_password = generate_password()
        user.password_hash = hash_password(new_password)
        await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
        await session.commit()
        return new_password


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reset_password.py",
        description="Сбросить пароль пользователя и отозвать его сессии",
    )
    parser.add_argument("--email", required=True, help="email пользователя")
    return parser


async def _run(
    args: argparse.Namespace,
    factory: async_sessionmaker[AsyncSession],
) -> int:
    password = await reset_password(factory, args.email)
    if password is None:
        print("пользователь с таким email не найден", file=sys.stderr)
        return EXIT_NOT_FOUND
    print(password)
    return EXIT_OK


async def _run_with_cleanup(
    args: argparse.Namespace,
    factory: async_sessionmaker[AsyncSession],
) -> int:
    """Выполнить сброс и всегда закрыть движок (п.32 плана)."""
    try:
        return await _run(args, factory)
    finally:
        await dispose_engine()


def main(
    argv: Sequence[str] | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        factory = session_factory or get_sessionmaker()
        return asyncio.run(_run_with_cleanup(args, factory))
    except Exception as exc:  # noqa: BLE001 — конфигурация или подключение к БД
        print(f"ошибка конфигурации: {exc}", file=sys.stderr)
        return EXIT_CONFIG


if __name__ == "__main__":
    sys.exit(main())
