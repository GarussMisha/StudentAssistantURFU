"""Общая настройка тестов: тестовые переменные окружения и пути.

Переменные задаются до импорта приложения, чтобы `Settings` не требовал
реальный `.env` и не ходил в настоящие сервисы.
"""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.support import REQUIREMENTS, apply_marker, require_services  # noqa: E402

os.environ.update(
    {
        "DATABASE_URL": "postgresql+asyncpg://test:test@127.0.0.1:5432/test",
        "QDRANT_URL": "http://127.0.0.1:6333",
        "LLM_PROVIDER": "local",
        "LLM_BASE_URL": "http://127.0.0.1:1234/v1",
        "LLM_API_KEY": "test-key",
        "LLM_MODEL": "test-llm",
        "LLM_TEMPERATURE": "0.2",
        "LLM_TOP_P": "0.9",
        "LLM_MAX_TOKENS": "1200",
        "LLM_REQUEST_TIMEOUT_SECONDS": "90",
        "EMBEDDING_PROVIDER": "local",
        "EMBEDDING_BASE_URL": "http://127.0.0.1:1234/v1",
        "EMBEDDING_API_KEY": "test-key",
        "EMBEDDING_MODEL": "test-embedding",
        "KB_DATA_DIR": str(ROOT / "data" / "kb"),
        "DEBUG": "false",
        "APP_VERSION": "0.1.0",
    }
)

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402

configure_logging()


def pytest_configure(config: pytest.Config) -> None:
    """Объявить маркеры интеграционных тестов."""
    for marker in REQUIREMENTS:
        config.addinivalue_line(
            "markers",
            f"{marker}: интеграционный тест, нужны сервисы из окружения",
        )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Пропускать интеграционные тесты на сборе, если сервисы не заданы.

    Один механизм для всех файлов: сами тесты помечаются маркером, а решение
    «запускать или скипнуть» принимается здесь по текущему окружению.
    """
    for item in items:
        for marker in item.iter_markers():
            if marker.name in REQUIREMENTS:
                apply_marker(item, marker.name)


@pytest.fixture(autouse=True)
def clear_settings_cache():
    """Сбросить кэш настроек, чтобы monkeypatch окружения работал."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def fixtures_dir() -> Path:
    return ROOT / "tests" / "fixtures"


@pytest.fixture
async def db_factory():
    """Чистая тестовая БД и фабрика сессий (нужен TEST_DATABASE_URL)."""
    require_services("requires_db")
    url = os.environ["TEST_DATABASE_URL"]
    from app.db.base import Base
    from app.db.session import normalize_database_url
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(normalize_database_url(url))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()
