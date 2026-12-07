"""Веб-вход и регистрация: `GET /auth`, `POST /auth/register|login|logout`.

Контракт — docs/research/01 FR-1 и docs/research/07 FR-1…FR-5: гость видит две
вкладки, ошибки полей приходят в тот же HTML, вход создаёт новую сессию и cookie,
`next` допускает только локальные пути.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_auth, get_optional_user, require_csrf
from app.core.config import get_settings
from app.db.models import User
from app.db.session import get_session
from app.services.auth import (
    AuthService,
    InvalidCredentials,
    RegistrationError,
    TooManyAttempts,
    safe_next_path,
)
from app.services.sessions import (
    CSRF_COOKIE,
    clear_session_cookie,
    generate_csrf_token,
    set_csrf_cookie,
    set_session_cookie,
)
from app.services.throttle import (
    LoginThrottle,
    RegistrationThrottle,
    get_login_throttle,
    get_registration_throttle,
)
from app.web.templating import templates

router = APIRouter(tags=["auth"])

_REGISTRATION_TOO_MANY = "Слишком много попыток регистрации, попробуйте позже"


def _auth_context(request: Request, *, active_tab: str, **extra: object) -> dict:
    settings = get_settings()
    context: dict = {
        "request": request,
        "active_tab": active_tab,
        "support_email": settings.SUPPORT_EMAIL,
        "consent_version": settings.CONSENT_VERSION,
        "app_version": settings.APP_VERSION,
        "next_path": request.query_params.get("next", "/"),
    }
    context.update(extra)
    return context


def _render_auth(
    request: Request,
    *,
    active_tab: str,
    status_code: int = 200,
    errors: dict[str, str] | None = None,
    form_error: str | None = None,
    values: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> HTMLResponse:
    settings = get_settings()
    csrf_token = request.cookies.get(CSRF_COOKIE) or generate_csrf_token()
    response = templates.TemplateResponse(
        request=request,
        name="auth.html",
        status_code=status_code,
        context=_auth_context(
            request,
            active_tab=active_tab,
            csrf_token=csrf_token,
            errors=errors or {},
            form_error=form_error,
            values=values or {},
        ),
        headers=headers,
    )
    set_csrf_cookie(response, csrf_token, settings)
    return response


@router.get("/auth", response_class=HTMLResponse)
async def auth_page(
    request: Request,
    user: Annotated[User | None, Depends(get_optional_user)],
) -> Response:
    """Формы входа и регистрации; авторизованного отправляем на `/`."""
    if user is not None:
        return RedirectResponse(url="/", status_code=303)
    tab = request.query_params.get("tab", "login")
    return _render_auth(request, active_tab="register" if tab == "register" else "login")


@router.post("/auth/register")
async def register(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _csrf: Annotated[None, Depends(require_csrf)],
    throttle: Annotated[RegistrationThrottle, Depends(get_registration_throttle)],
    email: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password_confirm: Annotated[str, Form()] = "",
    consent: Annotated[str | None, Form()] = None,
) -> Response:
    """Создать аккаунт; при ошибке вернуть ту же форму с сообщениями."""
    settings = get_settings()
    ip = request.client.host if request.client else "unknown"
    retry_after = throttle.retry_after(ip)
    if retry_after is not None:
        return _render_auth(
            request,
            active_tab="register",
            form_error=_REGISTRATION_TOO_MANY,
            values={"email": email},
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )
    throttle.register_attempt(ip)
    service = AuthService(session, settings)
    try:
        _user, raw_token, row = await service.register(
            email=email,
            password=password,
            password_confirm=password_confirm,
            consent=consent == "on",
        )
    except RegistrationError as exc:
        return _render_auth(
            request,
            active_tab="register",
            errors=exc.fields,
            values={"email": email},
            status_code=200,
        )

    response = RedirectResponse(url="/", status_code=303)
    set_session_cookie(response, raw_token, settings)
    set_csrf_cookie(response, row.csrf_token, settings)
    return response


@router.post("/auth/login")
async def login(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _csrf: Annotated[None, Depends(require_csrf)],
    throttle: Annotated[LoginThrottle, Depends(get_login_throttle)],
    email: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    next_path: Annotated[str | None, Form(alias="next")] = None,
) -> Response:
    """Проверить вход и открыть новую сессию."""
    settings = get_settings()
    service = AuthService(session, settings, throttle)
    ip = request.client.host if request.client else "unknown"
    try:
        _user, raw_token, row = await service.login(email=email, password=password, ip=ip)
    except TooManyAttempts as exc:
        return _render_auth(
            request,
            active_tab="login",
            form_error=exc.message,
            values={"email": email},
            status_code=429,
            headers={"Retry-After": str(exc.retry_after)},
        )
    except InvalidCredentials as exc:
        return _render_auth(
            request,
            active_tab="login",
            form_error=exc.message,
            values={"email": email},
            status_code=200,
        )

    target = safe_next_path(next_path or request.query_params.get("next"))
    response = RedirectResponse(url=target, status_code=303)
    set_session_cookie(response, raw_token, settings)
    set_csrf_cookie(response, row.csrf_token, settings)
    return response


@router.post("/auth/logout")
async def logout(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, Depends(get_auth)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> Response:
    """Выйти из аккаунта: удалить сессию и cookie; доступно только из профиля."""
    settings = get_settings()
    await AuthService(session, settings).logout(context)
    response = RedirectResponse(url="/auth", status_code=303)
    clear_session_cookie(response, settings)
    response.delete_cookie(CSRF_COOKIE, path="/", samesite="lax")
    return response
