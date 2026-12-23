"""Оркестратор индексации корпуса.

Решение по документу (skip/update/retry/full), порядок записи
(эмбеддинги → удаление → upsert → одна транзакция PostgreSQL), дубликаты,
удаление и уборка сирот, `--verify`, хеш корпуса и приватные логи.
Ссылки: docs/research/04 FR-9, FR-10, D9, D10.

Модуль не знает про argparse: CLI (`scripts/ingest.py`) вызывает `run()` и
переводит исключения в коды возврата.
"""

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import structlog
from qdrant_client.http import models as qmodels
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import INTERMEDIATE_STATUSES, KbChunk, KbDocument
from app.db.session import get_sessionmaker
from app.rag import ids
from app.rag.chunking import Chunk, chunk_document, extract_first_h1
from app.rag.convert import ConversionError, convert_document
from app.rag.embeddings import EmbeddingClient, EmbeddingError
from app.rag.manifest import Manifest, default_title, iter_documents, load_manifest
from app.rag.payload import build_payload, embedding_input
from app.rag.prepass import PrepassResult, run_prepass
from app.rag.qdrant import (
    DENSE_VECTOR,
    SPARSE_VECTOR,
    DimensionMismatchError,
    QdrantIndex,
)
from app.rag.sparse import FastEmbedSparseEmbedder, SparseEmbedder, SparseEmbeddingError

logger = structlog.get_logger(__name__)


class IngestConfigError(Exception):
    """Ошибка конфигурации/запуска (CLI переводит в код 2)."""


class Action(StrEnum):
    """Действие по документу."""

    FULL = "full"
    SKIP = "skip"
    CONVERT = "convert"
    UPDATE_HASHES = "update_hashes"
    DUPLICATE = "duplicate"
    REMOVE = "remove"


@dataclass(frozen=True)
class DocumentState:
    """Снимок строки `kb_documents`, нужный для решения."""

    status: str
    source_sha256: str | None = None
    content_sha256: str | None = None
    file: str = ""
    material_type: str = ""
    title: str = ""


def decide_action(
    state: DocumentState | None,
    *,
    force: bool = False,
    md_exists: bool = False,
    source_sha256: str | None = None,
    md_content_sha256: str | None = None,
    duplicate_of: str | None = None,
    metadata_changed: bool = False,
) -> Action:
    """Детерминированное решение по документу (04 FR-9)."""
    if duplicate_of:
        return Action.DUPLICATE
    if state is None or force:
        return Action.FULL
    if state.status == "removed":
        return Action.FULL
    if state.status == "failed":
        return Action.FULL
    if state.status in INTERMEDIATE_STATUSES:
        return Action.FULL
    if state.status != "indexed":
        return Action.FULL
    if not md_exists or source_sha256 is None:
        return Action.FULL
    if state.source_sha256 != source_sha256:
        return Action.CONVERT
    if md_content_sha256 is not None and md_content_sha256 != state.content_sha256:
        return Action.FULL
    if metadata_changed:
        return Action.FULL
    if md_content_sha256 is not None and md_content_sha256 == state.content_sha256:
        return Action.UPDATE_HASHES
    return Action.SKIP


class Embedder(Protocol):
    """Минимум, нужный оркестратору от клиента эмбеддингов."""

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


@dataclass
class DocumentResult:
    """Строка отчёта по документу."""

    doc_key: str
    status: str
    chunks: int = 0
    duration_ms: float = 0.0
    reason: str | None = None


@dataclass
class IngestReport:
    """Итог прогона."""

    results: list[DocumentResult] = field(default_factory=list)
    corpus_content_hash: str | None = None
    discrepancies: list[str] = field(default_factory=list)
    dry_run: bool = False

    @property
    def has_failed(self) -> bool:
        return any(result.status == "failed" for result in self.results)


def _hex(value: bytes | None) -> str | None:
    return value.hex() if value else None


def _bytes(value: str | None) -> bytes | None:
    return bytes.fromhex(value) if value else None


def _title(value: str) -> str:
    return value[:300]


