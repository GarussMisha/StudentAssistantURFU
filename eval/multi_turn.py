"""Загрузка и валидация `eval/multi_turn.yaml`.

Контракт — `docs/research/08-quality-evaluation.md` FR-1, QA-05: 5 диалогов по
3 реплики, для каждого диалога ожидается документ последнего ответа и критерий
зачёта. Диалоги оцениваются отдельно от одиночных вопросов.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from eval.dataset import DatasetError

MULTI_TURN_TOTAL = 5
MULTI_TURN_TURNS = 3

DIALOGUE_KEYS = frozenset({"version", "dialogues"})
DIALOGUE_ITEM_KEYS = frozenset({"id", "expected_documents", "criterion", "turns", "notes"})


@dataclass(frozen=True)
class Dialogue:
    """Один multi-turn диалог для прогона и ручной оценки."""

    id: str
    expected_documents: tuple[str, ...]
    criterion: str
    turns: tuple[str, ...]
    notes: str = ""


def load_multi_turn(
    path: Path,
    *,
    indexed: Mapping[str, str] | None = None,
) -> tuple[Dialogue, ...]:
    """Прочитать YAML и проверить количество, реплики и ожидаемые документы.

    Без `indexed` проверка наличия документов в корпусе пропускается (режим
    `--http` без локальной БД).
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise DatasetError(f"не удалось прочитать multi-turn датасет: {path}") from exc
    except yaml.YAMLError as exc:
        raise DatasetError(f"некорректный YAML multi-turn: {exc}") from exc

    if not isinstance(raw, dict):
        raise DatasetError("multi-turn датасет должен быть YAML-объектом")
    extra = set(raw) - DIALOGUE_KEYS
    if extra:
        raise DatasetError(f"лишние ключи multi-turn: {', '.join(sorted(extra))}")
    if raw.get("version") != 1:
        raise DatasetError("версия multi-turn датасета должна быть 1")

    items = raw.get("dialogues")
    if not isinstance(items, list) or not items:
        raise DatasetError("список dialogues пуст")

    dialogues: list[Dialogue] = []
    seen: set[str] = set()
    for item in items:
        dialogue = _parse_dialogue(item, indexed)
        if dialogue.id in seen:
            raise DatasetError(f"дубликат id диалога: {dialogue.id}")
        seen.add(dialogue.id)
        dialogues.append(dialogue)

    if len(dialogues) != MULTI_TURN_TOTAL:
        raise DatasetError(f"нужно {MULTI_TURN_TOTAL} диалогов, найдено {len(dialogues)}")
    return tuple(dialogues)


def _parse_dialogue(item: Any, indexed: Mapping[str, str] | None) -> Dialogue:
    if not isinstance(item, dict):
        raise DatasetError("диалог должен быть YAML-объектом")
    extra = set(item) - DIALOGUE_ITEM_KEYS
    if extra:
        raise DatasetError(f"лишние ключи диалога: {', '.join(sorted(extra))}")

    dialogue_id = item.get("id")
    if not isinstance(dialogue_id, str) or not dialogue_id.strip():
        raise DatasetError("у диалога пустой id")

    documents = item.get("expected_documents")
    if (
        not isinstance(documents, list)
        or not documents
        or not all(isinstance(document, str) and document for document in documents)
    ):
        raise DatasetError(f"{dialogue_id}: expected_documents должен быть непустым списком")
    if len(set(documents)) != len(documents):
        raise DatasetError(f"{dialogue_id}: повтор в expected_documents")
    for document in documents:
        if indexed is not None and document not in indexed:
            raise DatasetError(f"{dialogue_id}: документ {document} отсутствует среди indexed")

    turns = item.get("turns")
    if not isinstance(turns, list) or not all(
        isinstance(turn, str) and turn.strip() for turn in turns
    ):
        raise DatasetError(f"{dialogue_id}: turns должен быть списком непустых строк")
    if len(turns) != MULTI_TURN_TURNS:
        raise DatasetError(f"{dialogue_id}: нужно {MULTI_TURN_TURNS} реплики, найдено {len(turns)}")

    criterion = item.get("criterion")
    if not isinstance(criterion, str) or not criterion.strip():
        raise DatasetError(f"{dialogue_id}: пустой criterion")
    notes = item.get("notes", "")
    if not isinstance(notes, str):
        raise DatasetError(f"{dialogue_id}: notes должен быть строкой")

    return Dialogue(
        id=dialogue_id,
        expected_documents=tuple(documents),
        criterion=criterion.strip(),
        turns=tuple(turn.strip() for turn in turns),
        notes=notes,
    )
