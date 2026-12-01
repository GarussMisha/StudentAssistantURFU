"""Предварительный проход: дубли определяются до обработки, порядок не влияет."""

from pathlib import Path

from app.rag.manifest import parse_manifest
from app.rag.prepass import run_prepass


def _manifest(*files: str):
    return parse_manifest(
        {
            "version": 1,
            "documents": [
                {"file": file_name, "material_type": "book"} for file_name in files
            ],
        }
    )


def test_duplicate_winner_is_alphabetically_smallest(tmp_path: Path):
    (tmp_path / "zzz.md").write_text("одинаковый текст", encoding="utf-8")
    (tmp_path / "aaa.md").write_text("одинаковый текст", encoding="utf-8")

    result = run_prepass(_manifest("zzz.md", "aaa.md"), tmp_path)

    assert result.entries["zzz"].duplicate_of == "aaa"
    assert result.entries["aaa"].duplicate_of is None
    assert result.duplicates == {"zzz": "aaa"}


def test_missing_source_is_marked_without_hash(tmp_path: Path):
    result = run_prepass(_manifest("missing.md"), tmp_path)

    entry = result.entries["missing"]
    assert entry.source_sha256 is None
    assert entry.error == "файл не найден"


def test_source_hash_is_computed(tmp_path: Path):
    from app.rag.ids import source_sha256

    payload = b"payload"
    (tmp_path / "doc.md").write_bytes(payload)

    result = run_prepass(_manifest("doc.md"), tmp_path)

    assert result.entries["doc"].source_sha256 == source_sha256(payload)
