"""Нормализация канонического Markdown и pipe-таблицы → HTML.

Правила (docs/research/04-knowledge-base.md FR-5):

1. переводы строк к LF, удаление пробелов в конце строк, схлопывание трёх и
   более пустых строк до двух;
2. fenced-блоки кода исключены из любых преобразований;
3. существующие HTML-таблицы не изменяются и не разбираются повторно;
4. pipe-таблицы заменяются на HTML-таблицы с экранированием ячеек; при
   неудачном разборе таблица остаётся Markdown с warning в логе.
"""

import html
import re
from dataclasses import dataclass

import structlog

logger = structlog.get_logger(__name__)

_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_HTML_TABLE_START_RE = re.compile(r"<table\b", re.IGNORECASE)
_HTML_TABLE_END_RE = re.compile(r"</table\s*>", re.IGNORECASE)
_SEPARATOR_CELL_RE = re.compile(r"^:?-{3,}:?$")
_PLACEHOLDER = "\x00SEGMENT{}\x00"


@dataclass(frozen=True)
class _Segment:
    start: int
    lines: list[str]


def _protected_segments(lines: list[str]) -> tuple[list[str], list[_Segment]]:
    """Вынести в placeholder fenced-код и готовые HTML-таблицы."""
    result: list[str] = []
    segments: list[_Segment] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        fence = _FENCE_OPEN_RE.match(line)
        if fence:
            marker = fence.group(1)
            block = [line]
            index += 1
            closing = re.compile(rf"^\s{{0,3}}{re.escape(marker[0])}{{{len(marker)},}}\s*$")
            while index < len(lines):
                block.append(lines[index])
                index += 1
                if closing.match(block[-1]):
                    break
            result.append(_PLACEHOLDER.format(len(segments)))
            segments.append(_Segment(start=len(result) - 1, lines=block))
            continue

        if _HTML_TABLE_START_RE.search(line):
            block = [line]
            index += 1
            while not _HTML_TABLE_END_RE.search(block[-1]) and index < len(lines):
                block.append(lines[index])
                index += 1
            result.append(_PLACEHOLDER.format(len(segments)))
            segments.append(_Segment(start=len(result) - 1, lines=block))
            continue

        result.append(line)
        index += 1
    return result, segments


def _restore_segments(lines: list[str], segments: list[_Segment]) -> list[str]:
    restored: list[str] = []
    for line in lines:
        match = re.fullmatch(r"\x00SEGMENT(\d+)\x00", line)
        if match:
            restored.extend(segments[int(match.group(1))].lines)
        else:
            restored.append(line)
    return restored


def normalize_markdown(text: str) -> str:
    """Привести Markdown к каноническому виду (идемпотентно)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    protected, segments = _protected_segments(text.split("\n"))

    cleaned = [line.rstrip() for line in protected]
    joined = "\n".join(cleaned)
    joined = re.sub(r"\n{4,}", "\n\n\n", joined)
    restored = _restore_segments(joined.split("\n"), segments)

    result = "\n".join(restored).strip("\n")
    return f"{result}\n" if result else ""


def _split_row(row: str) -> list[str]:
    """Разбить строку таблицы по `|` с учётом экранирования `\\|`."""
    stripped = row.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells = re.split(r"(?<!\\)\|", stripped)
    return [cell.strip().replace("\\|", "|") for cell in cells]


def _is_separator(line: str) -> bool:
    stripped = line.strip()
    if "|" not in stripped or "-" not in stripped:
        return False
    cells = _split_row(stripped)
    return bool(cells) and all(_SEPARATOR_CELL_RE.match(cell) for cell in cells)


def _table_to_html(header: list[str], body: list[list[str]]) -> str:
    head = "".join(f"<th>{html.escape(cell, quote=True)}</th>" for cell in header)
    rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(cell, quote=True)}</td>" for cell in row) + "</tr>"
        for row in body
    )
    return (
        f"<table><thead><tr>{head}</tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def markdown_tables_to_html(text: str) -> str:
    """Заменить pipe-таблицы на HTML; при ошибке оставить Markdown и warning."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    protected, segments = _protected_segments(lines)

    output: list[str] = []
    index = 0
    while index < len(protected):
        line = protected[index]
        if (
            "|" in line
            and index + 1 < len(protected)
            and _is_separator(protected[index + 1])
        ):
            header = _split_row(line)
            body: list[list[str]] = []
            cursor = index + 2
            while cursor < len(protected):
                candidate = protected[cursor]
                if not candidate.strip() or "|" not in candidate:
                    break
                body.append(_split_row(candidate))
                cursor += 1

            if body and all(len(row) == len(header) for row in body):
                output.append(_table_to_html(header, body))
                index = cursor
                continue

            logger.warning("table_parse_failed", header_cells=len(header))
            output.extend(protected[index:cursor])
            index = cursor
            continue

        output.append(line)
        index += 1

    return "\n".join(_restore_segments(output, segments))
