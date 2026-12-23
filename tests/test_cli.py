"""CLI индексации и итоговая таблица отчёта."""

import pytest
from app.rag.manifest import ManifestError
from app.services.kb_ingest import (
    DocumentResult,
    IngestConfigError,
    IngestReport,
)
from scripts.ingest import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, format_report, main


class FakeService:
    def __init__(self, report=None, error=None):
        self.report = report or IngestReport()
        self.error = error
        self.calls = []

    async def run(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.report


def _report(*results, **kwargs) -> IngestReport:
    return IngestReport(results=list(results), **kwargs)


def test_success_returns_zero(capsys):
    service = FakeService(_report(DocumentResult("a", "indexed", chunks=2)))
    code = main([], service_factory=lambda: service)

    assert code == EXIT_OK
    assert "a" in capsys.readouterr().out


def test_failed_document_returns_one():
    service = FakeService(_report(DocumentResult("a", "failed", reason="скан")))

    assert main([], service_factory=lambda: service) == EXIT_FAILED


def test_verify_with_discrepancy_returns_one(capsys):
    service = FakeService(_report(discrepancies=["a: нет точки"]))

    code = main(["--verify"], service_factory=lambda: service)

    assert code == EXIT_FAILED
    assert "a: нет точки" in capsys.readouterr().out


def test_verify_without_discrepancy_returns_zero():
    service = FakeService(_report())

    assert main(["--verify"], service_factory=lambda: service) == EXIT_OK


def test_empty_corpus_returns_two(capsys):
    service = FakeService(error=ManifestError("корпус пуст: список documents пуст"))

    code = main([], service_factory=lambda: service)

    assert code == EXIT_CONFIG
    assert "корпус пуст" in capsys.readouterr().err


def test_invalid_manifest_returns_two():
    service = FakeService(error=ManifestError("невалидный манифест"))

    assert main([], service_factory=lambda: service) == EXIT_CONFIG


def test_unknown_document_returns_two():
    service = FakeService(error=IngestConfigError("документ 'x' отсутствует"))

    assert main(["--doc", "x"], service_factory=lambda: service) == EXIT_CONFIG


def test_unknown_flag_exits_with_two():
    with pytest.raises(SystemExit) as excinfo:
        main(["--bogus"], service_factory=lambda: FakeService())

    assert excinfo.value.code == 2


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (["--dry-run", "--recreate-collection"], "--dry-run несовместим"),
        (["--doc", "a", "--recreate-collection"], "требует полный прогон"),
        (["--verify", "--doc", "a"], "--verify несовместим"),
        (["--verify", "--force"], "--verify несовместим"),
    ],
)
async def test_incompatible_flags_return_config_error(tmp_path, flags, message):
    from types import SimpleNamespace

    from app.services.kb_ingest import KbIngestService

    svc = KbIngestService(
        settings=SimpleNamespace(),
        session_factory=object(),
        index=object(),
        embedder=object(),
        kb_dir=tmp_path,
    )
    kwargs = {
        "doc_key": None,
        "force": False,
        "dry_run": False,
        "verify": False,
        "recreate_collection": False,
    }
    if "--doc" in flags:
        kwargs["doc_key"] = flags[flags.index("--doc") + 1]
    for flag, key in (
        ("--force", "force"),
        ("--dry-run", "dry_run"),
        ("--verify", "verify"),
        ("--recreate-collection", "recreate_collection"),
    ):
        if flag in flags:
            kwargs[key] = True

    with pytest.raises(IngestConfigError, match=message):
        await svc.run(**kwargs)


async def test_close_service_closes_index_and_engine_when_embedder_fails(monkeypatch):
    import scripts.ingest as ingest_module

    calls: list[str] = []

    class Embedder:
        async def aclose(self):
            calls.append("embedder")
            raise RuntimeError("boom")

    class Index:
        async def close(self):
            calls.append("index")

    async def fake_dispose():
        calls.append("engine")

    monkeypatch.setattr(ingest_module, "dispose_engine", fake_dispose)
    service = FakeService()
    service.embedder = Embedder()
    service.index = Index()

    with pytest.raises(RuntimeError, match="boom"):
        await ingest_module._close_service(service)

    assert calls == ["embedder", "index", "engine"]


def test_configuration_error_returns_two(capsys):
    def broken_factory():
        raise RuntimeError("нет DATABASE_URL")

    code = main([], service_factory=broken_factory)

    assert code == EXIT_CONFIG
    assert "нет DATABASE_URL" in capsys.readouterr().err


def test_flags_are_passed_through():
    service = FakeService(_report())

    main(
        ["--doc", "a", "--force", "--dry-run", "--recreate-collection"],
        service_factory=lambda: service,
    )

    assert service.calls[0] == {
        "doc_key": "a",
        "force": True,
        "dry_run": True,
        "verify": False,
        "recreate_collection": True,
    }


def test_dry_run_prints_statistics(capsys):
    service = FakeService(_report(DocumentResult("a", "dry-run", chunks=3)))

    code = main(["--dry-run"], service_factory=lambda: service)

    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "dry-run: записи" in out


def test_report_has_row_per_document_and_reason_only_for_failed():
    report = _report(
        DocumentResult("a", "indexed", chunks=2),
        DocumentResult("b", "skipped"),
        DocumentResult("c", "failed", reason="файл не найден"),
        corpus_content_hash="deadbeef",
    )

    table = format_report(report)
    lines = table.splitlines()

    assert lines[0].split(" | ")[0].strip() == "doc_key"
    assert any(line.startswith("a ") for line in lines)
    assert any(line.startswith("b ") for line in lines)
    assert any(line.startswith("c ") for line in lines)
    assert "файл не найден" in table
    assert "deadbeef" in table
    for line in lines:
        if line.startswith(("a ", "b ")):
            assert "файл не найден" not in line
