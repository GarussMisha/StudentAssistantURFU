"""Загрузка и валидация `eval/dataset.yaml`.

Контракт — `docs/research/08-quality-evaluation.md` FR-1: датасет привязан к
`corpus_content_hash`, grounded-вопросы покрывают каждый `material_type`
минимум двумя вопросами, `expected_documents` существуют со статусом `indexed`.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

GROUNDED = "grounded"
UNGROUNDED = "ungrounded"
SUBSETS = frozenset({GROUNDED, UNGROUNDED})

DATASET_KEYS = frozenset({"version", "corpus_content_hash", "questions"})
QUESTION_KEYS = frozenset(
    {
        "id",
        "subset",
        "question",
        "expected_documents",
        "expected_heading",
        "reference_answer",
        "key_facts",
        "notes",
    }
)


class DatasetError(Exception):
    """Датасет невалиден или не соответствует текущему корпусу."""


@dataclass(frozen=True)
class Question:
    """Один вопрос smoke-датасета."""

    id: str
    subset: str
    question: str
    expected_documents: tuple[str, ...] = ()
    expected_heading: str = ""
    reference_answer: str = ""
    key_facts: tuple[str, ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class Dataset:
    """Провалидированный датасет с привязкой к корпусу."""

    version: int
    corpus_content_hash: str
    questions: tuple[Question, ...]

    def select(self, only: Sequence[str] | None = None) -> tuple[Question, ...]:
        """Выбрать вопросы для прогона в порядке датасета."""
        if not only:
            return self.questions
        known = {question.id for question in self.questions}
        unknown = [question_id for question_id in only if question_id not in known]
        if unknown:
            raise DatasetError(f"неизвестные id в --only: {', '.join(unknown)}")
        selected = set(only)
        return tuple(
            question for question in self.questions if question.id in selected
        )


def load_dataset(
    path: Path,
    *,
    indexed: Mapping[str, str],
    corpus_hash: str,
) -> Dataset:
    """Прочитать YAML и проверить структуру, корпус и покрытие типов."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise DatasetError(f"не удалось прочитать датасет: {path}") from exc
    except yaml.YAMLError as exc:
        raise DatasetError(f"некорректный YAML датасета: {exc}") from exc

    if not isinstance(raw, dict):
        raise DatasetError("датасет должен быть YAML-объектом")
    extra = set(raw) - DATASET_KEYS
    if extra:
        raise DatasetError(f"лишние ключи датасета: {', '.join(sorted(extra))}")

    version = raw.get("version")
    if version != 1:
        raise DatasetError("версия датасета должна быть 1")

    stored_hash = raw.get("corpus_content_hash")
    if not isinstance(stored_hash, str) or not stored_hash:
        raise DatasetError("не задан corpus_content_hash")
    if stored_hash != corpus_hash:
        raise DatasetError(
            "corpus_content_hash датасета не совпадает с текущим корпусом: "
            "пересоберите датасет"
        )

    items = raw.get("questions")
    if not isinstance(items, list) or not items:
        raise DatasetError("список questions пуст")

    questions: list[Question] = []
    seen: set[str] = set()
    for item in items:
        question = _parse_question(item)
        if question.id in seen:
            raise DatasetError(f"дубликат id: {question.id}")
        seen.add(question.id)
        questions.append(question)

    _check_documents(questions, indexed)
    _check_coverage(questions, indexed)
    return Dataset(
        version=version,
        corpus_content_hash=stored_hash,
        questions=tuple(questions),
    )


def _parse_question(item: Any) -> Question:
    if not isinstance(item, dict):
        raise DatasetError("вопрос должен быть YAML-объектом")
    extra = set(item) - QUESTION_KEYS
    if extra:
        raise DatasetError(f"лишние ключи вопроса: {', '.join(sorted(extra))}")

    question_id = item.get("id")
    if not isinstance(question_id, str) or not question_id.strip():
        raise DatasetError("у вопроса пустой id")
    subset = item.get("subset")
    if subset not in SUBSETS:
        raise DatasetError(f"{question_id}: subset должен быть grounded или ungrounded")
    text = item.get("question")
    if not isinstance(text, str) or not text.strip():
        raise DatasetError(f"{question_id}: пустой текст вопроса")

    documents = item.get("expected_documents", [])
    if not isinstance(documents, list) or not all(
        isinstance(document, str) and document for document in documents
    ):
        raise DatasetError(f"{question_id}: expected_documents должен быть списком строк")
    if len(set(documents)) != len(documents):
        raise DatasetError(f"{question_id}: повтор в expected_documents")
    if subset == GROUNDED and not documents:
        raise DatasetError(f"{question_id}: grounded-вопрос без expected_documents")
    if subset == UNGROUNDED and documents:
        raise DatasetError(f"{question_id}: у ungrounded-вопроса не должно быть документов")

    facts = item.get("key_facts", [])
    if not isinstance(facts, list) or not all(isinstance(fact, str) for fact in facts):
        raise DatasetError(f"{question_id}: key_facts должен быть списком строк")

    for field in ("expected_heading", "reference_answer", "notes"):
        value = item.get(field, "")
        if not isinstance(value, str):
            raise DatasetError(f"{question_id}: {field} должен быть строкой")

    return Question(
        id=question_id,
        subset=subset,
        question=text.strip(),
        expected_documents=tuple(documents),
        expected_heading=item.get("expected_heading", ""),
        reference_answer=item.get("reference_answer", ""),
        key_facts=tuple(facts),
        notes=item.get("notes", ""),
    )


def _check_documents(
    questions: Sequence[Question], indexed: Mapping[str, str]
) -> None:
    for question in questions:
        for document in question.expected_documents:
            if document not in indexed:
                raise DatasetError(
                    f"{question.id}: документ {document} отсутствует среди indexed"
                )


def _check_coverage(
    questions: Sequence[Question], indexed: Mapping[str, str]
) -> None:
    counts: Counter[str] = Counter()
    for question in questions:
        if question.subset != GROUNDED:
            continue
        types = {indexed[document] for document in question.expected_documents}
        counts.update(types)

    for material_type in set(indexed.values()):
        if counts[material_type] < 2:
            raise DatasetError(
                f"недостаточное покрытие material_type {material_type}: "
                f"нужно минимум 2 grounded-вопроса"
            )
