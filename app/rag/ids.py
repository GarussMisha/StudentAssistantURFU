"""Детерминированные идентификаторы и хеши.

- `chunk_id = uuid5(KB_NAMESPACE, "doc_key|heading_path|chunk_index|text_sha256")`;
- `source_sha256` / `content_sha256` / `text_sha256` — SHA-256;
- `corpus_content_hash` — SHA-256 от строк `doc_key:<content_sha256>` по `indexed`
  документам, отсортированным по `doc_key` (04 FR-7, FR-11).
"""

import hashlib
from collections.abc import Iterable
from uuid import UUID, uuid5

KB_NAMESPACE = UUID("0cc10b57-b13e-59c7-8cae-2bcbe918454a")


def sha256_hex(data: bytes | str) -> str:
    """SHA-256 в hex (lower-case)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def source_sha256(data: bytes) -> str:
    """Хеш байтов исходного файла."""
    return sha256_hex(data)


def content_sha256(markdown: str) -> str:
    """Хеш канонического Markdown."""
    return sha256_hex(markdown)


def text_sha256(text: str) -> str:
    """Хеш текста чанка (с перекрытием)."""
    return sha256_hex(text)


def chunk_id(
    doc_key: str, heading_path: str, chunk_index: int, text_sha256_hex: str
) -> UUID:
    """Стабильный идентификатор точки (`uuid5`, валиден как point ID Qdrant)."""
    seed = f"{doc_key}|{heading_path}|{chunk_index}|{text_sha256_hex}"
    return uuid5(KB_NAMESPACE, seed)


def corpus_content_hash(items: Iterable[tuple[str, str]]) -> str:
    """Воспроизводимый хеш корпуса: `doc_key:<content_sha256>`, сортировка, `\\n`."""
    rows = sorted(items, key=lambda item: item[0])
    payload = "\n".join(f"{doc_key}:{content_sha}" for doc_key, content_sha in rows)
    return sha256_hex(payload)
