"""Детерминированная сборка бинарных фикстур (DOCX/PDF).

Запуск: `uv run python tests/fixtures/build_fixtures.py`.
Готовые файлы кладутся в git, чтобы тесты не зависели от порядка генерации.
"""

import zipfile
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent

SAMPLE_MARKDOWN = """# Синтетический документ

Вводный абзац для проверки конвертации и чанкинга. Он достаточно длинный, чтобы
после нормализации документ содержал больше двухсот символов текста и не считался
сканом без текстового слоя.

## 1. Раздел с таблицей

| Метрика | Значение |
|---|---|
| Спринт | 2 недели |
| Команда | 5 человек |

## 2. Раздел с кодом

```python
def hello(name: str) -> str:
    return f"Привет, {name}!"
```

### 2.1. Подраздел

Завершающий абзац фикстуры. Он проверяет разбор заголовков третьего уровня,
построение `heading_path` и упаковку коротких абзацев в чанки.
"""

DOCX_DOCUMENT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Синтетический DOCX</w:t></w:r></w:p>
    <w:p><w:r><w:t>Первый абзац учебного документа. Он содержит достаточно текста,
чтобы после конвертации и нормализации извлекалось больше двухсот символов
и документ не считался сканом без текстового слоя.</w:t></w:r></w:p>
    <w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Раздел</w:t></w:r></w:p>
    <w:p><w:r><w:t>Второй абзац описывает содержание раздела и проверяет
сохранение заголовков DOCX при конвертации в Markdown.</w:t></w:r></w:p>
  </w:body>
</w:document>
"""

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml"
            ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>
"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
                Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
                Target="word/document.xml"/>
</Relationships>
"""

PDF_TEXT = (
    "Synthetic PDF fixture for knowledge base ingestion. "
    "This page contains a text layer so the converter returns readable "
    "Markdown with more than two hundred characters in total. "
    "It is used only by automated tests and does not contain real sources."
)


def build_docx(path: Path) -> None:
    """Минимальный OOXML-документ без зависимости `python-docx`."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("_rels/.rels", ROOT_RELS)
        archive.writestr("word/document.xml", DOCX_DOCUMENT)


def build_pdf(path: Path, *, text: str | None = PDF_TEXT) -> None:
    """PDF через pymupdf: `text=None` — страница без текстового слоя."""
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    if text:
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 750), text, fontsize=11)
    document.save(str(path), deflate=True)
    document.close()


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "sample.md").write_text(SAMPLE_MARKDOWN, encoding="utf-8", newline="\n")
    build_docx(FIXTURES / "sample.docx")
    build_pdf(FIXTURES / "sample.pdf")
    build_pdf(FIXTURES / "scan.pdf", text=None)


if __name__ == "__main__":
    main()
