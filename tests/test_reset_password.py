"""CLI сброса пароля: генерация, отзыв сессий и коды возврата."""

from datetime import UTC, datetime

from app.db.models import User, UserSession
from app.services.passwords import verify_password
from scripts.reset_password import (
    ALPHABET,
    EXIT_CONFIG,
    EXIT_NOT_FOUND,
    EXIT_OK,
    _run,
    build_parser,
    generate_password,
    main,
    reset_password,
)
from sqlalchemy import select


def test_generated_password_has_no_ambiguous_characters():
    password = generate_password()

    assert len(password) == 16
    assert set(password) <= set(ALPHABET)
    assert not set(password) & set("0O1lI")


async def test_reset_password_updates_hash_and_revokes_sessions(db_factory):
    async with db_factory() as session:
        user = User(
            email="student@urfu.ru",
            password_hash="old-hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        session.add(user)
        await session.flush()
        session.add(
            UserSession(
                user_id=user.id,
                token_hash=b"one",
                csrf_token="a",
                expires_at=datetime.now(UTC),
            )
        )
        await session.commit()

    password = await reset_password(db_factory, " Student@URFU.ru ")
    assert password is not None
    assert len(password) == 16

    async with db_factory() as session:
        saved = (await session.scalars(select(User))).one()
        assert verify_password(saved.password_hash, password)
        assert (await session.scalars(select(UserSession))).all() == []


async def test_reset_password_unknown_email_creates_nothing(db_factory):
    assert await reset_password(db_factory, "nobody@urfu.ru") is None

    async with db_factory() as session:
        assert (await session.scalars(select(User))).all() == []


async def test_run_returns_codes_and_prints_password_once(db_factory, capsys):
    async with db_factory() as session:
        session.add(
            User(
                email="student@urfu.ru",
                password_hash="old-hash",
                consent_at=datetime.now(UTC),
                consent_version="2026-11-25",
            )
        )
        await session.commit()

    parser = build_parser()
    args = parser.parse_args(["--email", "student@urfu.ru"])
    assert await _run(args, db_factory) == EXIT_OK
    output = capsys.readouterr().out.strip()
    assert len(output.splitlines()) == 1
    assert len(output) == 16

    args = parser.parse_args(["--email", "nobody@urfu.ru"])
    assert await _run(args, db_factory) == EXIT_NOT_FOUND


def test_main_reports_configuration_error():
    def broken_factory():
        raise RuntimeError("нет подключения")

    assert (
        main(["--email", "student@urfu.ru"], session_factory=broken_factory)
        == EXIT_CONFIG
    )
