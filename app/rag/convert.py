"""Конвертация исходников корпуса в канонический Markdown.

Диспетчер по расширению: `.md` — без конвертера, `.docx` — `markitdown`,
`.pdf` — `pymupdf4llm` с резервным `markitdown`. Порог «меньше 200 символов»
проверяется после нормализации (04 FR-4, FR-5, KB-08).
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from app.rag.ids import content_sha256
from app.rag.normalize import markdown_tables_to_html, normalize_markdown

SUPPORTED_EXTENSIONS = frozenset({".md", ".docx", ".pdf"})
MIN_TEXT_LENGTH = 200

_markitdown = None


class ConversionError(Exception):
    """Документ не удалось привести к каноническому Markdown."""


class SourceMissingError(ConversionError):
    """Исходник из манифеста отсутствует в `raw/`."""


class UnsupportedFormatError(ConversionError):
    """Расширение файла вне `.md`, `.docx`, `.pdf`."""


class EmptyContentError(ConversionError):
    """После конвертации и нормализации извлечено слишком мало текста."""


@dataclass(frozen=True)
class ConversionResult:
    """Канонический Markdown и его хеш."""

    markdown: str
    content_sha256: str


def _get_markitdown():
    global _markitdown
    if _markitdown is None:
        from markitdown import MarkItDown

        _markitdown = MarkItDown()
    return _markitdown


def _convert_markdown(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig")


def _convert_docx(path: Path) -> str:
    return _get_markitdown().convert(str(path)).text_content


def _convert_pdf(path: Path) -> str:
    import pymupdf4llm

    try:
        return pymupdf4llm.to_markdown(str(path))
    except Exception:  # noqa: BLE001 — резервный конвертер по FR-4
        return _get_markitdown().convert(str(path)).text_content


_CONVERTERS = {
    ".md": _convert_markdown,
    ".docx": _convert_docx,
    ".pdf": _convert_pdf,
}


def prepare_markdown(raw_markdown: str) -> str:
    """Нормализовать текст и заменить pipe-таблицы на HTML."""
    return markdown_tables_to_html(normalize_markdown(raw_markdown))


async def convert_document(
    source_path: Path, *, min_chars: int = MIN_TEXT_LENGTH
) -> ConversionResult:
    """Сконвертировать один документ; ошибки — подклассы `ConversionError`."""
    if not await asyncio.to_thread(source_path.is_file):
        raise SourceMissingError("файл не найден")

    extension = source_path.suffix.lower()
    converter = _CONVERTERS.get(extension)
    if converter is None:
        raise UnsupportedFormatError(
            f"неподдерживаемое расширение {extension or '(без расширения)'}"
        )

    raw_markdown = await asyncio.to_thread(converter, source_path)
    markdown = prepare_markdown(raw_markdown or "")

    if len(markdown.strip()) < min_chars:
        raise EmptyContentError("не извлечён текст (возможно, скан)")

    return ConversionResult(markdown=markdown, content_sha256=content_sha256(markdown))
