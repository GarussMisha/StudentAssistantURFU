"""Детерминированный чанкер по заголовкам (docs/research/04 FR-6, KB-24).

Вход — канонический Markdown. Выход — список `Chunk` с `heading_path`,
`chunk_index` после дедупликации, `text_sha256` и `chunk_id`.

Правила: целевой размер 600, максимум 900, минимум 150, перекрытие 150;
атомарные блоки (HTML-таблица, fenced-код, цитата) не смешиваются с текстом и
дробятся только сверх 3000 символов.
"""

import re
from dataclasses import dataclass, replace
from uuid import UUID

import structlog

from app.core.config import get_settings
from app.rag import ids

logger = structlog.get_logger(__name__)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_TABLE_START_RE = re.compile(r"<table\b", re.IGNORECASE)
_TABLE_END_RE = re.compile(r"</table\s*>", re.IGNORECASE)
_THEAD_RE = re.compile(r"<thead\b.*?</thead>", re.IGNORECASE | re.DOTALL)
_TBODY_RE = re.compile(r"<tbody\b.*?</tbody>", re.IGNORECASE | re.DOTALL)
_ROW_RE = re.compile(r"<tr\b.*?</tr>", re.IGNORECASE | re.DOTALL)
_QUOTE_RE = re.compile(r"^\s*>")

TEXT = "text"
TABLE = "table"
CODE = "code"
QUOTE = "quote"
ATOMIC_KINDS = frozenset({TABLE, CODE, QUOTE})


@dataclass(frozen=True)
class ChunkParams:
    """Параметры чанкинга (из `Settings`)."""

    target: int = 600
    maximum: int = 900
    minimum: int = 150
    overlap: int = 150
    absolute_max: int = 3000

    @classmethod
    def from_settings(cls) -> ChunkParams:
        settings = get_settings()
        return cls(
            target=settings.CHUNK_TARGET,
            maximum=settings.CHUNK_MAX,
            minimum=settings.CHUNK_MIN,
            overlap=settings.CHUNK_OVERLAP,
            absolute_max=settings.CHUNK_ABSOLUTE_MAX,
        )


@dataclass
class Chunk:
    """Один чанк документа."""

    heading_path: str
    text: str
    chunk_index: int = 0
    text_sha256: str = ""
    chunk_id: UUID | None = None


@dataclass(frozen=True)
class Block:
    kind: str
    text: str


@dataclass
class Section:
    stack: list[tuple[int, str]]
    blocks: list[Block]


def extract_first_h1(markdown: str) -> str | None:
    """Первый заголовок H1 вне fenced-блоков."""
    in_fence = False
    fence_char = ""
    for line in markdown.split("\n"):
        fence = _FENCE_OPEN_RE.match(line)
        if fence:
            marker = fence.group(1)
            if not in_fence:
                in_fence, fence_char = True, marker[0]
            elif marker[0] == fence_char:
                in_fence = False
            continue
        if in_fence:
            continue
        heading = _HEADING_RE.match(line)
        if heading and len(heading.group(1)) == 1:
            return heading.group(2).strip()
    return None


def _collect_fence(lines: list[str], start: int) -> tuple[list[str], int]:
    marker = _FENCE_OPEN_RE.match(lines[start]).group(1)  # type: ignore[union-attr]
    closing = re.compile(rf"^\s{{0,3}}{re.escape(marker[0])}{{{len(marker)},}}\s*$")
    block = [lines[start]]
    index = start + 1
    while index < len(lines):
        block.append(lines[index])
        index += 1
        if closing.match(block[-1]):
            break
    return block, index


def _collect_html_table(lines: list[str], start: int) -> tuple[list[str], int]:
    block = [lines[start]]
    index = start + 1
    while not _TABLE_END_RE.search(block[-1]) and index < len(lines):
        block.append(lines[index])
        index += 1
    return block, index


def _collect_quote(lines: list[str], start: int) -> tuple[list[str], int]:
    block = []
    index = start
    while index < len(lines) and _QUOTE_RE.match(lines[index]):
        block.append(lines[index])
        index += 1
    return block, index


def parse_sections(markdown: str) -> list[Section]:
    """Разметить документ по заголовкам на секции с атомарными блоками."""
    lines = markdown.split("\n")
    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    blocks: list[Block] = []
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            text = "\n".join(line.strip() for line in paragraph).strip()
            if text:
                blocks.append(Block(TEXT, text))
            paragraph.clear()

    def flush_section() -> None:
        flush_paragraph()
        if blocks:
            sections.append(Section(list(stack), list(blocks)))
            blocks.clear()

    index = 0
    while index < len(lines):
        line = lines[index]

        if _FENCE_OPEN_RE.match(line):
            flush_paragraph()
            block, index = _collect_fence(lines, index)
            blocks.append(Block(CODE, "\n".join(block)))
            continue

        if _TABLE_START_RE.search(line):
            flush_paragraph()
            block, index = _collect_html_table(lines, index)
            blocks.append(Block(TABLE, "\n".join(block)))
            continue

        if _QUOTE_RE.match(line):
            flush_paragraph()
            block, index = _collect_quote(lines, index)
            blocks.append(Block(QUOTE, "\n".join(block)))
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            flush_section()
            level = len(heading.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading.group(2).strip()))
            index += 1
            continue

        if not line.strip():
            flush_paragraph()
            index += 1
            continue

        paragraph.append(line)
        index += 1

    flush_section()
    return sections


def heading_path_for(stack: list[tuple[int, str]], title: str) -> str:
    """Путь заголовков через ` > ` с корнем в `title` (корень не дублируется)."""
    segments = [title]
    for level, text in stack:
        if level == 1 and text == title:
            continue
        segments.append(text)
    return " > ".join(segment for segment in segments if segment)


