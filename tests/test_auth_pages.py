"""Страницы входа и регистрации: формы, cookie, ошибки и CSRF (нужен TEST_DATABASE_URL)."""


import httpx
import pytest
from app.core.config import get_settings
from app.db.models import User
from app.db.session import get_session
from app.main import create_app
from app.services.sessions import CSRF_COOKIE, SESSION_COOKIE
from app.services.throttle import (
    LoginThrottle,
    RegistrationThrottle,
    get_login_throttle,
    get_registration_throttle,
)
from sqlalchemy import select

pytestmark = pytest.mark.requires_db


def _app(factory, registration_throttle: RegistrationThrottle, login_throttle: LoginThrottle):
    app = create_app()

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_registration_throttle] = lambda: registration_throttle
    app.dependency_overrides[get_login_throttle] = lambda: login_throttle
    return app


def _client(
    factory,
    throttle: RegistrationThrottle | None = None,
    client_ip: str = "127.0.0.1",
    login_throttle: LoginThrottle | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=_app(
                factory,
                throttle or RegistrationThrottle(),
                login_throttle or LoginThrottle(),
            ),
            client=(client_ip, 123),
        ),
        base_url="http://test",
    )


async def _register(client, email="student@urfu.ru", password="пароль123"):
    await client.get("/auth")
    csrf = client.cookies.get(CSRF_COOKIE)
    return await client.post(
        "/auth/register",
        data={
            "csrf_token": csrf,
            "email": email,
            "password": password,
            "password_confirm": password,
            "consent": "on",
        },
    )


async def test_auth_page_renders_forms_and_sets_csrf_cookie(db_factory):
    async with _client(db_factory) as client:
        response = await client.get("/auth")

    assert response.status_code == 200
    assert "Вход" in response.text
    assert "Регистрация" in response.text
    assert 'name="consent"' in response.text
    assert "Я принимаю" in response.text
    assert "условия использования сайта" in response.text
    assert "согласие на обработку персональных данных" in response.text
    assert "Условия использования и обработка персональных данных" in response.text
    assert "Условия использования сайта" in response.text
    assert "Согласие на обработку персональных данных" in response.text
    assert "рекламные трекеры и сторонние скрипты не используются" in response.text
    assert f"Версия правил: {get_settings().CONSENT_VERSION}" in response.text
    assert "Забыли пароль?" in response.text
    assert "garussm@gmail.com" in response.text
    assert 'name="csrf_token"' in response.text
    assert client.cookies.get(CSRF_COOKIE)
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


async def test_register_creates_user_and_redirects(db_factory):
    async with _client(db_factory) as client:
        response = await _register(client)

        assert response.status_code == 303
        assert response.headers["location"] == "/"
        assert client.cookies.get(SESSION_COOKIE)
        assert client.cookies.get(CSRF_COOKIE) != "anon"

        async with db_factory() as session:
            user = (await session.scalars(select(User))).one()
        assert user.email == "student@urfu.ru"
        assert user.consent_version == get_settings().CONSENT_VERSION


async def test_register_field_errors_are_rendered(db_factory):
    async with _client(db_factory) as client:
        await client.get("/auth")
        response = await client.post(
            "/auth/register",
            data={
                "csrf_token": client.cookies.get(CSRF_COOKIE),
                "email": "не-email",
                "password": "short",
                "password_confirm": "other",
            },
        )

    assert response.status_code == 200
    assert "Введите корректный email" in response.text
    assert "Пароль должен быть от 8 до 128 символов" in response.text
    assert "Пароли не совпадают" in response.text
    assert "Отметьте согласие" in response.text
    assert not client.cookies.get(SESSION_COOKIE)


async def test_login_success_and_local_next(db_factory):
    async with _client(db_factory) as client:
        await _register(client)
        csrf = client.cookies.get(CSRF_COOKIE)
        response = await client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "email": " STUDENT@urfu.ru ",
                "password": "пароль123",
                "next": "/profile",
            },
        )

    assert response.status_code == 303
    assert response.headers["location"] == "/profile"


async def test_login_external_next_falls_back_to_root(db_factory):
    async with _client(db_factory) as client:
        await _register(client)
        csrf = client.cookies.get(CSRF_COOKIE)
        response = await client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "email": "student@urfu.ru",
                "password": "пароль123",
                "next": "//evil.com",
            },
        )

    assert response.status_code == 303
    assert response.headers["location"] == "/"


