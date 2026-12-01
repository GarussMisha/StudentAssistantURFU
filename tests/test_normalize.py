"""Нормализация Markdown и конвертация pipe-таблиц в HTML."""

import logging

from app.rag.normalize import markdown_tables_to_html, normalize_markdown


def test_line_endings_trailing_spaces_and_blank_lines():
    raw = "Первая строка   \r\n\r\n\r\n\r\nВторая строка\t\r\n"

    assert normalize_markdown(raw) == "Первая строка\n\n\nВторая строка\n"


def test_normalization_is_idempotent():
    raw = "# Заголовок\n\n\n\n\nТекст   \n\n```\ncode   \n\n\n\n```\n\n\n\nХвост"

    once = normalize_markdown(raw)
    twice = normalize_markdown(once)

    assert once == twice


def test_fenced_code_is_not_touched():
    raw = "Текст\n\n```python\ndef f():\n    return 1   \n\n\n\n```\n"

    result = normalize_markdown(raw)

    assert "    return 1   " in result
    assert result.count("\n\n\n\n") == 1  # пустые строки внутри блока сохранены


def test_existing_html_table_is_not_changed():
    table = '<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>'
    raw = f"До\n\n{table}\n\nПосле\n"

    result = normalize_markdown(raw)

    assert table in result
    assert markdown_tables_to_html(result).count("<table>") == 1


def test_pipe_table_is_converted_to_html():
    raw = "| Метрика | Значение |\n|---|---|\n| A & B | < 5 |\n| C | \"quote\" |\n"

    result = markdown_tables_to_html(raw)

    assert result.startswith("<table><thead><tr>")
    assert "<th>Метрика</th>" in result
    assert "<tbody>" in result
    assert "<td>A &amp; B</td>" in result
    assert "<td>&lt; 5</td>" in result
    assert "&quot;quote&quot;" in result
    assert "| Метрика" not in result


def test_broken_table_stays_markdown_and_warns(caplog):
    raw = "| A | B |\n|---|---|\n| только одна |\n"

    with caplog.at_level(logging.WARNING):
        result = markdown_tables_to_html(raw)

    assert "| A | B |" in result
    assert "<table>" not in result
    assert any("table_parse_failed" in record.getMessage() for record in caplog.records)


def test_table_inside_fence_is_not_converted():
    raw = "```\n| A | B |\n|---|---|\n| 1 | 2 |\n```\n"

    assert markdown_tables_to_html(raw) == raw


def test_escaped_pipe_inside_cell():
    raw = "| A | B |\n|---|---|\n| x \\| y | 2 |\n"

    result = markdown_tables_to_html(raw)

    assert "<td>x | y</td>" in result


def test_html_table_is_not_reparsed():
    html_table = "<table><thead><tr><th>A</th></tr></thead><tbody></tbody></table>"
    raw = f"{html_table}\n| B | C |\n|---|---|\n| 1 | 2 |\n"

    result = markdown_tables_to_html(raw)

    assert html_table in result
    assert result.count("<table>") == 2
