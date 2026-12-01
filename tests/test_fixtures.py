"""Синтетические фикстуры: размеры и открытие конвертерами."""

import asyncio
from pathlib import Path

import pytest
from app.rag.convert import EmptyContentError, convert_document

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NAMES = ("sample.md", "sample.docx", "sample.pdf", "scan.pdf")


@pytest.mark.parametrize("name", NAMES)
def test_fixture_size_is_bounded(name: str):
    assert (FIXTURES / name).stat().st_size <= 20 * 1024


@pytest.mark.parametrize("name", ("sample.md", "sample.docx", "sample.pdf"))
def test_converter_opens_fixture(name: str):
    result = asyncio.run(convert_document(FIXTURES / name))

    assert len(result.markdown.strip()) >= 200


def test_scan_fixture_has_no_text_layer():
    with pytest.raises(EmptyContentError):
        asyncio.run(convert_document(FIXTURES / "scan.pdf"))
