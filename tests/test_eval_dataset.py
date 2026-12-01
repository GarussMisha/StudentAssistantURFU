"""Валидация smoke-датасета: структура, документы, покрытие и хеш корпуса."""

from pathlib import Path

import pytest
import yaml
from eval.dataset import DatasetError, load_dataset

INDEXED = {
    "m1": "methodical",
    "m2": "methodical",
    "g1": "gost",
    "g2": "gost",
    "b1": "book",
    "b2": "book",
    "s1": "standard",
    "s2": "standard",
    "a1": "article",
    "a2": "article",
}
HASH = "abc123"


def _question(question_id: str, subset: str, documents: list[str]) -> dict:
    item = {
        "id": question_id,
        "subset": subset,
        "question": f"Вопрос {question_id}?",
        "expected_documents": documents,
        "key_facts": ["факт"],
    }
    if subset == "grounded":
        item["expected_heading"] = "Раздел"
        item["reference_answer"] = "Ответ"
    return item


def _dataset(questions: list[dict] | None = None, **overrides) -> dict:
    if questions is None:
        questions = [
            _question("m1", "grounded", ["m1"]),
            _question("m2", "grounded", ["m2"]),
            _question("g1", "grounded", ["g1"]),
            _question("g2", "grounded", ["g2"]),
            _question("b1", "grounded", ["b1"]),
            _question("b2", "grounded", ["b2"]),
            _question("s1", "grounded", ["s1"]),
            _question("s2", "grounded", ["s2"]),
            _question("a1", "grounded", ["a1"]),
            _question("a2", "grounded", ["a2"]),
            _question("u1", "ungrounded", []),
            _question("u2", "ungrounded", []),
            _question("u3", "ungrounded", []),
        ]
    data = {"version": 1, "corpus_content_hash": HASH, "questions": questions}
    data.update(overrides)
    return data


def _write(tmp_path, data) -> Path:
    path = tmp_path / "dataset.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def _load(path):
    return load_dataset(path, indexed=INDEXED, corpus_hash=HASH)


def test_valid_dataset_loads(tmp_path):
    dataset = _load(_write(tmp_path, _dataset()))

    assert len(dataset.questions) == 13
    assert len(dataset.select(["u1", "m1"])) == 2


def test_duplicate_id_is_rejected(tmp_path):
    questions = _dataset()["questions"]
    questions[1]["id"] = "m1"

    with pytest.raises(DatasetError, match="дубликат"):
        _load(_write(tmp_path, _dataset(questions)))


def test_unknown_document_is_rejected(tmp_path):
    questions = _dataset()["questions"]
    questions[0]["expected_documents"] = ["missing"]

    with pytest.raises(DatasetError, match="отсутствует среди indexed"):
        _load(_write(tmp_path, _dataset(questions)))


def test_coverage_requires_two_questions_per_type(tmp_path):
    questions = [
        question
        for question in _dataset()["questions"]
        if question["id"] != "m2"
    ]

    with pytest.raises(DatasetError, match="material_type methodical"):
        _load(_write(tmp_path, _dataset(questions)))


def test_corpus_hash_mismatch_is_rejected(tmp_path):
    with pytest.raises(DatasetError, match="corpus_content_hash"):
        _load(_write(tmp_path, _dataset(corpus_content_hash="other")))


def test_ungrounded_with_documents_is_rejected(tmp_path):
    questions = _dataset()["questions"]
    questions[-1]["expected_documents"] = ["m1"]

    with pytest.raises(DatasetError, match="ungrounded"):
        _load(_write(tmp_path, _dataset(questions)))


def test_extra_question_key_is_rejected(tmp_path):
    questions = _dataset()["questions"]
    questions[0]["bogus"] = "x"

    with pytest.raises(DatasetError, match="лишние ключи вопроса"):
        _load(_write(tmp_path, _dataset(questions)))


def test_bad_version_is_rejected(tmp_path):
    with pytest.raises(DatasetError, match="версия"):
        _load(_write(tmp_path, _dataset(version=2)))


def test_empty_questions_is_rejected(tmp_path):
    with pytest.raises(DatasetError, match="questions пуст"):
        _load(_write(tmp_path, _dataset(questions=[])))


def test_select_unknown_id_is_rejected(tmp_path):
    dataset = _load(_write(tmp_path, _dataset()))

    with pytest.raises(DatasetError, match="неизвестные id"):
        dataset.select(["nope"])
