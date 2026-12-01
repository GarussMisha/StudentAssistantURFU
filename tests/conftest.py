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


@pytest.fixture(autouse=True)
def clear_settings_cache():
    """Сбросить кэш настроек, чтобы monkeypatch окружения работал."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def fixtures_dir() -> Path:
    return ROOT / "tests" / "fixtures"
