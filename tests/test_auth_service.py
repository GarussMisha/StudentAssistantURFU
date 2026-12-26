"""AuthService: регистрация, вход, выход и смена пароля (нужен TEST_DATABASE_URL)."""

import time
from datetime import UTC, datetime

import pytest
from app.api.deps import AuthContext
from app.core.config import get_settings
from app.db.models import User, UserSession
from app.services.auth import (
    AuthService,
    InvalidCredentials,
    PasswordChangeError,
    PasswordChangeTooManyAttempts,
    RegistrationError,
    TooManyAttempts,
    safe_next_path,
)
from app.services.sessions import SessionService, hash_token
from app.services.throttle import LoginThrottle, PasswordChangeThrottle
from sqlalchemy import select


def _service(session, throttle=None, password_throttle=None) -> AuthService:
    return AuthService(
        session,
        throttle=throttle or LoginThrottle(),
        password_throttle=password_throttle or PasswordChangeThrottle(),
    )


def _context(user: User, row: UserSession) -> AuthContext:
    return AuthContext(user=user, session=row)


async def test_register_creates_user_and_session(db_factory):
    async with db_factory() as session:
        user, raw_token, row = await _service(session).register(
            email="  Student@URFU.RU  ",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

        assert user.email == "student@urfu.ru"
        assert user.password_hash.startswith("$argon2id$")
        assert user.consent_version == get_settings().CONSENT_VERSION
        assert user.consent_at <= datetime.now(UTC)
        assert row.user_id == user.id
        assert row.token_hash == hash_token(raw_token)


async def test_register_rejects_duplicate_email_in_other_case(db_factory):
    async with db_factory() as session:
        service = _service(session)
        await service.register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

        with pytest.raises(RegistrationError) as error:
            await service.register(
                email="STUDENT@urfu.ru",
                password="пароль123",
                password_confirm="пароль123",
                consent=True,
            )

        assert "email" in error.value.fields


async def test_duplicate_email_runs_dummy_verification(db_factory, monkeypatch):
    async with db_factory() as session:
        service = _service(session)
        await service.register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

        checked: list[str] = []
        monkeypatch.setattr(
            "app.services.auth.verify_dummy_password",
            lambda password: checked.append(password),
        )

        with pytest.raises(RegistrationError) as error:
            await service.register(
                email="STUDENT@urfu.ru",
                password="пароль123",
                password_confirm="пароль123",
                consent=True,
            )

        assert "email" in error.value.fields
        assert checked == ["пароль123"]


async def test_register_maps_unique_race_to_field_error(db_factory, monkeypatch):
    async with db_factory() as setup_session:
        await _service(setup_session).register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

    async with db_factory() as session:
        service = _service(session)

        async def _no_user(_email: str):
            return None

        monkeypatch.setattr(service, "_find_user", _no_user)

        with pytest.raises(RegistrationError) as error:
            await service.register(
                email="STUDENT@urfu.ru",
                password="пароль123",
                password_confirm="пароль123",
                consent=True,
            )

        assert "email" in error.value.fields


async def test_register_validates_fields(db_factory):
    async with db_factory() as session:
        service = _service(session)

        with pytest.raises(RegistrationError) as error:
            await service.register(
                email="не-email",
                password="short",
                password_confirm="other",
                consent=False,
            )

        assert set(error.value.fields) == {
            "email",
            "password",
            "password_confirm",
            "consent",
        }


async def test_login_accepts_normalized_email(db_factory):
    async with db_factory() as session:
        service = _service(session)
        await service.register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

        user, raw_token, row = await service.login(
            email=" STUDENT@urfu.ru ", password="пароль123", ip="127.0.0.1"
        )

        assert user.email == "student@urfu.ru"
        assert row.user_id == user.id
        assert row.token_hash == hash_token(raw_token)


async def test_login_failure_is_generic_and_counts_attempts(db_factory):
    async with db_factory() as session:
        throttle = LoginThrottle()
        service = _service(session, throttle)
        await service.register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

        with pytest.raises(InvalidCredentials):
            await service.login(email="student@urfu.ru", password="неверный", ip="1.1.1.1")
        with pytest.raises(InvalidCredentials):
            await service.login(email="nobody@urfu.ru", password="неверный", ip="1.1.1.1")

        assert throttle.retry_after("student@urfu.ru", "1.1.1.1") is None
        assert throttle.retry_after("nobody@urfu.ru", "1.1.1.1") is None


async def test_login_blocks_after_five_failures(db_factory):
    async with db_factory() as session:
        throttle = LoginThrottle()
        service = _service(session, throttle)
        await service.register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

        for _ in range(5):
            with pytest.raises(InvalidCredentials):
                await service.login(
                    email="student@urfu.ru",
                    password="неверный",
                    ip="2.2.2.2",
                )

        with pytest.raises(TooManyAttempts) as error:
            await service.login(email="student@urfu.ru", password="пароль123", ip="2.2.2.2")
        assert error.value.retry_after > 0


async def test_locked_login_skips_password_and_does_not_extend_block(db_factory, monkeypatch):
    async with db_factory() as session:
        throttle = LoginThrottle()
        service = _service(session, throttle)
        await service.register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )
        now = time.monotonic()
        for attempt in range(5):
            throttle.register_failure("student@urfu.ru", "2.2.2.2", now=now + attempt)
        before = throttle.retry_after("student@urfu.ru", "2.2.2.2", now=now + 5)

        def _forbidden(*_args, **_kwargs):
            raise AssertionError("пароль не должен проверяться при блокировке")

        async def _no_lookup(_email: str):
            raise AssertionError("_find_user не должен вызываться при блокировке")

        monkeypatch.setattr("app.services.auth.verify_password", _forbidden)
        monkeypatch.setattr("app.services.auth.verify_dummy_password", _forbidden)
        monkeypatch.setattr(service, "_find_user", _no_lookup)

        with pytest.raises(TooManyAttempts):
            await service.login(email="student@urfu.ru", password="пароль123", ip="2.2.2.2")

        after = throttle.retry_after("student@urfu.ru", "2.2.2.2", now=now + 5)
        assert after == before