def resolve_title(manifest_title: str | None, markdown: str, file: str) -> str:
    """Заголовок документа: из манифеста, иначе первый H1, иначе имя файла."""
    return _title(manifest_title or extract_first_h1(markdown) or default_title(file))


class KbIngestService:
    """Оркестратор индексации; зависимости внедряются в тестах."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        index: QdrantIndex | None = None,
        embedder: Embedder | None = None,
        sparse_embedder: SparseEmbedder | None = None,
        kb_dir: Path | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory or get_sessionmaker()
        self.index = index or QdrantIndex()
        self.embedder = embedder or EmbeddingClient()
        self.sparse_embedder = sparse_embedder
        self.kb_dir = kb_dir or Path(self.settings.KB_DATA_DIR)
        self.raw_dir = self.kb_dir / "raw"
        self.md_dir = self.kb_dir / "md"
        self.manifest_path = self.kb_dir / "manifest.yaml"

    # ==== Публичный API ====

    async def run(
        self,
        *,
        doc_key: str | None = None,
        force: bool = False,
        dry_run: bool = False,
        verify: bool = False,
        recreate_collection: bool = False,
    ) -> IngestReport:
        """Полный/частичный прогон, `--dry-run` или `--verify`."""
        if dry_run and recreate_collection:
            raise IngestConfigError("--dry-run несовместим с --recreate-collection")
        if recreate_collection and doc_key is not None:
            raise IngestConfigError("--recreate-collection требует полный прогон без --doc")
        if verify and (doc_key is not None or force or dry_run or recreate_collection):
            raise IngestConfigError(
                "--verify несовместим с --doc, --force, --dry-run и --recreate-collection"
            )
        if verify:
            return await self.verify()

        manifest = load_manifest(self.manifest_path)
        documents = list(iter_documents(manifest))
        keys = {key for key, _file, _material, _doc_title in documents}
        if doc_key is not None and doc_key not in keys:
            raise IngestConfigError(f"документ {doc_key!r} отсутствует в манифесте")

        prepass = run_prepass(manifest, self.raw_dir)
        warnings_for_extra_files(manifest, self.raw_dir)

        if recreate_collection:
            await self.index.recreate_collection()
            force = True

        if not dry_run:
            self.md_dir.mkdir(parents=True, exist_ok=True)

        report = IngestReport(dry_run=dry_run)
        selected = [
            (key, file, material, title)
            for key, file, material, title in documents
            if doc_key is None or key == doc_key
        ]

        if dry_run:
            report.results = await self._dry_run(selected, prepass)
        else:
            for key, file, material, title in selected:
                report.results.append(
                    await self._process_document(
                        doc_key=key,
                        file=file,
                        material_type=material,
                        manifest_title=title,
                        prepass=prepass,
                        force=force,
                    )
                )
            if doc_key is None:
                removed = await self._cleanup(keys)
                report.results.extend(removed)

        report.corpus_content_hash = await self._corpus_content_hash()
        return report

    async def verify(self) -> IngestReport:
        """Сверка PostgreSQL ↔ Qdrant ↔ `md/` без изменений."""
        report = IngestReport()
        indexed: set[str] = set()

        async with self.session_factory() as session:
            rows = (await session.execute(select(KbDocument))).scalars().all()
            for row in rows:
                if row.status == "indexed":
                    indexed.add(row.doc_key)
                    chunks = await session.scalar(
                        select(func.count())
                        .select_from(KbChunk)
                        .where(KbChunk.document_id == row.id)
                    )
                    in_index = await self.index.count_doc(row.doc_key)
                    if int(chunks or 0) != in_index:
                        report.discrepancies.append(
                            f"{row.doc_key}: PostgreSQL {chunks} чанков, Qdrant {in_index} точек"
                        )
                    if not (self.md_dir / f"{row.doc_key}.md").is_file():
                        report.discrepancies.append(
                            f"{row.doc_key}: отсутствует md/{row.doc_key}.md"
                        )

        orphans = await self.index.scroll_doc_keys() - indexed
        for orphan in sorted(orphans):
            report.discrepancies.append(f"{orphan}: точки в Qdrant без indexed-документа")
        return report

    # ==== Обработка документа ====

    async def _dry_run(
        self, selected: list[tuple[str, str, str, str | None]], prepass: PrepassResult
    ) -> list[DocumentResult]:
        results: list[DocumentResult] = []
        for key, file, _material, manifest_title in selected:
            started = time.perf_counter()
            duplicate = prepass.duplicates.get(key)
            if duplicate:
                results.append(
                    DocumentResult(
                        doc_key=key,
                        status="failed",
                        reason=f"дубликат файла {duplicate}",
                    )
                )
                continue
            try:
                converted = await convert_document(self.raw_dir / file)
                title = resolve_title(manifest_title, converted.markdown, file)
                chunks = chunk_document(converted.markdown, doc_key=key, title=title)
                results.append(
                    DocumentResult(
                        doc_key=key,
                        status="dry-run",
                        chunks=len(chunks),
                        duration_ms=_ms(started),
                    )
                )
            except ConversionError as exc:
                results.append(
                    DocumentResult(
                        doc_key=key,
                        status="failed",
                        duration_ms=_ms(started),
                        reason=str(exc),
                    )
                )
        return results

    async def _process_document(
        self,
        *,
        doc_key: str,
        file: str,
        material_type: str,
        manifest_title: str | None,
        prepass: PrepassResult,
        force: bool,
    ) -> DocumentResult:
        started = time.perf_counter()
        entry = prepass.get(doc_key)
        state = await self._load_state(doc_key)
        md_path = self.md_dir / f"{doc_key}.md"
        md_exists = md_path.is_file()
        md_text: str | None = None
        if md_exists:
            try:
                md_text = await asyncio.to_thread(md_path.read_text, encoding="utf-8")
            except OSError:
                md_exists = False
        md_content_sha256 = ids.content_sha256(md_text) if md_text is not None else None
        expected_title = resolve_title(manifest_title, md_text or "", file)
        metadata_changed = bool(
            state is not None
            and state.status == "indexed"
            and (
                state.file != file
                or state.material_type != material_type
                or state.title != expected_title
            )
        )
        action = decide_action(
            state,
            force=force,
            md_exists=md_exists,
            source_sha256=entry.source_sha256 if entry else None,
            md_content_sha256=md_content_sha256,
            duplicate_of=entry.duplicate_of if entry else None,
            metadata_changed=metadata_changed,
        )
        had_indexed = state is not None and state.status == "indexed"

        if action in (Action.SKIP, Action.UPDATE_HASHES):
            return self._finish(doc_key, "skipped", state=state, started=started)

        if action is Action.DUPLICATE:
            primary = entry.duplicate_of if entry else ""
            await self._ensure_row(
                doc_key=doc_key,
                file=file,
                material_type=material_type,
                source_sha256=entry.source_sha256 if entry else None,
                source_mtime=entry.source_mtime if entry else None,
            )
            reason = f"дубликат файла {primary}"
            await self._mark_failed(doc_key, reason, remove_old=True)
            return self._finish(doc_key, "failed", reason=reason, started=started)

        await self._ensure_row(
            doc_key=doc_key,
            file=file,
            material_type=material_type,
            source_sha256=entry.source_sha256 if entry else None,
            source_mtime=entry.source_mtime if entry else None,
        )
        await self._set_status(doc_key, "converting")

        try:
            converted = await convert_document(self.raw_dir / file)
        except ConversionError as exc:
            await self._mark_failed(doc_key, str(exc), remove_old=had_indexed)
            return self._finish(doc_key, "failed", reason=str(exc), started=started)

        title = resolve_title(manifest_title, converted.markdown, file)
        await self._update_hashes(
            doc_key,
            title=title,
            source_sha256=entry.source_sha256 if entry else None,
            source_mtime=entry.source_mtime if entry else None,
            md_path=str(self.md_dir / f"{doc_key}.md"),
        )

        if action is Action.CONVERT:
            if state and state.content_sha256 == converted.content_sha256:
                metadata_same = bool(
                    state.file == file
                    and state.material_type == material_type
                    and state.title == title
                )
                if metadata_same:
                    self._write_markdown(doc_key, converted.markdown)
                    await self._restore_indexed(doc_key)
                    return self._finish(doc_key, "skipped", state=state, started=started)
            action = Action.FULL

        return await self._reindex(
            doc_key=doc_key,
            material_type=material_type,
            source_file=file,
            title=title,
            markdown=converted.markdown,
            content_sha256=converted.content_sha256,
            state=state,
            started=started,
        )

    async def _reindex(
        self,
        *,
        doc_key: str,
        material_type: str,
        source_file: str,
        title: str,
        markdown: str,
        content_sha256: str,
        state: DocumentState | None,
        started: float,
    ) -> DocumentResult:
        await self._set_status(doc_key, "chunking")
        chunks = chunk_document(markdown, doc_key=doc_key, title=title)
        if not chunks:
            reason = "документ не содержит текста для индексации"
            await self._mark_failed(
                doc_key,
                reason,
                remove_old=state is not None and state.status == "indexed",
            )
            return self._finish(doc_key, "failed", reason=reason, started=started)

        await self._set_status(doc_key, "embedding")
        texts = [embedding_input(chunk.heading_path, chunk.text) for chunk in chunks]
        try:
            vectors = await self.embedder.embed_documents(texts)
        except EmbeddingError as exc:
            reason = str(exc)
            await self._mark_failed(
                doc_key,
                reason,
                remove_old=state is not None and state.status == "indexed",
            )
            return self._finish(doc_key, "failed", reason=reason, started=started)

        sparse_vectors: list[qmodels.SparseVector] = []
        if self.settings.HYBRID_ENABLED:
            try:
                sparse_vectors = await self._sparse().embed_documents(texts)
            except SparseEmbeddingError as exc:
                reason = str(exc)
                await self._mark_failed(
                    doc_key,
                    reason,
                    remove_old=state is not None and state.status == "indexed",
                )
                return self._finish(doc_key, "failed", reason=reason, started=started)

        remove_old = state is not None and state.status == "indexed"
        try:
            await self.index.ensure_collection(
                len(vectors[0]),
                sparse=self.settings.HYBRID_ENABLED,
            )
        except DimensionMismatchError as exc:
            await self._mark_failed_safe(doc_key, str(exc), remove_old=remove_old)
            raise
        except Exception as exc:
            reason = f"ошибка векторного индекса: {type(exc).__name__}"
            await self._mark_failed_safe(doc_key, reason, remove_old=remove_old)
            raise

        points: list[qmodels.PointStruct] = []
        for position, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
            vectors_for_point: dict[str, Any] = {DENSE_VECTOR: vector}
            if self.settings.HYBRID_ENABLED:
                vectors_for_point[SPARSE_VECTOR] = sparse_vectors[position]
            points.append(
                qmodels.PointStruct(
                    id=str(chunk.chunk_id),
                    vector=vectors_for_point,
                    payload=build_payload(
                        doc_key=doc_key,
                        document_title=title,
                        material_type=material_type,
                        heading_path=chunk.heading_path,
                        chunk_index=chunk.chunk_index,
                        text=chunk.text,
                        source_file=source_file,
                    ),
                )
            )

        self._write_markdown(doc_key, markdown)
        try:
            await self.index.delete_doc(doc_key)
            await self.index.upsert(points)
        except Exception as exc:
            reason = f"ошибка векторного индекса: {type(exc).__name__}"
            await self._mark_failed_safe(doc_key, reason, remove_old=remove_old)
            raise

        try:
            await self._commit_indexed(
                doc_key=doc_key,
                title=title,
                content_sha256=content_sha256,
                chunks=chunks,
            )
        except Exception as exc:  # noqa: BLE001 — статус ставится отдельной транзакцией
            reason = f"ошибка записи в PostgreSQL: {type(exc).__name__}"
            try:
                await self._set_status(doc_key, "failed", error=reason)
            except Exception:  # БД может быть недоступна
                logger.exception("failed_status_write_failed", doc_key=doc_key)
            return self._finish(doc_key, "failed", reason=reason, started=started)

        return self._finish(doc_key, "indexed", chunks=len(chunks), started=started)

    # ==== База данных ====

    async def _load_state(self, doc_key: str) -> DocumentState | None:
        async with self.session_factory() as session:
            row = await self._get_row(session, doc_key)
            if row is None:
                return None
            return DocumentState(
                status=row.status,
                source_sha256=_hex(row.source_sha256),
                content_sha256=_hex(row.content_sha256),
                file=row.file,
                material_type=row.material_type,
                title=row.title or "",
            )

    async def _ensure_row(
        self,
        *,
        doc_key: str,
        file: str,
        material_type: str,
        source_sha256: str | None,
        source_mtime: float | None,
    ) -> None:
        async with self.session_factory() as session:
            row = await self._get_row(session, doc_key)
            if row is None:
                row = KbDocument(
                    doc_key=doc_key,
                    file=file,
                    title=_title(default_title(file)),
                    material_type=material_type,
                    status="pending",
                    source_sha256=_bytes(source_sha256),
                    source_mtime=_mtime(source_mtime),
                )
                session.add(row)
            else:
                row.file = file
                row.material_type = material_type
                row.source_sha256 = _bytes(source_sha256)
                row.source_mtime = _mtime(source_mtime)
            await session.commit()

    async def _update_hashes(
        self,
        doc_key: str,
        *,
        title: str,
        source_sha256: str | None,
        source_mtime: float | None,
        md_path: str,
    ) -> None:
        async with self.session_factory() as session:
            row = await self._get_row(session, doc_key)
            if row is None:
                raise IngestConfigError(f"строка документа {doc_key} не создана")
            row.title = title
            row.source_sha256 = _bytes(source_sha256)
            row.source_mtime = _mtime(source_mtime)
            row.md_path = md_path
            await session.commit()

    async def _restore_indexed(self, doc_key: str) -> None:
        async with self.session_factory() as session:
            row = await self._get_row(session, doc_key)
            if row is not None and row.status != "indexed":
                row.status = "indexed"
                await session.commit()

    async def _set_status(self, doc_key: str, status: str, *, error: str | None = None) -> None:
        async with self.session_factory() as session:
            row = await self._get_row(session, doc_key)
            if row is None:
                raise IngestConfigError(f"строка документа {doc_key} не создана")
            row.status = status
            if error is not None:
                row.error_message = error
            await session.commit()

    async def _commit_indexed(
        self,
        *,
        doc_key: str,
        title: str,
        content_sha256: str,
        chunks: list[Chunk],
    ) -> None:
        async with self.session_factory() as session:
            try:
                row = await self._get_row(session, doc_key)
                if row is None:
                    raise IngestConfigError(f"строка документа {doc_key} не создана")
                await session.execute(delete(KbChunk).where(KbChunk.document_id == row.id))
                session.add_all(
                    [
                        KbChunk(
                            document_id=row.id,
                            chunk_id=chunk.chunk_id,
                            chunk_index=chunk.chunk_index,
                            heading_path=chunk.heading_path,
                            char_count=len(chunk.text),
                            text_sha256=_bytes(chunk.text_sha256),
                        )
                        for chunk in chunks
                    ]
                )
                row.title = title
                row.content_sha256 = _bytes(content_sha256)
                row.status = "indexed"
                row.chunks_count = len(chunks)
                row.indexed_at = datetime.now(UTC)
                row.removed_at = None
                row.error_message = None
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def _remove_artifacts(self, doc_key: str) -> None:
        try:
            await self.index.delete_doc(doc_key)
        finally:
            async with self.session_factory() as session:
                row = await self._get_row(session, doc_key)
                if row is not None:
                    await session.execute(delete(KbChunk).where(KbChunk.document_id == row.id))
                    row.chunks_count = 0
                    await session.commit()
            (self.md_dir / f"{doc_key}.md").unlink(missing_ok=True)

    async def _mark_failed(self, doc_key: str, reason: str, *, remove_old: bool) -> None:
        await self._set_status(doc_key, "failed", error=reason)
        if remove_old:
            try:
                await self._remove_artifacts(doc_key)
            except Exception:
                logger.exception("failed_artifact_cleanup_error", doc_key=doc_key)

    async def _mark_failed_safe(self, doc_key: str, reason: str, *, remove_old: bool) -> None:
        try:
            await self._mark_failed(doc_key, reason, remove_old=remove_old)
        except Exception:
            logger.exception("failed_status_write_failed", doc_key=doc_key)

    async def _cleanup(self, manifest_keys: set[str]) -> list[DocumentResult]:
        """Уборка после полного прогона: `removed`, чанки, md/, сироты Qdrant."""
        removed: list[DocumentResult] = []
        async with self.session_factory() as session:
            rows = (await session.execute(select(KbDocument))).scalars().all()
            indexed = {
                row.doc_key
                for row in rows
                if row.status == "indexed" and row.doc_key in manifest_keys
            }
            for row in rows:
                absent = row.doc_key not in manifest_keys and row.status != "removed"
                if row.status != "indexed" or absent:
                    await session.execute(delete(KbChunk).where(KbChunk.document_id == row.id))
                    row.chunks_count = 0
                if absent:
                    row.status = "removed"
                    row.removed_at = datetime.now(UTC)
                    row.error_message = None
                    removed.append(DocumentResult(doc_key=row.doc_key, status="removed"))
            await session.commit()

        if self.md_dir.is_dir():
            for path in self.md_dir.glob("*.md"):
                if path.stem not in manifest_keys:
                    logger.warning("md_orphan_removed", doc_key=path.stem)
                    path.unlink(missing_ok=True)

        for result in removed:
            await self.index.delete_doc(result.doc_key)
        for key in sorted(await self.index.scroll_doc_keys() - indexed):
            logger.warning("qdrant_orphan_removed", doc_key=key)
            await self.index.delete_doc(key)
        return removed

    async def _corpus_content_hash(self) -> str | None:
        async with self.session_factory() as session:
            rows = (
                await session.execute(
                    select(KbDocument.doc_key, KbDocument.content_sha256).where(
                        KbDocument.status == "indexed"
                    )
                )
            ).all()
        items = [(doc_key, _hex(content) or "") for doc_key, content in rows if content is not None]
        return ids.corpus_content_hash(items)

    # ==== Вспомогательное ====

    def _sparse(self) -> SparseEmbedder:
        if self.sparse_embedder is None:
            self.sparse_embedder = FastEmbedSparseEmbedder(self.settings)
        return self.sparse_embedder

    def _write_markdown(self, doc_key: str, markdown: str) -> None:
        self.md_dir.mkdir(parents=True, exist_ok=True)
        (self.md_dir / f"{doc_key}.md").write_text(markdown, encoding="utf-8", newline="\n")

    async def _get_row(self, session: AsyncSession, doc_key: str) -> KbDocument | None:
        return await session.scalar(select(KbDocument).where(KbDocument.doc_key == doc_key))

    def _finish(
        self,
        doc_key: str,
        status: str,
        *,
        started: float,
        chunks: int = 0,
        reason: str | None = None,
        state: DocumentState | None = None,
    ) -> DocumentResult:
        if status == "skipped" and state is not None:
            chunks = 0
        duration = _ms(started)
        log_payload: dict[str, Any] = {
            "doc_key": doc_key,
            "status": status,
            "chunks": chunks,
            "duration_ms": duration,
        }
        if reason:
            log_payload["reason"] = reason
        logger.info("document_processed", **log_payload)
        return DocumentResult(
            doc_key=doc_key,
            status=status,
            chunks=chunks,
            duration_ms=duration,
            reason=reason,
        )


def warnings_for_extra_files(manifest: Manifest, raw_dir: Path) -> None:
    """Файлы `raw/`, которых нет в манифесте, только логируются.

    Dot-файлы (плейсхолдеры каталогов, например `.gitkeep`) лишними не
    считаются и в лог не попадают.
    """
    known = {file_name for _key, file_name, _material, _doc_title in iter_documents(manifest)}
    if not raw_dir.is_dir():
        return
    for path in raw_dir.iterdir():
        if path.is_file() and not path.name.startswith(".") and path.name not in known:
            logger.warning("raw_file_not_in_manifest", file=path.name)


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def _mtime(value: float | None) -> datetime | None:
    return datetime.fromtimestamp(value, tz=UTC) if value is not None else None
