"""Домен аккаунтов: регистрация, вход, выход и смена пароля.

Контракт — docs/research/07 FR-1…FR-5 и дельта `user-accounts`: email
нормализуется, пароль хранится Argon2id-хешем, вход не раскрывает существование
пользователя, а `next` допускает только локальные пути.
"""

import asyncio
import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models import User, UserSession
from app.services.passwords import (
    check_needs_rehash,
    hash_password,
    is_password_length_valid,
    verify_dummy_password,
    verify_password,
)
from app.services.sessions import SessionService
from app.services.throttle import (
    LoginThrottle,
    PasswordChangeThrottle,
    get_login_throttle,
    get_password_change_throttle,
)

EMAIL_MAX_LENGTH = 254
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_MESSAGES = {
    "email": "Введите корректный email",
    "email_taken": "Этот email уже зарегистрирован",
    "email_length": "Email длиннее 254 символов",
    "password": "Пароль должен быть от 8 до 128 символов",
    "password_confirm": "Пароли не совпадают",
    "consent": "Отметьте согласие с условиями использования и обработкой персональных данных",
    "current_password": "Неверный текущий пароль",
    "same_password": "Новый пароль совпадает с текущим",
}


class AuthError(Exception):
    """Ошибка формы: сообщения по полям или общий код."""


class RegistrationError(AuthError):
    """Ошибки регистрации под конкретными полями."""

    def __init__(self, fields: dict[str, str]) -> None:
        super().__init__("; ".join(fields.values()))
        self.fields = fields


class InvalidCredentials(AuthError):
    """Общая ошибка входа без подсказок о существовании аккаунта."""

    message = "Неверный email или пароль"


class TooManyAttempts(AuthError):
    """Превышен порог неудачных попыток входа."""

    message = "Слишком много попыток входа, попробуйте позже"

    def __init__(self, retry_after: int) -> None:
        super().__init__(self.message)
        self.retry_after = retry_after