async def test_login_blocks_email_across_ips(db_factory):
    async with db_factory() as session:
        throttle = LoginThrottle(max_email_failures=2)
        service = _service(session, throttle)
        await service.register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

        for ip in ("1.1.1.1", "2.2.2.2"):
            with pytest.raises(InvalidCredentials):
                await service.login(email="student@urfu.ru", password="неверный", ip=ip)

        with pytest.raises(TooManyAttempts):
            await service.login(email="student@urfu.ru", password="пароль123", ip="3.3.3.3")


async def test_change_password_revokes_other_sessions_and_rotates_csrf(
    db_factory,
):
    async with db_factory() as session:
        service = _service(session)
        user, raw_token, current = await service.register(
            email="student@urfu.ru",
            password="старый123",
            password_confirm="старый123",
            consent=True,
        )
        sessions = SessionService(session)
        other_token, other = await sessions.create(user)
        await session.commit()
        old_csrf = current.csrf_token

        new_csrf = await service.change_password(
            _context(user, current),
            current_password="старый123",
            new_password="новый1234",
            new_password_confirm="новый1234",
        )

        assert new_csrf != old_csrf
        assert current.csrf_token == new_csrf
        assert await sessions.find(other_token) is None
        assert await sessions.find(raw_token) is not None
        assert (await session.get(UserSession, other.id)) is None
        # Новый пароль действует, старый — нет.
        with pytest.raises(InvalidCredentials):
            await service.login(
                email="student@urfu.ru",
                password="старый123",
                ip="3.3.3.3",
            )
        await service.login(email="student@urfu.ru", password="новый1234", ip="3.3.3.3")


async def test_change_password_errors(db_factory):
    async with db_factory() as session:
        service = _service(session)
        user, _raw, row = await service.register(
            email="student@urfu.ru",
            password="старый123",
            password_confirm="старый123",
            consent=True,
        )
        context = _context(user, row)

        with pytest.raises(PasswordChangeError) as wrong_current:
            await service.change_password(
                context,
                current_password="неверный",
                new_password="новый1234",
                new_password_confirm="новый1234",
            )
        assert wrong_current.value.code == "invalid_current_password"

        with pytest.raises(PasswordChangeError) as same:
            await service.change_password(
                context,
                current_password="старый123",
                new_password="старый123",
                new_password_confirm="старый123",
            )
        assert same.value.code == "validation_error"

        with pytest.raises(PasswordChangeError) as mismatch:
            await service.change_password(
                context,
                current_password="старый123",
                new_password="новый1234",
                new_password_confirm="другой1234",
            )
        assert mismatch.value.code == "validation_error"


async def test_change_password_is_throttled_after_five_wrong_current(db_factory):
    async with db_factory() as session:
        throttle = PasswordChangeThrottle()
        service = _service(session, password_throttle=throttle)
        user, _raw, row = await service.register(
            email="student@urfu.ru",
            password="старый123",
            password_confirm="старый123",
            consent=True,
        )
        context = _context(user, row)

        for _ in range(5):
            with pytest.raises(PasswordChangeError):
                await service.change_password(
                    context,
                    current_password="неверный",
                    new_password="новый1234",
                    new_password_confirm="новый1234",
                )

        with pytest.raises(PasswordChangeTooManyAttempts) as error:
            await service.change_password(
                context,
                current_password="старый123",
                new_password="новый1234",
                new_password_confirm="новый1234",
            )
        assert error.value.retry_after > 0


async def test_login_rejects_overlong_password_without_argon2(monkeypatch):
    def _fail(*_args):
        raise AssertionError("Argon2 не должен вызываться для пароля длиннее 128")

    monkeypatch.setattr("app.services.auth.verify_password", _fail)
    monkeypatch.setattr("app.services.auth.verify_dummy_password", _fail)
    service = AuthService(object(), throttle=LoginThrottle())

    with pytest.raises(InvalidCredentials):
        await service.login(email="student@urfu.ru", password="x" * 129, ip="127.0.0.1")


async def test_logout_deletes_current_session(db_factory):
    async with db_factory() as session:
        service = _service(session)
        user, raw_token, row = await service.register(
            email="student@urfu.ru",
            password="пароль123",
            password_confirm="пароль123",
            consent=True,
        )

        await service.logout(_context(user, row))

        assert await SessionService(session).find(raw_token) is None
        assert (await session.scalars(select(UserSession))).all() == []


def test_safe_next_path_allows_only_local_paths():
    assert safe_next_path("/profile") == "/profile"
    assert safe_next_path("/chat?x=1") == "/chat?x=1"
    assert safe_next_path("//evil.com") == "/"
    assert safe_next_path("https://evil.com") == "/"
    assert safe_next_path(None) == "/"
    assert safe_next_path("/\\evil.com") == "/"
