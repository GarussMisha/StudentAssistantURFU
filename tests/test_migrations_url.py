"""URL миграций: %-кодировка пароля сохраняется без повторного экранирования.

Регрессия к п.27 плана: `migrations/env.py` больше не делает `.replace("%", "%%")`,
поэтому URL с %-кодированным паролем передаётся в движок как есть. Функция
`migration_database_url` — единственный источник URL для `env.py`, поэтому
тестируется именно она (сам `env.py` импортировать нельзя: Alembic исполняет
миграции при импорте модуля).
"""

from app.core.config import get_settings
from app.db.session import migration_database_url


def test_percent_encoded_password_survives(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:p%40ss@127.0.0.1:5432/db")
    get_settings.cache_clear()

    url = migration_database_url()

    assert url == "postgresql+asyncpg://user:p%40ss@127.0.0.1:5432/db"
    assert "%%" not in url