class PasswordChangeError(AuthError):
    """Ошибка смены пароля с машинным кодом."""

    def __init__(self, *, code: str, field: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.field = field
        self.message = message


class PasswordChangeTooManyAttempts(AuthError):
    """Превышен порог неверных текущих паролей."""

    message = "Слишком много попыток смены пароля, попробуйте позже"

    def __init__(self, retry_after: int) -> None:
        super().__init__(self.message)
        self.retry_after = retry_after


def normalize_email(email: str) -> str:
    """`strip()` + `lower()`; `+tags` сохраняются."""
    return email.strip().lower()


def is_valid_email(email: str) -> bool:
    """Достаточная проверка адреса без внешних зависимостей."""
    return len(email) <= EMAIL_MAX_LENGTH and bool(_EMAIL_RE.match(email))


def safe_next_path(value: str | None) -> str:
    """Только локальный путь, начинающийся с одного `/`; иначе `/`."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return "/"
    if value.startswith("/\\"):
        return "/"
    return value


def _is_email_conflict(exc: IntegrityError) -> bool:
    """Похоже ли нарушение целостности на конфликт `UNIQUE(email)`."""
    orig = exc.orig
    if getattr(orig, "sqlstate", None) == "23505":
        return True
    text = str(orig).lower()
    return "unique" in text and "email" in text


class AuthService:
    """Операции аккаунта в рамках одной async-сессии."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
        throttle: LoginThrottle | None = None,
        password_throttle: PasswordChangeThrottle | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.throttle = throttle or get_login_throttle()
        self.password_throttle = password_throttle or get_password_change_throttle()
        self.sessions = SessionService(session, self.settings)

    async def _find_user(self, email: str) -> User | None:
        return await self.session.scalar(select(User).where(User.email == email))

    async def register(
        self,
        *,
        email: str,
        password: str,
        password_confirm: str,
        consent: bool,
    ) -> tuple[User, str, UserSession]:
        """Создать аккаунт и сразу открыть сессию."""
        normalized = normalize_email(email)
        fields: dict[str, str] = {}
        if not is_valid_email(normalized):
            fields["email"] = _MESSAGES["email"]
        if not is_password_length_valid(password):
            fields["password"] = _MESSAGES["password"]
        if password != password_confirm:
            fields["password_confirm"] = _MESSAGES["password_confirm"]
        if not consent:
            fields["consent"] = _MESSAGES["consent"]
        if fields:
            raise RegistrationError(fields)

        if await self._find_user(normalized) is not None:
            await asyncio.to_thread(verify_dummy_password, password)
            raise RegistrationError({"email": _MESSAGES["email_taken"]})

        password_hash = await asyncio.to_thread(hash_password, password)
        user = User(
            email=normalized,
            password_hash=password_hash,
            consent_at=datetime.now(UTC),
            consent_version=self.settings.CONSENT_VERSION,
        )
        self.session.add(user)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            if not _is_email_conflict(exc):
                raise
            raise RegistrationError({"email": _MESSAGES["email_taken"]}) from None
        raw_token, row = await self.sessions.create(user)
        await self.session.commit()
        return user, raw_token, row

    async def login(self, *, email: str, password: str, ip: str) -> tuple[User, str, UserSession]:
        """Проверить вход, создать новую сессию и учесть троттлинг."""
        normalized = normalize_email(email)
        retry_after = self.throttle.retry_after(normalized, ip)
        if retry_after is not None:
            raise TooManyAttempts(retry_after=retry_after)
        if not is_password_length_valid(password):
            self.throttle.register_failure(normalized, ip)
            raise InvalidCredentials
        user = await self._find_user(normalized)

        if user is None:
            await asyncio.to_thread(verify_dummy_password, password)
            self.throttle.register_failure(normalized, ip)
            raise InvalidCredentials
        valid = await asyncio.to_thread(verify_password, user.password_hash, password)
        if not valid:
            self.throttle.register_failure(normalized, ip)
            raise InvalidCredentials

        self.throttle.reset(normalized, ip)
        if check_needs_rehash(user.password_hash):
            user.password_hash = await asyncio.to_thread(hash_password, password)

        await self.sessions.cleanup_expired()
        raw_token, row = await self.sessions.create(user)
        await self.session.commit()
        return user, raw_token, row

    async def logout(self, context) -> None:
        """Удалить текущую сессию."""
        await self.sessions.delete(context.session)
        await self.session.commit()

    async def change_password(
        self,
        context,
        *,
        current_password: str,
        new_password: str,
        new_password_confirm: str,
    ) -> str:
        """Сменить пароль, отозвать прочие сессии и ротировать CSRF."""
        user: User = context.user
        throttle_key = str(user.id)
        retry_after = self.password_throttle.retry_after(throttle_key)
        if retry_after is not None:
            raise PasswordChangeTooManyAttempts(retry_after=retry_after)
        valid_current = await asyncio.to_thread(
            verify_password,
            user.password_hash,
            current_password,
        )
        if not valid_current:
            self.password_throttle.register_failure(throttle_key)
            raise PasswordChangeError(
                code="invalid_current_password",
                field="current_password",
                message=_MESSAGES["current_password"],
            )
        self.password_throttle.reset(throttle_key)
        if not is_password_length_valid(new_password):
            raise PasswordChangeError(
                code="validation_error",
                field="new_password",
                message=_MESSAGES["password"],
            )
        if new_password == current_password:
            raise PasswordChangeError(
                code="validation_error",
                field="new_password",
                message=_MESSAGES["same_password"],
            )
        if new_password != new_password_confirm:
            raise PasswordChangeError(
                code="validation_error",
                field="new_password_confirm",
                message=_MESSAGES["password_confirm"],
            )

        user.password_hash = await asyncio.to_thread(hash_password, new_password)
        await self.sessions.revoke_all(user.id, except_session_id=context.session.id)
        csrf_token = await self.sessions.rotate_csrf(context.session)
        await self.session.commit()
        return csrf_token
