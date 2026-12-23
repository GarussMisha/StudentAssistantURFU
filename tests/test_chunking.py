"""Чанкер: заголовки, размеры, перекрытие, атомарные блоки, дедупликация."""

import re

from app.rag.chunking import (
    Block,
    ChunkParams,
    Section,
    _chunks_for_section,
    _split_text,
    chunk_document,
    extract_first_h1,
    heading_path_for,
    overlap_tail,
)

PARAMS = ChunkParams(target=600, maximum=900, minimum=150, overlap=150, absolute_max=3000)

WORDS = " ".join(f"w{index:04d}" for index in range(500))
WORD_RE = re.compile(r"w\d{4}")


def test_heading_path_has_title_root_and_subheadings():
    markdown = (
        "# Корневой документ\n\n"
        "Вводный текст секции, который попадает в чанк.\n\n"
        "## 2. Роли\n\n"
        "### 2.1 Product Owner\n\n"
        "Текст про владельца продукта.\n"
    )

    chunks = chunk_document(markdown, doc_key="doc")

    assert chunks[-1].heading_path == "Корневой документ > 2. Роли > 2.1 Product Owner"
    assert chunks[-1].heading_path.count("Корневой документ") == 1
    assert "2.1 Product Owner" not in chunks[-1].text
    assert "##" not in chunks[-1].text


def test_repeated_h1_adds_segment_without_duplicating_root():
    markdown = "# Корень\n\nПервый текст.\n\n# Другой раздел\n\nВторой текст.\n"

    chunks = chunk_document(markdown, doc_key="doc")

    paths = [chunk.heading_path for chunk in chunks]
    assert paths[0] == "Корень"
    assert paths[1] == "Корень > Другой раздел"
    assert all(path.count("Корень") == 1 for path in paths)


def test_table_is_not_mixed_with_paragraphs():
    markdown = (
        "# Документ\n\n"
        "Абзац до таблицы с достаточным количеством текста.\n\n"
        "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>\n\n"
        "Абзац после таблицы с достаточным количеством текста.\n"
    )

    chunks = chunk_document(markdown, doc_key="doc")
    table_chunks = [chunk for chunk in chunks if "<table>" in chunk.text]

    assert len(table_chunks) == 1
    assert table_chunks[0].text.startswith("<table>")
    assert "Абзац" not in table_chunks[0].text
    assert all(not ("<table>" in chunk.text and "Абзац" in chunk.text) for chunk in chunks)


def test_extract_first_h1_ignores_fenced_code():
    markdown = "```\n# Не заголовок\n```\n\n# Настоящий заголовок\n"

    assert extract_first_h1(markdown) == "Настоящий заголовок"


def test_heading_path_root_is_not_duplicated():
    assert heading_path_for([(1, "Title"), (2, "H2")], "Title") == "Title > H2"
    assert heading_path_for([], "Title") == "Title"


def test_long_text_respects_900_limit_and_overlap():
    chunks = _split_text(WORDS, PARAMS)

    assert len(chunks) >= 2
    assert all(len(chunk) <= 900 for chunk in chunks)
    assert len(chunks[0]) >= 600

    second = chunks[1]
    overlap = overlap_tail(chunks[0], PARAMS.overlap)
    assert second.startswith(overlap)
    assert 130 <= len(overlap) <= 150
    assert not overlap.startswith(" ")


def test_split_does_not_break_words():
    chunks = _split_text(WORDS, PARAMS)

    for chunk in chunks:
        assert WORD_RE.fullmatch(chunk.split()[0])
        assert WORD_RE.fullmatch(chunk.split()[-1])


def test_overlap_is_aligned_to_word_boundary():
    text = f"{WORDS}"

    tail = overlap_tail(text, overlap=150, max_adjust=20)

    assert text.endswith(tail)
    assert 130 <= len(tail) <= 150
    assert not tail.startswith(" ")


def test_pathologically_long_word_is_cut_with_warning(caplog):
    text = "a" * 1200 + " tail"

    chunks = _split_text(text, PARAMS)

    assert all(len(chunk) <= 900 for chunk in chunks)
    assert any("word_too_long" in record.getMessage() for record in caplog.records)


def test_word_after_short_prefix_does_not_loop(caplog):
    text = "см. " + "x" * 1000

    chunks = _split_text(text, PARAMS)

    assert chunks
    assert all(len(chunk) <= 900 for chunk in chunks)
    assert any("word_too_long" in record.getMessage() for record in caplog.records)


def test_short_section_without_previous_chunk_is_kept():
    markdown = "# Короткий\n\nСовсем немного текста.\n"

    chunks = chunk_document(markdown, doc_key="doc")

    assert len(chunks) == 1
    assert len(chunks[0].text) < PARAMS.minimum


def test_short_trailing_chunk_does_not_exceed_maximum():
    # Разрез почти у верхней границы: остаток с перекрытием короче минимума,
    # но склейка превысила бы максимальный размер чанка.
    text = "a" * 769 + " " + "b" * 129 + " " + "cc"
    section = Section(stack=[(1, "Заголовок")], blocks=[Block("text", text)])

    chunks = _chunks_for_section(section, "Заголовок", PARAMS)

    assert len(chunks) == 2
    assert chunks[-1].text.endswith("cc")
    assert all(len(chunk.text) <= PARAMS.maximum for chunk in chunks)


def test_large_table_is_split_with_repeated_thead():
    rows = "".join(f"<tr><td>row-{index:03d}-" + "x" * 120 + "</td></tr>" for index in range(30))
    table = f"<table><thead><tr><th>Колонка</th></tr></thead><tbody>{rows}</tbody></table>"

    chunks = chunk_document(f"# Документ\n\n{table}\n", doc_key="doc")

    assert len(chunks) > 1
    assert all(len(chunk.text) <= 3000 for chunk in chunks)
    assert all("<thead>" in chunk.text for chunk in chunks)
    assert all(chunk.text.count("<tr><td>") == chunk.text.count("</td></tr>") for chunk in chunks)


def test_large_code_block_is_split_by_lines():
    lines = "\n".join(f"line {index} " + "y" * 40 for index in range(80))
    markdown = f"# Документ\n\n```\n{lines}\n```\n"

    chunks = chunk_document(markdown, doc_key="doc")

    assert len(chunks) > 1
    assert all(len(chunk.text) <= 3000 for chunk in chunks)
    for chunk in chunks:
        for line in chunk.text.split("\n")[1:-1]:
            assert line.startswith("line ")


def test_duplicate_chunks_are_dropped_and_indices_are_continuous():
    markdown = "# Документ\n\nПовторяющийся текст.\n\n```\ncode\n```\n\nПовторяющийся текст.\n"

    chunks = chunk_document(markdown, doc_key="doc")

    texts = [chunk.text for chunk in chunks]
    assert texts.count("Повторяющийся текст.") == 1
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert len({str(chunk.chunk_id) for chunk in chunks}) == len(chunks)


def test_whitespace_only_document_produces_no_chunks():
    assert chunk_document("\n\n   \n\n", doc_key="doc") == []


def test_chunk_ids_are_stable_between_runs():
    markdown = "# Документ\n\nТекст для проверки стабильности идентификаторов.\n"

    first = chunk_document(markdown, doc_key="doc")
    second = chunk_document(markdown, doc_key="doc")

    assert [str(chunk.chunk_id) for chunk in first] == [str(chunk.chunk_id) for chunk in second]
