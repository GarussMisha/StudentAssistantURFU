"""Стабильные идентификаторы, хеши и хеш корпуса."""

import hashlib

from app.rag import ids


def test_chunk_id_is_stable_between_runs():
    first = ids.chunk_id("doc", "Title > H2", 0, ids.text_sha256("текст"))
    second = ids.chunk_id("doc", "Title > H2", 0, ids.text_sha256("текст"))

    assert first == second
    assert str(first) == str(second)


def test_chunk_id_changes_when_text_changes():
    base = ids.chunk_id("doc", "Title", 0, ids.text_sha256("текст"))
    changed = ids.chunk_id("doc", "Title", 0, ids.text_sha256("другой текст"))

    assert base != changed


def test_chunk_id_depends_on_all_parts():
    base = ids.chunk_id("doc", "Title", 0, ids.text_sha256("текст"))

    assert base != ids.chunk_id("doc2", "Title", 0, ids.text_sha256("текст"))
    assert base != ids.chunk_id("doc", "Title > H2", 0, ids.text_sha256("текст"))
    assert base != ids.chunk_id("doc", "Title", 1, ids.text_sha256("текст"))


def test_corpus_content_hash_is_order_independent_and_byte_reproducible():
    items = [("b_doc", "bb"), ("a_doc", "aa")]

    expected = hashlib.sha256(b"a_doc:aa\nb_doc:bb").hexdigest()

    assert ids.corpus_content_hash(items) == expected
    assert ids.corpus_content_hash(list(reversed(items))) == expected


def test_corpus_content_hash_changes_with_content():
    first = ids.corpus_content_hash([("doc", ids.content_sha256("текст"))])
    second = ids.corpus_content_hash([("doc", ids.content_sha256("другой текст"))])

    assert first != second
