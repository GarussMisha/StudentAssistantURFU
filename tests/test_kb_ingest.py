"""Интеграционные сценарии оркестратора: PG + Qdrant (skip без TEST_*)."""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import yaml
from app.db.base import Base
from app.db.models import KbChunk, KbDocument
from app.db.session import normalize_database_url
from app.rag.manifest import Manifest, ManifestDocument
from app.rag.qdrant import DENSE_VECTOR, SPARSE_VECTOR, QdrantIndex
from app.rag.sparse import SparseEmbeddingError
from app.services.kb_ingest import KbIngestService, resolve_title, warnings_for_extra_files
from qdrant_client.http import models as qmodels
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_QDRANT_URL = os.environ.get("TEST_QDRANT_URL")
requires_services = pytest.mark.requires_services

COLLECTION = "test_ingest_chunks"

LONG_TEXT = (
    "# Документ\n\n"
    "Это достаточно длинный абзац корпуса для проверки индексации. "
    "Он содержит больше двухсот символов, поэтому не считается сканом. "
    "УНИКАЛЬНЫЙ_ФРАГМЕНТ_ТЕКСТА_12345 присутствует только в этом документе.\n\n"
    "## Раздел\n\n"
    "Второй абзац с дополнительным содержимым для чанкинга и проверки "
    "стабильности идентификаторов между прогонами.\n"
)


LONG_TEXT_B = LONG_TEXT.replace("УНИКАЛЬНЫЙ_ФРАГМЕНТ_ТЕКСТА_12345", "ВТОРОЙ_ФРАГМЕНТ_ТЕКСТА_67890")


class FakeEmbedder:
    """Детерминированные векторы и журнал вызовов."""

    def __init__(self, dimension: int = 3) -> None:
        self.dimension = dimension
        self.calls = 0
        self.texts: list[str] = []
        self.error: Exception | None = None

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        self.texts.extend(texts)
        return [[0.1, 0.2, 0.3][: self.dimension] for _ in texts]


class FakeSparseEmbedder:
    """Детерминированные sparse-векторы и журнал вызовов."""

    def __init__(self) -> None:
        self.calls = 0
        self.texts: list[str] = []
        self.error: Exception | None = None

    async def embed_documents(self, texts):
        self.calls += 1
        if self.error is not None:
            raise self.error
        self.texts.extend(texts)
        return [qmodels.SparseVector(indices=[1, 2], values=[1.0, 1.0]) for _ in texts]

    async def embed_query(self, text):
        return qmodels.SparseVector(indices=[1], values=[1.0])


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(normalize_database_url(TEST_DATABASE_URL or ""))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def index() -> AsyncIterator[QdrantIndex]:
    instance = QdrantIndex(url=TEST_QDRANT_URL, collection=COLLECTION)
    await instance.recreate_collection()
    yield instance
    await instance.recreate_collection()
    await instance.close()


def make_kb(tmp_path: Path, documents: dict[str, str], order: list[str] | None = None) -> Path:
    kb = tmp_path / "kb"
    raw = kb / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    names = order or list(documents)
    manifest = {
        "version": 1,
        "documents": [{"file": name, "material_type": "book"} for name in names],
    }
    for name, text in documents.items():
        (raw / name).write_text(text, encoding="utf-8", newline="\n")
    (kb / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True), encoding="utf-8"
    )
    return kb


def service(kb: Path, factory, index: QdrantIndex, embedder: FakeEmbedder) -> KbIngestService:
    from app.core.config import get_settings

    settings = get_settings().model_copy(
        update={"KB_DATA_DIR": str(kb), "QDRANT_COLLECTION": COLLECTION}
    )
    return KbIngestService(
        settings=settings,
        session_factory=factory,
        index=index,
        embedder=embedder,
        sparse_embedder=FakeSparseEmbedder(),
        kb_dir=kb,
    )


async def get_document(factory, doc_key: str) -> KbDocument:
    async with factory() as session:
        row = await session.scalar(select(KbDocument).where(KbDocument.doc_key == doc_key))
        assert row is not None
        return row


async def count_chunks(factory, doc_key: str) -> int:
    async with factory() as session:
        row = await session.scalar(select(KbDocument).where(KbDocument.doc_key == doc_key))
        return int(
            await session.scalar(
                select(func.count()).select_from(KbChunk).where(KbChunk.document_id == row.id)
            )
            or 0
        )


