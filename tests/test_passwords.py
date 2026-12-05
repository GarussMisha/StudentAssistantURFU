"""Пароли: Argon2id-хеш, перехеширование, длина и фиктивная проверка."""

import time

from app.services.passwords import (
    check_needs_rehash,
    hash_password,
    is_password_length_valid,
    verify_dummy_password,
    verify_password,
)
from argon2 import PasswordHasher


def test_password_is_stored_as_hash_and_verified():
    password = "СекретныйПароль1"
    password_hash = hash_password(password)

    assert password not in password_hash
    assert password_hash.startswith("$argon2id$")
    assert verify_password(password_hash, password) is True
    assert verify_password(password_hash, "другой пароль") is False


def test_broken_hash_does_not_raise():
    assert verify_password("!disabled", "любой") is False
    assert verify_password("не-хеш", "любой") is False


def test_check_needs_rehash_detects_old_parameters():
    old_hash = PasswordHasher(time_cost=1, memory_cost=8192).hash("пароль123")

    assert check_needs_rehash(old_hash) is True
    assert check_needs_rehash(hash_password("пароль123")) is False


def test_dummy_check_takes_comparable_time():
    password_hash = hash_password("пароль123")

    started = time.perf_counter()
    verify_password(password_hash, "неверный")
    real = time.perf_counter() - started

    started = time.perf_counter()
    verify_dummy_password("неверный")
    dummy = time.perf_counter() - started

    assert real > 0 and dummy > 0
    assert 0.3 < dummy / real < 3.0


def test_password_length_bounds():
    assert is_password_length_valid("12345678") is True
    assert is_password_length_valid("1234567") is False
    assert is_password_length_valid("a" * 128) is True
    assert is_password_length_valid("a" * 129) is False
