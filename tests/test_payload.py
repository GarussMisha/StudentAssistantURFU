"""Payload точки и вход эмбеддинга."""

from app.rag.payload import build_payload, embedding_input


def test_payload_contains_required_fields_and_clean_text():
    payload = build_payload(
        doc_key="doc",
        document_title="Заголовок",
        material_type="book",
        heading_path="Заголовок > Раздел",
        chunk_index=3,
        text="чистый текст без заголовка",
        source_file="doc.md",
    )

    assert payload == {
        "doc_key": "doc",
        "document_title": "Заголовок",
        "material_type": "book",
        "heading_path": "Заголовок > Раздел",
        "chunk_index": 3,
        "text": "чистый текст без заголовка",
        "source_file": "doc.md",
    }
    assert "Заголовок" not in payload["text"]


def test_embedding_input_has_title_exactly_once():
    heading_path = "Заголовок > Раздел"
    text = "текст чанка"

    value = embedding_input(heading_path, text)

    assert value == "Заголовок > Раздел\nтекст чанка"
    assert value.count("Заголовок") == 1