def overlap_tail(text: str, overlap: int = 150, max_adjust: int = 20) -> str:
    """Хвост длиной около `overlap`, выровненный по границе слова (≤ 20 симв.)."""
    if len(text) <= overlap:
        return text
    window = text[-overlap:]
    limit = min(max_adjust, len(window) - 1)
    boundary = window.find(" ", 0, limit + 1)
    if boundary != -1:
        return window[boundary + 1 :]
    return window


def _split_text(text: str, params: ChunkParams) -> list[str]:
    """Нарезать текст секции на чанки с перекрытием."""
    remaining = text.strip("\n")
    if not remaining.strip():
        return []

    chunks: list[str] = []
    while len(remaining) > params.maximum:
        cut = remaining.rfind(" ", params.target, params.maximum)
        if cut == -1:
            # В окне [target, maximum) пробела нет: либо длинное слово, либо
            # слово, которое целиком не помещается в текущий чанк.
            cut = remaining.rfind(" ", 0, params.maximum)
            word_too_long = False
            if cut != -1:
                next_space = remaining.find(" ", cut + 1)
                word_end = next_space if next_space != -1 else len(remaining)
                word_too_long = word_end - (cut + 1) > params.maximum
            if cut <= 0 or word_too_long:
                logger.warning("word_too_long", max_chars=params.maximum)
                cut = params.maximum
        if cut <= 0:
            logger.warning("word_too_long", max_chars=params.maximum)
            cut = params.maximum

        chunk = remaining[:cut].rstrip()
        if chunk:
            chunks.append(chunk)

        tail = overlap_tail(remaining[:cut], params.overlap)
        next_start = cut - len(tail) if tail else cut
        if next_start <= 0:
            # Перекрытие не должно поглощать весь срез: иначе цикл не сдвинется.
            next_start = cut
        remaining = remaining[next_start:].lstrip("\n")

    final = remaining.strip("\n")
    if final.strip():
        chunks.append(final)
    return chunks


def _split_table(block: str, params: ChunkParams) -> list[str]:
    """Разрезать HTML-таблицу по строкам с повтором `<thead>`."""
    head_match = _THEAD_RE.search(block)
    body_match = _TBODY_RE.search(block)
    if not head_match or not body_match:
        return [block]

    prefix = f"<table>{head_match.group(0)}<tbody>"
    suffix = "</tbody></table>"
    rows = _ROW_RE.findall(body_match.group(0))

    parts: list[str] = []
    current = ""
    for row in rows:
        candidate = current + row
        if current and len(prefix) + len(candidate) + len(suffix) > params.absolute_max:
            parts.append(f"{prefix}{current}{suffix}")
            current = row
        else:
            current = candidate

    if current:
        part = f"{prefix}{current}{suffix}"
        if len(part) > params.absolute_max:
            logger.warning("table_row_too_long", max_chars=params.absolute_max)
        parts.append(part)
    return parts or [block]


def _split_by_lines(block: str, params: ChunkParams) -> list[str]:
    """Код и цитаты: резать по строкам, не разрывая строку."""
    parts: list[str] = []
    current = ""
    for line in block.split("\n"):
        if len(line) > params.absolute_max:
            logger.warning("line_too_long", max_chars=params.absolute_max)
        candidate = f"{current}\n{line}" if current else line
        if current and len(candidate) > params.absolute_max:
            parts.append(current)
            current = line
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts or [block]


def _split_atomic(block: Block, params: ChunkParams) -> list[str]:
    if len(block.text) <= params.absolute_max:
        return [block.text]
    if block.kind == TABLE:
        return _split_table(block.text, params)
    return _split_by_lines(block.text, params)


def _chunks_for_section(section: Section, title: str, params: ChunkParams) -> list[Chunk]:
    heading_path = heading_path_for(section.stack, title)
    pieces: list[tuple[str, bool]] = []
    text_buffer: list[str] = []

    def flush_text() -> None:
        if text_buffer:
            pieces.extend((piece, False) for piece in _split_text("\n\n".join(text_buffer), params))
            text_buffer.clear()

    for block in section.blocks:
        if block.kind in ATOMIC_KINDS:
            flush_text()
            pieces.extend((piece, True) for piece in _split_atomic(block, params))
        else:
            text_buffer.append(block.text)
    flush_text()

    if (
        len(pieces) >= 2
        and not pieces[-1][1]
        and not pieces[-2][1]
        and len(pieces[-1][0].strip()) < params.minimum
    ):
        merged = f"{pieces[-2][0].rstrip()}\n\n{pieces[-1][0].lstrip()}"
        if len(merged) <= params.maximum:
            pieces[-2:] = [(merged, False)]

    return [Chunk(heading_path=heading_path, text=piece.strip()) for piece, _atomic in pieces]


def chunk_document(
    markdown: str,
    *,
    doc_key: str,
    title: str | None = None,
    params: ChunkParams | None = None,
) -> list[Chunk]:
    """Нарезать документ на чанки и финализировать идентификаторы."""
    params = params or ChunkParams.from_settings()
    if title is None:
        title = extract_first_h1(markdown) or ""

    raw_chunks: list[Chunk] = []
    for section in parse_sections(markdown):
        raw_chunks.extend(_chunks_for_section(section, title, params))

    seen: set[str] = set()
    result: list[Chunk] = []
    for chunk in raw_chunks:
        text = chunk.text.strip()
        if not text:
            continue
        digest = ids.text_sha256(text)
        if digest in seen:
            continue
        seen.add(digest)
        result.append(replace(chunk, text=text, text_sha256=digest))

    for index, chunk in enumerate(result):
        chunk.chunk_index = index
        chunk.chunk_id = ids.chunk_id(doc_key, chunk.heading_path, index, chunk.text_sha256)
    return result
