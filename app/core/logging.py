"""Структурированное логирование: JSON в stdout через stdlib logging.

Контракт: docs/research/03-cross-cutting-contracts.md §FR-10 / CC-20.
Логи пишутся через стандартный `logging`, поэтому их можно перехватывать
(`caplog`) и направлять в любой обработчик; формат — одна JSON-строка на запись.
"""

import logging
import sys

import structlog

_configured = False


def _shared_processors() -> list:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]


def configure_logging(level: int = logging.INFO) -> None:
    """Настроить structlog + stdlib logging (повторный вызов безопасен).

    Обработчик добавляется один раз и не удаляет чужие обработчики
    (например, перехватчик `caplog` в тестах).
    """
    global _configured
    if not _configured:
        root = logging.getLogger()
        if not any(getattr(h, "_sa_json_handler", False) for h in root.handlers):
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(
                structlog.stdlib.ProcessorFormatter(
                    processor=structlog.processors.JSONRenderer(ensure_ascii=False),
                    foreign_pre_chain=_shared_processors(),
                )
            )
            handler._sa_json_handler = True  # type: ignore[attr-defined]
            root.addHandler(handler)
        root.setLevel(level)

        structlog.configure(
            processors=[
                *_shared_processors(),
                structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
            ],
            logger_factory=structlog.stdlib.LoggerFactory(),
            wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=True,
        )
        _configured = True


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Вернуть structlog-логгер (при необходимости настраивает логирование)."""
    configure_logging()
    return structlog.get_logger(name) if name else structlog.get_logger()
