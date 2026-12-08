"""Источники ответа: строка `ИСТОЧНИКИ:`, маркеры `[n]` и сниппеты для цитат.

Контракт — `docs/research/05-rag-answering.md` FR-7: строка источников
вырезается из текста, валидны только номера 1…n контекста, дубликаты
удаляются, максимум `MAX_SOURCES`, сниппет — plain-text ≤ 400 символов.
"""

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.rag.retrieval import RetrievedChunk

SNIPPET_LIMIT = 400

SOURCE_LINE_RE = re.compile(r"(?im)^[ \t]*ИСТОЧНИКИ\s*:\s*(.*?)[ \t]*$")
MARKER_RE = re.compile(r"\[(\d{1,2})\]")
NUMBER_RE = re.compile(r"\d{1,2}")
TAG_RE = re.compile(r"<[^>]+>")
SPACES_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Source:
    """Источник ответа для `RagResult` и будущего SSE."""

    source_no: int
    marker_no: int
    chunk_id: str
    doc_key: str
    document_title: str
    material_type: str
    heading_path: str
    snippet: str


@dataclass(frozen=True)
class CitationResult:
    """Текст без строки источников и собранный список."""

    content_md: str
    sources: list[Source]


def extract_citations(
    text: str,
    chunks: Sequence[RetrievedChunk],
    *,
    max_sources: int,
) -> CitationResult:
    """Вырезать строку `ИСТОЧНИКИ:` и собрать использованные фрагменты."""
    match = SOURCE_LINE_RE.search(text)
    if match:
        content = (text[: match.start()] + text[match.end() :]).strip()
        numbers = [int(value) for value in NUMBER_RE.findall(match.group(1))]
    else:
        content = text.strip()
        numbers = [int(value) for value in MARKER_RE.findall(content)]

    return CitationResult(
        content_md=content,
        sources=_build_sources(numbers, chunks, max_sources),
    )


def _build_sources(
    numbers: Sequence[int],
    chunks: Sequence[RetrievedChunk],
    max_sources: int,
) -> list[Source]:
    sources: list[Source] = []
    seen: set[int] = set()
    for number in numbers:
        if number < 1 or number > len(chunks) or number in seen:
            continue
        seen.add(number)
        chunk = chunks[number - 1]
        sources.append(
            Source(
                source_no=len(sources) + 1,
                marker_no=number,
                chunk_id=chunk.chunk_id,
                doc_key=chunk.doc_key,
                document_title=chunk.document_title,
                material_type=chunk.material_type,
                heading_path=chunk.heading_path,
                snippet=make_snippet(chunk.text),
            )
        )
        if len(sources) >= max_sources:
            break
    return sources


def make_snippet(text: str, limit: int = SNIPPET_LIMIT) -> str:
    """Plain-text сниппет без HTML; ячейки таблиц разделены ` · `."""
    cleaned = re.sub(r"</t[dh]>", " · ", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"</tr>", " · ", cleaned, flags=re.IGNORECASE)
    cleaned = TAG_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = SPACES_RE.sub(" ", cleaned).strip()
    cleaned = re.sub(r"(?:\s*·\s*)+", " · ", cleaned).strip(" ·")
    if len(cleaned) <= limit:
        return cleaned

    cut = cleaned[: limit - 1]
    space = cut.rfind(" ")
    if space > 0:
        cut = cut[:space]
    return cut.rstrip(" ·") + "…"