async def test_login_failure_shows_generic_message(db_factory):
    async with _client(db_factory) as client:
        await _register(client)
        csrf = client.cookies.get(CSRF_COOKIE)
        response = await client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "email": "student@urfu.ru",
                "password": "неверный",
            },
        )

    assert response.status_code == 200
    assert "Неверный email или пароль" in response.text


async def test_login_returns_429_after_five_failures(db_factory):
    login_throttle = LoginThrottle()
    async with _client(db_factory, login_throttle=login_throttle) as client:
        await _register(client)
        csrf = client.cookies.get(CSRF_COOKIE)
        failed = []
        for _ in range(5):
            failed.append(
                await client.post(
                    "/auth/login",
                    data={
                        "csrf_token": csrf,
                        "email": "student@urfu.ru",
                        "password": "неверный",
                    },
                )
            )
        locked = await client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "email": "student@urfu.ru",
                "password": "пароль123",
            },
        )

    assert [response.status_code for response in failed] == [200] * 5
    assert locked.status_code == 429
    assert locked.headers["Retry-After"]
    assert "Слишком много попыток входа" in locked.text


async def test_missing_csrf_is_rejected(db_factory):
    async with _client(db_factory) as client:
        response = await client.post(
            "/auth/login",
            data={"email": "student@urfu.ru", "password": "пароль123"},
        )

    assert response.status_code == 403


async def test_authenticated_user_is_redirected_from_auth(db_factory):
    async with _client(db_factory) as client:
        await _register(client)
        response = await client.get("/auth")

    assert response.status_code == 303
    assert response.headers["location"] == "/"


async def test_logs_contain_user_id_but_not_password(db_factory, caplog):
    marker = "УНИКАЛЬНЫЙ_ПАРОЛЬ_999"
    async with _client(db_factory) as client:
        with caplog.at_level("INFO"):
            await _register(client, password=marker)
            await client.get("/api/chats")

    assert marker not in caplog.text
    assert "user_id" in caplog.text
    assert "request_id" in caplog.text


async def test_chat_page_requires_session_and_logout_works(db_factory):
    async with _client(db_factory) as client:
        anonymous = await client.get("/", follow_redirects=False)
        assert anonymous.status_code == 303
        assert anonymous.headers["location"] == "/auth?next=/"

        await _register(client)
        page = await client.get("/")
        assert page.status_code == 200
        assert "Чем помочь с проектом?" in page.text
        assert "student@urfu.ru" in page.text

        csrf = client.cookies.get(CSRF_COOKIE)
        logout = await client.post("/auth/logout", data={"csrf_token": csrf})
        assert logout.status_code == 303
        assert logout.headers["location"] == "/auth"
        assert not client.cookies.get(SESSION_COOKIE)


async def test_register_limit_returns_429(db_factory):
    throttle = RegistrationThrottle(max_attempts=1)
    async with _client(db_factory, throttle) as first:
        first_response = await _register(first)
    async with _client(db_factory, throttle) as second:
        second_response = await _register(second, email="second@urfu.ru")

    assert first_response.status_code == 303
    assert second_response.status_code == 429
    assert second_response.headers["Retry-After"]
    assert "Слишком много попыток регистрации" in second_response.text
    async with db_factory() as session:
        users = (await session.scalars(select(User))).all()
    assert [user.email for user in users] == ["student@urfu.ru"]


async def test_register_limit_is_per_ip(db_factory):
    throttle = RegistrationThrottle(max_attempts=1)
    async with _client(db_factory, throttle, client_ip="1.1.1.1") as first:
        await _register(first)
    async with _client(db_factory, throttle, client_ip="1.1.1.1") as blocked:
        blocked_response = await _register(blocked, email="second@urfu.ru")
    async with _client(db_factory, throttle, client_ip="10.0.0.2") as other:
        allowed = await _register(other, email="third@urfu.ru")

    assert blocked_response.status_code == 429
    assert allowed.status_code == 303


@pytest.mark.parametrize("consent", ["", "1", "true"])
async def test_consent_must_be_expected_value(db_factory, consent):
    async with _client(db_factory) as client:
        await client.get("/auth")
        response = await client.post(
            "/auth/register",
            data={
                "csrf_token": client.cookies.get(CSRF_COOKIE),
                "email": "student@urfu.ru",
                "password": "пароль123",
                "password_confirm": "пароль123",
                "consent": consent,
            },
        )

    assert response.status_code == 200
    assert "Отметьте согласие" in response.text
    assert not client.cookies.get(SESSION_COOKIE)
    async with db_factory() as session:
        assert (await session.scalars(select(User))).all() == []
