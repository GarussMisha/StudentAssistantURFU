"""Чтение и валидация манифеста корпуса `data/kb/manifest.yaml`.

Структура плоская: `version: 1` и список `documents` с обязательными полями
`file` и `material_type` и необязательным `title`. Любая ошибка —
`ManifestError` (CLI переводит её в код 2).
Ссылки: docs/research/04-knowledge-base.md FR-1.
"""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

DOC_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_NUMERIC_PREFIX_RE = re.compile(r"^\d+_")
MANIFEST_VERSION = 1


class ManifestError(Exception):
    """Невалидный или отсутствующий манифест (код возврата 2)."""


class MaterialType(str):
    """Допустимые типы материала (enum из FR-1)."""

    GOST = "gost"
    STANDARD = "standard"
    BOOK = "book"
    ARTICLE = "article"
    METHODICAL = "methodical"
    OTHER = "other"

    @classmethod
    def values(cls) -> tuple[str, ...]:
        return (cls.GOST, cls.STANDARD, cls.BOOK, cls.ARTICLE, cls.METHODICAL, cls.OTHER)


class ManifestDocument(BaseModel):
    """Одна запись манифеста."""

    model_config = ConfigDict(extra="forbid")

    file: str = Field(min_length=1)
    material_type: str
    title: str | None = Field(default=None, min_length=1)

    @field_validator("material_type")
    @classmethod
    def _validate_material_type(cls, value: str) -> str:
        if value not in MaterialType.values():
            allowed = ", ".join(MaterialType.values())
            raise ValueError(f"недопустимый material_type {value!r}; ожидается: {allowed}")
        return value

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("title не может быть пустым")
        return stripped


class Manifest(BaseModel):
    """Документ манифеста целиком."""

    model_config = ConfigDict(extra="forbid")

    version: int
    documents: list[ManifestDocument]

    @field_validator("version")
    @classmethod
    def _validate_version(cls, value: int) -> int:
        if value != MANIFEST_VERSION:
            raise ValueError(f"поддерживается version: {MANIFEST_VERSION}, получено {value}")
        return value


def doc_key_for(file_name: str) -> str:
    """`doc_key` — имя файла без расширения."""
    return Path(file_name).stem


def default_title(file_name: str) -> str:
    """Заголовок по умолчанию: имя файла без расширения и префикса `NN_`."""
    stem = _NUMERIC_PREFIX_RE.sub("", doc_key_for(file_name))
    return stem or doc_key_for(file_name)


def _validate_structure(
    document: ManifestDocument, seen_files: dict[str, str], seen_keys: dict[str, str]
) -> None:
    file_name = document.file
    if "/" in file_name or "\\" in file_name or Path(file_name).name != file_name:
        raise ManifestError(f"недопустимый file {file_name!r}: подпапки в raw/ не поддерживаются")
    doc_key = doc_key_for(file_name)
    if not DOC_KEY_RE.fullmatch(doc_key):
        raise ManifestError(
            f"недопустимый doc_key {doc_key!r}: разрешены только [A-Za-z0-9_-] "
            "(кириллица, пробелы и прочие символы запрещены)"
        )
    if file_name in seen_files:
        raise ManifestError(
            f"дубликат file {file_name!r} в манифесте (также указан у {seen_files[file_name]!r})"
        )
    if doc_key in seen_keys:
        raise ManifestError(
            f"дубликат doc_key {doc_key!r} в манифесте "
            f"(файлы {seen_keys[doc_key]!r} и {file_name!r})"
        )
    seen_files[file_name] = doc_key
    seen_keys[doc_key] = file_name


def parse_manifest(data: Any) -> Manifest:
    """Разобрать и проверить уже загруженный YAML-документ."""
    if data is None:
        raise ManifestError("корпус пуст: манифест не содержит данных")
    if not isinstance(data, dict):
        raise ManifestError("невалидный манифест: ожидается объект с version и documents")
    try:
        manifest = Manifest.model_validate(data)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise ManifestError(f"невалидный манифест: {details}") from exc

    if not manifest.documents:
        raise ManifestError("корпус пуст: список documents пуст")

    seen_files: dict[str, str] = {}
    seen_keys: dict[str, str] = {}
    for document in manifest.documents:
        _validate_structure(document, seen_files, seen_keys)
    return manifest


def load_manifest(path: Path) -> Manifest:
    """Прочитать манифест с диска и провалидировать его."""
    if not path.is_file():
        raise ManifestError(f"корпус пуст: манифест {path} не найден")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ManifestError(f"невалидный YAML в {path}: {exc}") from exc
    return parse_manifest(raw)


def iter_documents(manifest: Manifest) -> Iterator[tuple[str, str, str, str | None]]:
    """Итератор `(doc_key, file, material_type, title)` в порядке манифеста."""
    for document in manifest.documents:
        yield doc_key_for(document.file), document.file, document.material_type, document.title
