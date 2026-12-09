"""Валидация multi-turn датасета: 5 диалогов по 3 реплики."""

from pathlib import Path

import pytest
import yaml
from eval.dataset import DatasetError
from eval.multi_turn import load_multi_turn

INDEXED = {"m1": "methodical", "g1": "gost"}


def _dialogue(index: int) -> dict:
    return {
        "id": f"mt{index:02d}",
        "expected_documents": ["m1"],
        "criterion": "Последний ответ учитывает контекст",
        "turns": ["Вопрос 1?", "А уточнение?", "Теперь про другое?"],
    }


def _data(count: int = 5) -> dict:
    return {"version": 1, "dialogues": [_dialogue(index) for index in range(1, count + 1)]}


def _write(tmp_path, data) -> Path:
    path = tmp_path / "multi_turn.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def _load(path):
    return load_multi_turn(path, indexed=INDEXED)


def test_valid_multi_turn_loads(tmp_path):
    dialogues = _load(_write(tmp_path, _data()))

    assert len(dialogues) == 5
    assert dialogues[0].turns[0] == "Вопрос 1?"


def test_count_is_enforced(tmp_path):
    with pytest.raises(DatasetError, match="нужно 5 диалогов"):
        _load(_write(tmp_path, _data(4)))


def test_turn_count_is_enforced(tmp_path):
    data = _data()
    data["dialogues"][0]["turns"] = ["один", "два"]

    with pytest.raises(DatasetError, match="нужно 3 реплики"):
        _load(_write(tmp_path, data))


def test_duplicate_id_is_rejected(tmp_path):
    data = _data()
    data["dialogues"][1]["id"] = "mt01"

    with pytest.raises(DatasetError, match="дубликат id диалога"):
        _load(_write(tmp_path, data))


def test_unknown_document_is_rejected(tmp_path):
    data = _data()
    data["dialogues"][0]["expected_documents"] = ["missing"]

    with pytest.raises(DatasetError, match="отсутствует среди indexed"):
        _load(_write(tmp_path, data))


def test_documents_are_not_checked_without_corpus(tmp_path):
    data = _data()
    data["dialogues"][0]["expected_documents"] = ["missing"]

    dialogues = load_multi_turn(_write(tmp_path, data))

    assert len(dialogues) == 5
    assert dialogues[0].expected_documents == ("missing",)


def test_empty_criterion_is_rejected(tmp_path):
    data = _data()
    data["dialogues"][0]["criterion"] = " "

    with pytest.raises(DatasetError, match="criterion"):
        _load(_write(tmp_path, data))
