"""Предварительный проход по манифесту.

Файлы читаются по одному: считается `source_sha256`, документы с одинаковым
хешем группируются, победитель дубля — алфавитно меньший `doc_key`
(04 FR-9, D3). Проход выполняется до любых записей.
"""

from dataclasses import dataclass, field
from pathlib import Path

from app.rag.ids import source_sha256
from app.rag.manifest import Manifest, iter_documents


@dataclass(frozen=True)
class PrepassEntry:
    """Результат предварительного чтения одного документа."""

    doc_key: str
    file: str
    material_type: str
    source_sha256: str | None
    source_mtime: float | None
    error: str | None = None
    duplicate_of: str | None = None


@dataclass
class PrepassResult:
    """Итог предварительного прохода."""

    entries: dict[str, PrepassEntry] = field(default_factory=dict)

    def get(self, doc_key: str) -> PrepassEntry | None:
        return self.entries.get(doc_key)

    @property
    def duplicates(self) -> dict[str, str]:
        """`doc_key`-проигравший → `doc_key`-победитель."""
        return {
            key: entry.duplicate_of
            for key, entry in self.entries.items()
            if entry.duplicate_of
        }


def run_prepass(manifest: Manifest, raw_dir: Path) -> PrepassResult:
    """Прочитать файлы манифеста и назначить победителей дублей."""
    raw_entries: dict[str, PrepassEntry] = {}
    for doc_key, file_name, material_type in iter_documents(manifest):
        path = raw_dir / file_name
        if not path.is_file():
            raw_entries[doc_key] = PrepassEntry(
                doc_key=doc_key,
                file=file_name,
                material_type=material_type,
                source_sha256=None,
                source_mtime=None,
                error="файл не найден",
            )
            continue
        data = path.read_bytes()
        raw_entries[doc_key] = PrepassEntry(
            doc_key=doc_key,
            file=file_name,
            material_type=material_type,
            source_sha256=source_sha256(data),
            source_mtime=path.stat().st_mtime,
        )

    by_hash: dict[str, list[str]] = {}
    for doc_key, entry in raw_entries.items():
        if entry.source_sha256:
            by_hash.setdefault(entry.source_sha256, []).append(doc_key)

    winners = {
        digest: min(doc_keys, key=str)
        for digest, doc_keys in by_hash.items()
        if len(doc_keys) > 1
    }
    for digest, doc_keys in by_hash.items():
        winner = winners.get(digest)
        if winner is None:
            continue
        for doc_key in doc_keys:
            if doc_key == winner:
                continue
            entry = raw_entries[doc_key]
            raw_entries[doc_key] = PrepassEntry(
                doc_key=entry.doc_key,
                file=entry.file,
                material_type=entry.material_type,
                source_sha256=entry.source_sha256,
                source_mtime=entry.source_mtime,
                error=entry.error,
                duplicate_of=winner,
            )

    return PrepassResult(entries=raw_entries)