def test_resolve_title_priority():
    markdown = "# H1 заголовок\n\nтекст раздела"
    # манифест побеждает первый H1
    assert resolve_title("Из манифеста", markdown, "file.pdf") == "Из манифеста"
    # без манифеста — первый H1
    assert resolve_title(None, markdown, "file.pdf") == "H1 заголовок"
    # без манифеста и H1 — имя файла без префикса NN_
    assert resolve_title(None, "текст без заголовка", "03_file.pdf") == "file"
    # пустая строка манифеста трактуется как «нет title»
    assert resolve_title("", markdown, "file.pdf") == "H1 заголовок"


def test_resolve_title_truncates_to_300():
    long_title = "я" * 400

    assert len(resolve_title(long_title, "текст", "file.pdf")) == 300


async def test_mark_failed_always_removes_artifacts():
    svc = object.__new__(KbIngestService)
    calls: list[tuple] = []

    async def set_status(doc_key, status, *, error=None):
        calls.append(("status", doc_key, status, error))

    async def remove_artifacts(doc_key):
        calls.append(("remove", doc_key))

    svc._set_status = set_status
    svc._remove_artifacts = remove_artifacts

    await svc._mark_failed("doc", "причина")

    assert calls == [
        ("status", "doc", "failed", "причина"),
        ("remove", "doc"),
    ]


def test_warnings_skip_dotfile_placeholder(tmp_path, caplog):
    import logging

    manifest = Manifest(
        version=1,
        documents=[ManifestDocument(file="01_gost.pdf", material_type="gost")],
    )
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / ".gitkeep").write_text("", encoding="utf-8")
    (raw / "extra.pdf").write_text("x", encoding="utf-8")

    with caplog.at_level(logging.INFO):
        warnings_for_extra_files(manifest, raw)

    messages = [record.getMessage() for record in caplog.records]
    # плейсхолдер .gitkeep лишним не считается и в лог не попадает
    assert not any(".gitkeep" in message for message in messages)
    # настоящий лишний файл по-прежнему логируется
    assert any(
        "raw_file_not_in_manifest" in message and "extra.pdf" in message for message in messages
    )


@requires_services
async def test_full_run_indexes_documents(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT, "b.md": LONG_TEXT_B})
    embedder = FakeEmbedder()

    report = await service(kb, session_factory, index, embedder).run()

    assert {result.status for result in report.results} == {"indexed"}
    row = await get_document(session_factory, "a")
    assert row.status == "indexed"
    assert row.chunks_count > 0
    assert await count_chunks(session_factory, "a") == row.chunks_count
    assert await index.count_doc("a") == row.chunks_count
    assert (kb / "md" / "a.md").is_file()
    assert report.corpus_content_hash


