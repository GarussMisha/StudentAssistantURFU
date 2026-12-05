"""Пароли: Argon2id, перехеширование и фиктивная проверка для неизвестного email.

Контракт — docs/research/07 FR-2/FR-7 (SEC-04, SEC-05): пароли хранятся только
хешем, не обрезаются и не нормализуются, длина 8…128 символов.
"""

import secrets

from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Дефолты argon2-cffi: time_cost=3, memory_cost=65536 (64 MiB), parallelism=4.
_hasher = PasswordHasher()

# Хеш, который проверяется для несуществующего email: время ответа не должно
# выдавать наличие учётной записи.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    """Argon2id-хеш пароля для хранения в `users.password_hash`."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Проверить пароль; битый или чужой хеш — `False`, не исключение."""
    try:
        return _hasher.verify(password_hash, password)
    except (
        VerifyMismatchError,
        VerificationError,
        InvalidHashError,
        UnicodeEncodeError,
    ):
        return False


def verify_dummy_password(password: str) -> None:
    """Фиктивная проверка для отсутствующего пользователя (постоянное время)."""
    verify_password(_DUMMY_HASH, password)


def check_needs_rehash(password_hash: str) -> bool:
    """Нужно ли перехешировать пароль при успешном входе."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except (InvalidHashError, UnicodeEncodeError):
        return True


def is_password_length_valid(password: str) -> bool:
    """Допустимая длина пароля: 8…128 символов без требований к составу."""
    return MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH
