"""Единый механизм включения интеграционных тестов.

Маркеры `requires_db`, `requires_qdrant` и `requires_services` объявлены один
раз: `conftest.py` пропускает помеченные тесты на этапе сбора, если нужные
переменные окружения не заданы. Проверка читает окружение в момент сбора, а не
при импорте модуля, поэтому `monkeypatch` и разные окружения не «замораживают»
решение.

Если интеграционные тесты обязательны (CI), задайте `TEST_REQUIRE_SERVICES=1`:
тогда отсутствие `TEST_*` роняет прогон, а не маскируется молчаливыми скипами.
"""

import os

import pytest

REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "requires_db": ("TEST_DATABASE_URL",),
    "requires_qdrant": ("TEST_QDRANT_URL",),
    "requires_services": ("TEST_DATABASE_URL", "TEST_QDRANT_URL"),
}

STRICT_ENV = "TEST_REQUIRE_SERVICES"
TRUTHY = frozenset({"1", "true", "yes", "on"})


def missing_services(marker: str) -> list[str]:
    """Незаданные переменные окружения для маркера (пусто — всё на месте)."""
    return [name for name in REQUIREMENTS[marker] if not os.environ.get(name)]


def strict_mode() -> bool:
    """CI-режим: интеграционные тесты обязательны."""
    return os.environ.get(STRICT_ENV, "").strip().lower() in TRUTHY


def skip_reason(missing: list[str]) -> str:
    """Причина скипа: перечисление незаданных переменных."""
    return f"{', '.join(missing)} не задан(ы)"


def apply_marker(item: pytest.Item, marker: str) -> None:
    """Пропустить тест на сборе или упасть в strict-режиме."""
    missing = missing_services(marker)
    if not missing:
        return
    reason = skip_reason(missing)
    if strict_mode():
        raise pytest.UsageError(
            f"{STRICT_ENV}=1, но {reason}; интеграционные тесты обязательны"
        )
    item.add_marker(pytest.mark.skip(reason=reason))


def require_services(marker: str) -> None:
    """Проверка для фикстур: тот же механизм, что и у маркеров."""
    missing = missing_services(marker)
    if not missing:
        return
    reason = skip_reason(missing)
    if strict_mode():
        pytest.fail(reason, pytrace=False)
    pytest.skip(reason)