@requires_services
async def test_points_contain_dense_and_sparse_vectors(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()

    points, _offset = await index.client.scroll(
        collection_name=COLLECTION,
        limit=1,
        with_payload=False,
        with_vectors=True,
    )

    assert points
    vectors = points[0].vector
    assert set(vectors) == {DENSE_VECTOR, SPARSE_VECTOR}
    assert len(vectors[DENSE_VECTOR]) == 3
    assert len(vectors[SPARSE_VECTOR].indices) == 2


@requires_services
async def test_sparse_failure_marks_document_failed(tmp_path, session_factory, index):
    from app.core.config import get_settings

    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    sparse = FakeSparseEmbedder()
    sparse.error = SparseEmbeddingError("sparse-модель недоступна")
    settings = get_settings().model_copy(
        update={"KB_DATA_DIR": str(kb), "QDRANT_COLLECTION": COLLECTION}
    )
    ingest = KbIngestService(
        settings=settings,
        session_factory=session_factory,
        index=index,
        embedder=FakeEmbedder(),
        sparse_embedder=sparse,
        kb_dir=kb,
    )

    report = await ingest.run()

    assert report.results[0].status == "failed"
    assert (await get_document(session_factory, "a")).status == "failed"
    assert await index.count_doc("a") == 0


@requires_services
async def test_second_run_skips_without_embeddings(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    first = await service(kb, session_factory, index, FakeEmbedder()).run()

    second = FakeEmbedder()
    report = await service(kb, session_factory, index, second).run()

    assert report.results[0].status == "skipped"
    assert second.calls == 0
    assert report.corpus_content_hash == first.corpus_content_hash


@requires_services
async def test_source_change_with_same_content_updates_hashes_only(
    tmp_path, session_factory, index
):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    before = await get_document(session_factory, "a")

    (kb / "raw" / "a.md").write_text(LONG_TEXT + "\n\n\n\n", encoding="utf-8", newline="\n")
    embedder = FakeEmbedder()
    report = await service(kb, session_factory, index, embedder).run()

    after = await get_document(session_factory, "a")
    assert report.results[0].status == "skipped"
    assert embedder.calls == 0
    assert after.source_sha256 != before.source_sha256
    assert after.content_sha256 == before.content_sha256


@requires_services
async def test_failed_document_is_retried(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()

    async with session_factory() as session:
        row = await session.scalar(select(KbDocument).where(KbDocument.doc_key == "a"))
        row.status = "failed"
        row.error_message = "сбой"
        await session.commit()

    embedder = FakeEmbedder()
    report = await service(kb, session_factory, index, embedder).run()

    assert report.results[0].status == "indexed"
    assert (await get_document(session_factory, "a")).status == "indexed"


@requires_services
async def test_missing_markdown_triggers_reindex(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    (kb / "md" / "a.md").unlink()

    embedder = FakeEmbedder()
    report = await service(kb, session_factory, index, embedder).run()

    assert report.results[0].status == "indexed"
    assert embedder.calls == 1
    assert (kb / "md" / "a.md").is_file()


@requires_services
async def test_removed_document_is_cleaned_up(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT, "b.md": LONG_TEXT_B})
    await service(kb, session_factory, index, FakeEmbedder()).run()

    make_kb(tmp_path, {"a.md": LONG_TEXT})
    report = await service(kb, session_factory, index, FakeEmbedder()).run()

    removed = [result for result in report.results if result.doc_key == "b"]
    assert removed and removed[0].status == "removed"
    row = await get_document(session_factory, "b")
    assert row.status == "removed"
    assert row.chunks_count == 0
    assert row.removed_at is not None
    assert await count_chunks(session_factory, "b") == 0
    assert "b" not in await index.scroll_doc_keys()
    assert not (kb / "md" / "b.md").exists()


@requires_services
async def test_targeted_run_does_not_clean_orphans(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT, "b.md": LONG_TEXT_B})
    await service(kb, session_factory, index, FakeEmbedder()).run()

    make_kb(tmp_path, {"a.md": LONG_TEXT})
    report = await service(kb, session_factory, index, FakeEmbedder()).run(doc_key="a")

    assert [result.doc_key for result in report.results] == ["a"]
    assert (await get_document(session_factory, "b")).status == "indexed"
    assert "b" in await index.scroll_doc_keys()
    assert (kb / "md" / "b.md").exists()


@requires_services
async def test_duplicate_winner_is_alphabetically_smallest(tmp_path, session_factory, index):
    kb = make_kb(
        tmp_path,
        {"zzz.md": LONG_TEXT, "aaa.md": LONG_TEXT},
        order=["zzz.md", "aaa.md"],
    )

    report = await service(kb, session_factory, index, FakeEmbedder()).run()

    statuses = {result.doc_key: result for result in report.results}
    assert statuses["aaa"].status == "indexed"
    assert statuses["zzz"].status == "failed"
    assert "aaa" in (statuses["zzz"].reason or "")
    loser = await get_document(session_factory, "zzz")
    assert loser.status == "failed"
    assert loser.chunks_count == 0
    assert await count_chunks(session_factory, "zzz") == 0
    assert "zzz" not in await index.scroll_doc_keys()


@requires_services
async def test_verify_detects_missing_point_without_changes(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    await index.delete_doc("a")

    before = await count_chunks(session_factory, "a")
    report = await service(kb, session_factory, index, FakeEmbedder()).verify()

    assert report.discrepancies
    assert "a" in report.discrepancies[0]
    assert await count_chunks(session_factory, "a") == before


@requires_services
async def test_failed_transaction_leaves_failed_status(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    base = service(kb, session_factory, index, FakeEmbedder())

    async def broken(**_kwargs):
        raise RuntimeError("сбой транзакции")

    base._commit_indexed = broken  # type: ignore[method-assign]
    report = await base.run(doc_key="a")

    assert report.results[0].status == "failed"
    row = await get_document(session_factory, "a")
    assert row.status == "failed"
    assert row.error_message and row.error_message.startswith("ошибка записи")
    verify = await base.verify()
    assert verify.discrepancies


@requires_services
async def test_dry_run_does_not_write(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    embedder = FakeEmbedder()

    report = await service(kb, session_factory, index, embedder).run(dry_run=True)

    assert report.dry_run
    assert report.results[0].status == "dry-run"
    assert report.results[0].chunks > 0
    assert embedder.calls == 0
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(KbDocument)) == 0
    assert await index.scroll_doc_keys() == set()
    assert not (kb / "md").exists()


@requires_services
async def test_recreate_collection_forces_full_reindex(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()

    embedder = FakeEmbedder()
    report = await service(kb, session_factory, index, embedder).run(recreate_collection=True)

    assert report.results[0].status == "indexed"
    assert embedder.calls == 1
    assert await index.count_doc("a") > 0


@requires_services
async def test_corpus_hash_changes_when_document_changes(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    first = await service(kb, session_factory, index, FakeEmbedder()).run()

    (kb / "raw" / "a.md").write_text(LONG_TEXT + "\nДополнительный абзац.\n", encoding="utf-8")
    second = await service(kb, session_factory, index, FakeEmbedder()).run()

    assert first.corpus_content_hash != second.corpus_content_hash


@requires_services
async def test_logs_do_not_contain_chunk_text(tmp_path, session_factory, index, caplog):
    import logging

    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})

    with caplog.at_level(logging.INFO):
        await service(kb, session_factory, index, FakeEmbedder()).run()

    assert "УНИКАЛЬНЫЙ_ФРАГМЕНТ_ТЕКСТА_12345" not in caplog.text
    assert any("document_processed" in record.getMessage() for record in caplog.records)


@requires_services
async def test_failed_embeddings_mark_document_failed(tmp_path, session_factory, index):
    from app.rag.embeddings import EmbeddingError

    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    embedder = FakeEmbedder()
    embedder.error = EmbeddingError("не удалось получить эмбеддинги")

    report = await service(kb, session_factory, index, embedder).run()

    assert report.results[0].status == "failed"
    assert (await get_document(session_factory, "a")).status == "failed"


@requires_services
async def test_manifest_title_overrides_first_h1(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    (kb / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "documents": [
                    {"file": "a.md", "material_type": "book", "title": "Читаемое имя"}
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    report = await service(kb, session_factory, index, FakeEmbedder()).run()

    assert {result.status for result in report.results} == {"indexed"}
    row = await get_document(session_factory, "a")
    assert row.title == "Читаемое имя"


@requires_services
async def test_manifest_title_override_triggers_reindex(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    before = await get_document(session_factory, "a")

    manifest = yaml.safe_load((kb / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["documents"][0]["title"] = "Новое название"
    (kb / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True), encoding="utf-8"
    )
    embedder = FakeEmbedder()
    report = await service(kb, session_factory, index, embedder).run()

    after = await get_document(session_factory, "a")
    assert report.results[0].status == "indexed"
    assert embedder.calls == 1
    assert after.title == "Новое название"
    assert after.content_sha256 == before.content_sha256
    points, _ = await index.client.scroll(
        collection_name=COLLECTION, limit=10, with_payload=True, with_vectors=False
    )
    assert all(point.payload["title"] == "Новое название" for point in points)


@requires_services
async def test_markdown_only_change_triggers_reindex(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    (kb / "md" / "a.md").write_text(
        (kb / "md" / "a.md").read_text(encoding="utf-8") + "\n\nДОПОЛНЕНИЕ_В_MD_98765\n",
        encoding="utf-8",
        newline="\n",
    )

    embedder = FakeEmbedder()
    report = await service(kb, session_factory, index, embedder).run()

    assert report.results[0].status == "indexed"
    assert embedder.calls == 1
    assert any("ДОПОЛНЕНИЕ_В_MD_98765" in text for text in embedder.texts)


@requires_services
async def test_failed_target_removes_old_artifacts(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT, "b.md": LONG_TEXT_B})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    (kb / "raw" / "a.md").write_text(LONG_TEXT_B, encoding="utf-8", newline="\n")
    embedder = FakeEmbedder()
    embedder.error = RuntimeError("embedding down")

    report = await service(kb, session_factory, index, embedder).run(doc_key="a")

    assert [(result.doc_key, result.status) for result in report.results] == [("a", "failed")]
    row = await get_document(session_factory, "a")
    assert row.status == "failed"
    assert row.chunks_count == 0
    assert await count_chunks(session_factory, "a") == 0
    assert await index.count_doc("a") == 0
    assert not (kb / "md" / "a.md").exists()
    other = await get_document(session_factory, "b")
    assert other.status == "indexed"
    assert other.chunks_count > 0
    assert await count_chunks(session_factory, "b") == other.chunks_count
    assert await index.count_doc("b") == other.chunks_count
    assert (kb / "md" / "b.md").is_file()


@requires_services
async def test_first_failure_after_markdown_removes_artifacts(
    tmp_path, session_factory, index, monkeypatch
):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})

    async def broken_upsert(*args, **kwargs):
        raise RuntimeError("qdrant down")

    monkeypatch.setattr(index, "upsert", broken_upsert)
    with pytest.raises(RuntimeError, match="qdrant down"):
        await service(kb, session_factory, index, FakeEmbedder()).run()

    row = await get_document(session_factory, "a")
    assert row.status == "failed"
    assert row.chunks_count == 0
    assert await count_chunks(session_factory, "a") == 0
    assert await index.count_doc("a") == 0
    assert not (kb / "md" / "a.md").exists()


@requires_services
async def test_duplicate_cleans_previous_indexed_artifacts(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"zzz.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    assert (kb / "md" / "zzz.md").is_file()

    kb = make_kb(
        tmp_path,
        {"zzz.md": LONG_TEXT, "aaa.md": LONG_TEXT},
        order=["aaa.md", "zzz.md"],
    )
    report = await service(kb, session_factory, index, FakeEmbedder()).run()

    statuses = {result.doc_key: result.status for result in report.results}
    assert statuses == {"aaa": "indexed", "zzz": "failed"}
    loser = await get_document(session_factory, "zzz")
    assert loser.status == "failed"
    assert loser.chunks_count == 0
    assert await count_chunks(session_factory, "zzz") == 0
    assert await index.count_doc("zzz") == 0
    assert not (kb / "md" / "zzz.md").exists()


@requires_services
async def test_qdrant_error_marks_failed_and_removes_old_artifacts(
    tmp_path, session_factory, index, monkeypatch
):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    (kb / "raw" / "a.md").write_text(LONG_TEXT_B, encoding="utf-8", newline="\n")

    async def broken_upsert(*args, **kwargs):
        raise RuntimeError("qdrant down")

    monkeypatch.setattr(index, "upsert", broken_upsert)
    with pytest.raises(RuntimeError, match="qdrant down"):
        await service(kb, session_factory, index, FakeEmbedder()).run()

    row = await get_document(session_factory, "a")
    assert row.status == "failed"
    assert "qdrant" in (row.error_message or "")
    assert row.chunks_count == 0
    assert await count_chunks(session_factory, "a") == 0
    assert await index.count_doc("a") == 0
    assert not (kb / "md" / "a.md").exists()


@requires_services
async def test_successful_target_keeps_md_and_replaces_index(tmp_path, session_factory, index):
    kb = make_kb(tmp_path, {"a.md": LONG_TEXT})
    await service(kb, session_factory, index, FakeEmbedder()).run()
    before_hash = (await get_document(session_factory, "a")).content_sha256

    (kb / "raw" / "a.md").write_text(LONG_TEXT_B, encoding="utf-8", newline="\n")
    report = await service(kb, session_factory, index, FakeEmbedder()).run()

    after = await get_document(session_factory, "a")
    assert report.results[0].status == "indexed"
    assert after.content_sha256 != before_hash
    assert (kb / "md" / "a.md").is_file()
    assert await index.count_doc("a") == after.chunks_count
