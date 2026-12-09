"""Валидация датасета M4: 20 + 20, покрытие документов и типов, пул кандидатов."""

from pathlib import Path

import pytest
import yaml
from eval.dataset import DatasetError, load_candidates, load_dataset

INDEXED = {
    "m1": "methodical",
    "m2": "methodical",
    "m3": "methodical",
    "g1": "gost",
    "g2": "gost",
    "g3": "gost",
    "b1": "book",
    "b2": "book",
    "s1": "standard",
    "s2": "standard",
    "a1": "article",
    "a2": "article",
}
HASH = "abc123"
DOCS = list(INDEXED)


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


def _grounded_questions(count: int = 20) -> list[dict]:
    return [
        _question(f"g{index:02d}", "grounded", [DOCS[index % len(DOCS)]]) for index in range(count)
    ]


def _dataset(questions: list[dict] | None = None, **overrides) -> dict:
    if questions is None:
        questions = _grounded_questions()
        questions += [_question(f"u{index:02d}", "ungrounded", []) for index in range(20)]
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

    assert len(dataset.questions) == 40
    assert len(dataset.select(["u01", "g01"])) == 2


def test_grounded_count_is_enforced(tmp_path):
    questions = _grounded_questions(19)
    questions += [_question(f"u{index:02d}", "ungrounded", []) for index in range(20)]

    with pytest.raises(DatasetError, match="20 grounded"):
        _load(_write(tmp_path, _dataset(questions)))


def test_ungrounded_count_is_enforced(tmp_path):
    questions = _grounded_questions()
    questions += [_question(f"u{index:02d}", "ungrounded", []) for index in range(19)]

    with pytest.raises(DatasetError, match="20 ungrounded"):
        _load(_write(tmp_path, _dataset(questions)))


def test_duplicate_id_is_rejected(tmp_path):
    questions = _dataset()["questions"]
    questions[1]["id"] = "g00"

    with pytest.raises(DatasetError, match="дубликат"):
        _load(_write(tmp_path, _dataset(questions)))


def test_unknown_document_is_rejected(tmp_path):
    questions = _dataset()["questions"]
    questions[0]["expected_documents"] = ["missing"]

    with pytest.raises(DatasetError, match="отсутствует среди indexed"):
        _load(_write(tmp_path, _dataset(questions)))


def test_coverage_requires_two_questions_per_type(tmp_path):
    documents = (
        ["m1", "m2", "m3", "m1", "m2", "m3", "m1", "m2"]
        + ["g1", "g2", "g3", "g1", "g2", "g3", "g1"]
        + ["b1", "s1", "s2", "a1", "a2"]
    )
    questions = [
        _question(f"g{index:02d}", "grounded", [document])
        for index, document in enumerate(documents)
    ]
    questions += [_question(f"u{index:02d}", "ungrounded", []) for index in range(20)]

    with pytest.raises(DatasetError, match="material_type book"):
        _load(_write(tmp_path, _dataset(questions)))


def test_document_coverage_is_enforced(tmp_path):
    # 6 из 12 документов = 50% < 60%, но каждый тип покрыт минимум двумя вопросами.
    covered = ["m1", "g1", "b1", "s1", "a1", "a2"]
    questions = [
        _question(f"g{index:02d}", "grounded", [covered[index % len(covered)]])
        for index in range(20)
    ]
    questions += [_question(f"u{index:02d}", "ungrounded", []) for index in range(20)]

    with pytest.raises(DatasetError, match="покрытие документов"):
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


def test_load_without_corpus_skips_index_checks(tmp_path):
    data = _dataset(corpus_content_hash="deadbeef")
    data["questions"][0]["expected_documents"] = ["missing-doc"]

    dataset = load_dataset(_write(tmp_path, data))

    assert dataset.corpus_content_hash == "deadbeef"
    assert len(dataset.questions) == 40


def test_load_with_only_indexed_is_rejected(tmp_path):
    with pytest.raises(DatasetError, match="одновременно indexed и corpus_hash"):
        load_dataset(_write(tmp_path, _dataset()), indexed=INDEXED)


def _candidates(count: int = 60) -> dict:
    return {
        "version": 1,
        "candidates": [
            {"id": f"c{index:02d}", "question": f"Кандидат {index}?"} for index in range(count)
        ],
    }


def _write_candidates(tmp_path, data) -> Path:
    path = tmp_path / "candidates.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def test_candidates_pool_is_valid(tmp_path):
    candidates = load_candidates(_write_candidates(tmp_path, _candidates()))

    assert len(candidates) == 60


def test_candidates_pool_requires_sixty(tmp_path):
    with pytest.raises(DatasetError, match="минимум 60"):
        load_candidates(_write_candidates(tmp_path, _candidates(59)))


def test_candidates_duplicate_id_is_rejected(tmp_path):
    data = _candidates()
    data["candidates"][1]["id"] = "c00"

    with pytest.raises(DatasetError, match="дубликат id кандидата"):
        load_candidates(_write_candidates(tmp_path, data))
