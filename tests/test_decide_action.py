"""Оркестратор: таблица решений по документу (04 FR-9)."""

import pytest
from app.services.kb_ingest import Action, DocumentState, decide_action


@pytest.mark.parametrize(
    ("state", "kwargs", "expected"),
    [
        (None, {}, Action.FULL),
        (
            DocumentState("indexed", "aa", "cc"),
            {"md_exists": True, "source_sha256": "aa"},
            Action.SKIP,
        ),
        (
            DocumentState("indexed", "aa", "cc"),
            {"md_exists": False, "source_sha256": "aa"},
            Action.FULL,
        ),
        (
            DocumentState("indexed", "aa", "cc"),
            {"md_exists": True, "source_sha256": "bb"},
            Action.CONVERT,
        ),
        (
            DocumentState("failed", "aa", None),
            {"md_exists": True, "source_sha256": "aa"},
            Action.FULL,
        ),
        (
            DocumentState("removed", "aa", "cc"),
            {"md_exists": True, "source_sha256": "aa"},
            Action.FULL,
        ),
        (
            DocumentState("embedding", "aa", None),
            {"md_exists": True, "source_sha256": "aa"},
            Action.FULL,
        ),
        (
            DocumentState("pending", None, None),
            {"md_exists": False, "source_sha256": None},
            Action.FULL,
        ),
        (
            DocumentState("indexed", "aa", "cc"),
            {"md_exists": True, "source_sha256": "aa", "md_content_sha256": "dd"},
            Action.FULL,
        ),
        (
            DocumentState("indexed", "aa", "cc"),
            {"md_exists": True, "source_sha256": "aa", "md_content_sha256": "cc"},
            Action.UPDATE_HASHES,
        ),
        (
            DocumentState("indexed", "aa", "cc", file="a.pdf", material_type="book", title="A"),
            {
                "md_exists": True,
                "source_sha256": "aa",
                "md_content_sha256": "cc",
                "metadata_changed": True,
            },
            Action.FULL,
        ),
        (
            DocumentState("indexed", "aa", "cc"),
            {"md_exists": True, "source_sha256": "aa", "force": True},
            Action.FULL,
        ),
        (
            DocumentState("indexed", "aa", "cc"),
            {
                "md_exists": True,
                "source_sha256": "aa",
                "duplicate_of": "aaa",
            },
            Action.DUPLICATE,
        ),
    ],
)
def test_decision_table(state, kwargs, expected):
    assert decide_action(state, **kwargs) is expected


def test_failed_document_is_retried_even_with_same_hash():
    state = DocumentState("failed", "aa", "bb")

    assert decide_action(state, md_exists=True, source_sha256="aa") is Action.FULL
