"""Единый механизм пропуска интеграционных тестов."""

import pytest
from tests.support import REQUIREMENTS, apply_marker, missing_services, skip_reason, strict_mode


class _FakeItem:
    """Минимальный `pytest.Item`: собирает добавленные маркеры."""

    def __init__(self) -> None:
        self.markers: list[pytest.MarkDecorator] = []

    def add_marker(self, marker: pytest.MarkDecorator) -> None:
        self.markers.append(marker)


def test_requirements_cover_all_markers():
    assert set(REQUIREMENTS) == {"requires_db", "requires_qdrant", "requires_services"}


def test_apply_marker_skips_when_env_missing(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    item = _FakeItem()

    apply_marker(item, "requires_db")

    assert [marker.name for marker in item.markers] == ["skip"]


def test_apply_marker_does_nothing_when_env_set(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1/test")
    item = _FakeItem()

    apply_marker(item, "requires_db")

    assert item.markers == []


def test_apply_marker_fails_in_strict_mode(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("TEST_REQUIRE_SERVICES", "1")

    with pytest.raises(pytest.UsageError):
        apply_marker(_FakeItem(), "requires_db")


def test_missing_services_lists_only_absent(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1/test")
    monkeypatch.delenv("TEST_QDRANT_URL", raising=False)

    assert missing_services("requires_db") == []
    assert missing_services("requires_qdrant") == ["TEST_QDRANT_URL"]
    assert missing_services("requires_services") == ["TEST_QDRANT_URL"]


def test_missing_services_is_empty_when_all_set(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1/test")
    monkeypatch.setenv("TEST_QDRANT_URL", "http://127.0.0.1:6333")

    assert missing_services("requires_services") == []


def test_strict_mode_recognizes_truthy_values(monkeypatch):
    monkeypatch.delenv("TEST_REQUIRE_SERVICES", raising=False)
    assert not strict_mode()

    for value in ("1", "true", "YES", "on"):
        monkeypatch.setenv("TEST_REQUIRE_SERVICES", value)
        assert strict_mode()

    monkeypatch.setenv("TEST_REQUIRE_SERVICES", "0")
    assert not strict_mode()


def test_skip_reason_lists_variables():
    assert skip_reason(["TEST_DATABASE_URL", "TEST_QDRANT_URL"]) == (
        "TEST_DATABASE_URL, TEST_QDRANT_URL не задан(ы)"
    )
