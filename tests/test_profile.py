"""Профиль: рендер, смена пароля и защита (нужен TEST_DATABASE_URL)."""


import httpx
import pytest
from app.db.models import Chat, User
from app.db.session import get_session
from app.main import create_app
from app.services.sessions import CSRF_COOKIE
from app.services.throttle import get_password_change_throttle
from sqlalchemy import select

pytestmark = pytest.mark.requires_db


@pytest.fixture(autouse=True)
def _clear_password_throttle():
    throttle = get_password_change_throttle()
    throttle._events.clear()
    yield
    throttle._events.clear()


def _client(factory) -> httpx.AsyncClient:
    app = create_app()

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _register(client, password="пароль123"):
    await client.get("/auth")
    csrf = client.cookies.get(CSRF_COOKIE)
    return await client.post(
        "/auth/register",
        data={
            "csrf_token": csrf,
            "email": "student@urfu.ru",
            "password": password,
            "password_confirm": password,
            "consent": "on",
        },
    )


async def test_profile_requires_session(db_factory):
    async with _client(db_factory) as client:
        response = await client.get("/profile", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/auth?next=/profile"


async def test_profile_renders_account_data(db_factory):
    async with _client(db_factory) as client:
        await _register(client)
        async with db_factory() as session:
            user = (await session.scalars(select(User))).one()
            session.add(Chat(user_id=user.id, title="Чат"))
            await session.commit()

        response = await client.get("/profile")

    assert response.status_code == 200
    assert "student@urfu.ru" in response.text
    assert ">S<" in response.text
    assert "Чатов" in response.text
    assert "Согласие" in response.text
    assert 'name="csrf_token"' in response.text
    assert 'action="/auth/logout"' in response.text


async def test_change_password_success_rotates_csrf_and_revokes_sessions(
    db_factory,
):
    async with _client(db_factory) as client:
        await _register(client, password="старый123")
        old_csrf = client.cookies.get(CSRF_COOKIE)
        response = await client.post(
            "/api/profile/password",
            json={
                "current_password": "старый123",
                "new_password": "новый1234",
                "new_password_confirm": "новый1234",
            },
            headers={"X-CSRF-Token": old_csrf},
        )

        assert response.status_code == 200
        new_csrf = response.json()["csrf_token"]
        assert new_csrf != old_csrf
        assert client.cookies.get(CSRF_COOKIE) == new_csrf

        # Старый пароль больше не подходит.
        await client.post("/auth/logout", data={"csrf_token": new_csrf})
        await client.get("/auth")
        csrf = client.cookies.get(CSRF_COOKIE)
        failed = await client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "email": "student@urfu.ru",
                "password": "старый123",
            },
        )
        assert failed.status_code == 200
        assert "Неверный email или пароль" in failed.text

        success = await client.post(
            "/auth/login",
            data={
                "csrf_token": csrf,
                "email": "student@urfu.ru",
                "password": "новый1234",
            },
        )
        assert success.status_code == 303


async def test_change_password_wrong_current(db_factory):
    async with _client(db_factory) as client:
        await _register(client)
        csrf = client.cookies.get(CSRF_COOKIE)
        response = await client.post(
            "/api/profile/password",
            json={
                "current_password": "неверный",
                "new_password": "новый1234",
                "new_password_confirm": "новый1234",
            },
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "invalid_current_password"
    assert "current_password" in body["error"]["details"]["fields"]


async def test_change_password_validation_errors(db_factory):
    async with _client(db_factory) as client:
        await _register(client)
        csrf = client.cookies.get(CSRF_COOKIE)
        response = await client.post(
            "/api/profile/password",
            json={
                "current_password": "пароль123",
                "new_password": "пароль123",
                "new_password_confirm": "пароль123",
            },
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_change_password_requires_session_and_csrf(db_factory):
    async with _client(db_factory) as client:
        anonymous = await client.post(
            "/api/profile/password",
            json={
                "current_password": "a",
                "new_password": "b",
                "new_password_confirm": "b",
            },
        )
        assert anonymous.status_code == 401

        await _register(client)
        no_csrf = await client.post(
            "/api/profile/password",
            json={
                "current_password": "пароль123",
                "new_password": "новый1234",
                "new_password_confirm": "новый1234",
            },
        )
        assert no_csrf.status_code == 403
        assert no_csrf.json()["error"]["code"] == "csrf_invalid"


async def test_change_password_throttles_wrong_current_with_retry_after(db_factory):
    async with _client(db_factory) as client:
        await _register(client)
        csrf = client.cookies.get(CSRF_COOKIE)
        payload = {
            "current_password": "неверный",
            "new_password": "новый1234",
            "new_password_confirm": "новый1234",
        }
        for _ in range(5):
            failed = await client.post(
                "/api/profile/password",
                json=payload,
                headers={"X-CSRF-Token": csrf},
            )
            assert failed.status_code == 422

        blocked = await client.post(
            "/api/profile/password",
            json={
                "current_password": "пароль123",
                "new_password": "новый1234",
                "new_password_confirm": "новый1234",
            },
            headers={"X-CSRF-Token": csrf},
        )

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "too_many_attempts"
    assert int(blocked.headers["Retry-After"]) > 0
