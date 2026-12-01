"""Payload точки индекса и вход эмбеддинга.

Поля payload — docs/research/04 FR-7: `doc_key`, `document_title`,
`material_type`, `heading_path`, `chunk_index`, `text`, `source_file`.
Эмбеддинг — от `heading_path\\n{text}`: `heading_path` уже содержит `title`,
поэтому повторного `document_title` нет (D8).
"""

from typing import Any


def embedding_input(heading_path: str, text: str) -> str:
    """Текст, который уходит в модель эмбеддингов."""
    return f"{heading_path}\n{text}"


def build_payload(
    *,
    doc_key: str,
    document_title: str,
    material_type: str,
    heading_path: str,
    chunk_index: int,
    text: str,
    source_file: str,
) -> dict[str, Any]:
    """Payload точки Qdrant: чистый текст чанка без заголовка."""
    return {
        "doc_key": doc_key,
        "document_title": document_title,
        "material_type": material_type,
        "heading_path": heading_path,
        "chunk_index": chunk_index,
        "text": text,
        "source_file": source_file,
    }
