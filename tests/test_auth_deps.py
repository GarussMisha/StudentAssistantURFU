"""Зависимости сессии: 401 для API, 303 на `/auth` для страниц, публичный health."""

from typing import Annotated

from app.api.deps import get_current_user, require_csrf
from app.main import create_app
from fastapi import Depends
from fastapi.testclient import TestClient


def _app_with_probe_routes():
    app = create_app()

    @app.get("/api/_test/me")
    async def api_me(
        user: Annotated[object, Depends(get_current_user)],
    ) -> dict[str, str]:
        return {"email": user.email}  # type: ignore[attr-defined]

    @app.get("/_test/page")
    async def page(
        user: Annotated[object, Depends(get_current_user)],
    ) -> dict[str, str]:
        return {"email": user.email}  # type: ignore[attr-defined]

    @app.post("/api/_test/action")
    async def api_action(
        _csrf: Annotated[None, Depends(require_csrf)],
    ) -> dict[str, bool]:
        return {"ok": True}

    @app.post("/auth/_test/form")
    async def auth_form(
        _csrf: Annotated[None, Depends(require_csrf)],
    ) -> dict[str, bool]:
        return {"ok": True}

    return app


def test_api_without_session_returns_401():
    client = TestClient(_app_with_probe_routes())

    response = client.get("/api/_test/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert "location" not in response.headers


def test_page_without_session_redirects_to_auth():
    client = TestClient(_app_with_probe_routes())

    response = client.get("/_test/page", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/auth?next=/_test/page"


def test_health_stays_public():
    client = TestClient(_app_with_probe_routes())

    response = client.get("/health/live")

    assert response.status_code == 200
    assert "location" not in response.headers


def test_api_without_session_reports_unauthorized_before_csrf():
    client = TestClient(_app_with_probe_routes())

    response = client.post("/api/_test/action")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_anonymous_auth_post_requires_double_submit():
    client = TestClient(_app_with_probe_routes())

    missing = client.post("/auth/_test/form")
    wrong = client.post(
        "/auth/_test/form",
        headers={"X-CSRF-Token": "wrong"},
        cookies={"csrf_token": "right"},
    )
    ok = client.post(
        "/auth/_test/form",
        headers={"X-CSRF-Token": "right"},
        cookies={"csrf_token": "right"},
    )

    assert missing.status_code == 403
    assert missing.json()["detail"]
    assert wrong.status_code == 403
    assert ok.status_code == 200
