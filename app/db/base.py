"""Базовый класс моделей SQLAlchemy."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Общий declarative base для всех моделей приложения."""
