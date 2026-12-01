"""Конвертация исходников: диспетчер, fallback, порог текста и ошибки."""

from pathlib import Path

import pytest
from app.rag.convert import (
    EmptyContentError,
    SourceMissingError,
    UnsupportedFormatError,
    convert_document,
    prepare_markdown,
)


def test_markdown_is_normalized_without_converter(fixtures_dir: Path):
    import asyncio

    result = asyncio.run(convert_document(fixtures_dir / "sample.md"))

    assert result.markdown.startswith("# Синтетический документ\n")
    assert "<table>" in result.markdown
    assert result.content_sha256


@pytest.mark.parametrize(("name", "marker"), [("sample.docx", "DOCX"), ("sample.pdf", "PDF")])
def test_binary_formats_produce_markdown(fixtures_dir: Path, name: str, marker: str):
    import asyncio

    result = asyncio.run(convert_document(fixtures_dir / name))

    assert marker in result.markdown
    assert len(result.markdown.strip()) >= 200


def test_scan_without_text_fails(fixtures_dir: Path):
    import asyncio

    with pytest.raises(EmptyContentError, match="не извлечён текст"):
        asyncio.run(convert_document(fixtures_dir / "scan.pdf"))


def test_missing_source_fails(tmp_path: Path):
    import asyncio

    with pytest.raises(SourceMissingError, match="файл не найден"):
        asyncio.run(convert_document(tmp_path / "missing.md"))


def test_unsupported_extension_fails(tmp_path: Path):
    import asyncio

    source = tmp_path / "doc.txt"
    source.write_text("x" * 500, encoding="utf-8")

    with pytest.raises(UnsupportedFormatError, match="неподдерживаемое расширение"):
        asyncio.run(convert_document(source))


def test_short_document_fails_after_normalization(tmp_path: Path):
    import asyncio

    source = tmp_path / "short.md"
    source.write_text("\n\n   коротко   \n\n", encoding="utf-8")

    with pytest.raises(EmptyContentError):
        asyncio.run(convert_document(source))


def test_prepare_markdown_is_composable():
    raw = "# T\r\n\r\n| A | B |\r\n|---|---|\r\n| 1 | 2 |\r\n"

    prepared = prepare_markdown(raw)

    assert "\r" not in prepared
    assert "<table>" in prepared
