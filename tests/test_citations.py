"""Источники: строка `ИСТОЧНИКИ:`, маркеры, лимит и сниппеты."""

from app.rag.citations import extract_citations, make_snippet
from app.rag.retrieval import RetrievedChunk


def _chunks(count: int) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(
            chunk_id=f"id-{index}",
            score=0.9,
            doc_key=f"doc-{index}",
            document_title=f"Документ {index}",
            material_type="book",
            heading_path=f"Документ {index} > Раздел",
            chunk_index=index,
            text=f"текст {index}",
        )
        for index in range(1, count + 1)
    ]


def test_source_line_is_cut_and_sets_order():
    result = extract_citations(
        "Ответ [2] и [1].\nИСТОЧНИКИ: 2, 1",
        _chunks(3),
        max_sources=8,
    )

    assert result.content_md == "Ответ [2] и [1]."
    assert [source.chunk_id for source in result.sources] == ["id-2", "id-1"]
    assert [source.source_no for source in result.sources] == [1, 2]
    assert [source.marker_no for source in result.sources] == [2, 1]


def test_sparse_markers_keep_marker_no_and_sequential_source_no():
    result = extract_citations("[1] [6] [8]", _chunks(10), max_sources=8)

    assert [source.chunk_id for source in result.sources] == ["id-1", "id-6", "id-8"]
    assert [source.marker_no for source in result.sources] == [1, 6, 8]
    assert [source.source_no for source in result.sources] == [1, 2, 3]


def test_markers_are_used_without_source_line():
    result = extract_citations("Сначала [1], повтор [1], потом [2].", _chunks(3), max_sources=8)

    assert [source.chunk_id for source in result.sources] == ["id-1", "id-2"]


def test_invalid_numbers_stay_text_and_create_no_source():
    text = "Ссылка [12] и [0], а также [1]."

    result = extract_citations(text, _chunks(5), max_sources=8)

    assert result.content_md == text
    assert [source.chunk_id for source in result.sources] == ["id-1"]


def test_duplicates_are_removed():
    result = extract_citations("[1] [2] [1] [2]", _chunks(5), max_sources=8)

    assert [source.chunk_id for source in result.sources] == ["id-1", "id-2"]


def test_limit_applies_to_markers():
    result = extract_citations("[1] [2] [3] [4]", _chunks(5), max_sources=2)

    assert [source.chunk_id for source in result.sources] == ["id-1", "id-2"]


def test_empty_source_line_gives_no_sources():
    result = extract_citations("Ответ.\nИСТОЧНИКИ:", _chunks(3), max_sources=8)

    assert result.sources == []
    assert result.content_md == "Ответ."


def test_no_citations_gives_empty_sources():
    result = extract_citations("Просто ответ без ссылок.", _chunks(3), max_sources=8)

    assert result.sources == []
    assert result.content_md == "Просто ответ без ссылок."


def test_snippet_strips_html_and_separates_table_cells():
    snippet = make_snippet(
        "<table><tr><th>Роль</th><th>Задачи</th></tr>"
        "<tr><td>PO</td><td>Бэклог &amp; приоритеты</td></tr></table>"
    )

    assert "<" not in snippet
    assert "&amp;" not in snippet
    assert "Роль · Задачи" in snippet
    assert "PO · Бэклог & приоритеты" in snippet


def test_snippet_is_limited_by_word_boundary():
    text = "слово " * 200

    snippet = make_snippet(text, limit=50)

    assert len(snippet) <= 50
    assert snippet.endswith("…")
    assert "слов" in snippet


def test_snippet_without_spaces_is_hard_cut():
    snippet = make_snippet("x" * 500, limit=50)

    assert len(snippet) == 50
    assert snippet.endswith("…")
