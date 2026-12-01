"""Предупреждение ungrounded-ответа и работа с ним.

Выделено отдельно, чтобы `prompts` и `history` не импортировали друг друга:
история вырезает предупреждение, промпты его требуют, а пайплайн гарантирует.
"""

UNGROUNDED_WARNING = "> ⚠️ Ответ не основан на базе знаний проекта"
WARNING_MARKER = "не основан на базе знаний проекта"


def strip_warning(text: str) -> str:
    """Убрать строку предупреждения из начала текста."""
    lines = text.lstrip().splitlines()
    if lines and WARNING_MARKER in lines[0]:
        return "\n".join(lines[1:]).strip()
    return text.strip()


def ensure_warning(text: str) -> str:
    """Гарантировать предупреждение первой строкой ungrounded-ответа."""
    stripped = text.lstrip()
    lines = stripped.splitlines()
    if lines and WARNING_MARKER in lines[0]:
        return "\n".join([UNGROUNDED_WARNING, *lines[1:]]).strip()
    if not stripped:
        return UNGROUNDED_WARNING
    return f"{UNGROUNDED_WARNING}\n\n{stripped}"
