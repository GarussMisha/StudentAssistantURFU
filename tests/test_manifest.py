"""Манифест корпуса: валидный разбор и все ветки ошибок."""

import pytest
from app.rag.manifest import (
    ManifestError,
    default_title,
    doc_key_for,
    load_manifest,
    parse_manifest,
)

VALID = {
    "version": 1,
    "documents": [
        {"file": "01_scrum.md", "material_type": "book"},
        {"file": "02_gost.docx", "material_type": "gost"},
    ],
}


def test_valid_manifest():
    manifest = parse_manifest(VALID)

    assert manifest.version == 1
    assert [document.file for document in manifest.documents] == [
        "01_scrum.md",
        "02_gost.docx",
    ]
    assert doc_key_for("01_scrum.md") == "01_scrum"
    assert default_title("01_scrum.md") == "scrum"
    assert default_title("scrum.md") == "scrum"


@pytest.mark.parametrize(
    "mutator",
    [
        lambda data: data["documents"][0].update(typo="x"),
        lambda data: data["documents"][0].pop("file"),
        lambda data: data.update(version=2),
        lambda data: data["documents"][0].update(material_type="article_v2"),
        lambda data: data.update(documents=[]),
        lambda data: data["documents"].append(
            {"file": "01_scrum.md", "material_type": "other"}
        ),
        lambda data: data["documents"].append(
            {"file": "01_scrum.pdf", "material_type": "other"}
        ),
        lambda data: data["documents"].append(
            {"file": "документ.md", "material_type": "other"}
        ),
        lambda data: data["documents"][0].update(file="nested/01_scrum.md"),
        lambda data: data.update(documents="not-a-list"),
    ],
)
def test_invalid_manifest_raises(mutator):
    import copy

    data = copy.deepcopy(VALID)
    mutator(data)

    with pytest.raises(ManifestError):
        parse_manifest(data)


def test_missing_or_empty_manifest_file(tmp_path):
    with pytest.raises(ManifestError, match="корпус пуст"):
        load_manifest(tmp_path / "manifest.yaml")

    manifest_file = tmp_path / "manifest.yaml"
    manifest_file.write_text("version: 1\ndocuments: []\n", encoding="utf-8")
    with pytest.raises(ManifestError, match="корпус пуст"):
        load_manifest(manifest_file)


def test_manifest_from_disk(tmp_path):
    manifest_file = tmp_path / "manifest.yaml"
    manifest_file.write_text(
        "version: 1\ndocuments:\n  - file: doc.md\n    material_type: book\n",
        encoding="utf-8",
    )

    manifest = load_manifest(manifest_file)

    assert manifest.documents[0].file == "doc.md"
