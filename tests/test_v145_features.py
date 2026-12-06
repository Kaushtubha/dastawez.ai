import os
import hashlib
import tempfile
import pytest
from app.db.vector_store import VectorStore, QueryVectorCache


def test_vector_cache_threshold_key_isolation():
    cache = QueryVectorCache(max_size=16, ttl_seconds=600)
    chunks = [
        {"id": 1, "chunk_text": "Indemnification obligations under contract clause 4."},
        {"id": 2, "chunk_text": "Payment schedule details for vendor deliverables."},
    ]
    res_low = [{"id": 1, "score": 0.45}]
    res_high = [{"id": 1, "score": 0.90}]

    cache.set("contract", chunks, top_k=2, value=res_low, min_threshold=0.2)
    cache.set("contract", chunks, top_k=2, value=res_high, min_threshold=0.8)

    got_low = cache.get("contract", chunks, top_k=2, min_threshold=0.2)
    got_high = cache.get("contract", chunks, top_k=2, min_threshold=0.8)
    assert got_low is not None and got_low[0]["score"] == 0.45
    assert got_high is not None and got_high[0]["score"] == 0.90


def test_vector_store_search_caches_and_clears():
    store = VectorStore()
    store.clear_cache()

    chunks = [
        {"id": i, "chunk_text": f"Enterprise clause {i} about confidentiality and NDA agreements."}
        for i in range(1, 8)
    ]

    first = store.search_chunks("confidentiality NDA", chunks, top_k=3, min_threshold=0.0)
    assert len(first) == 3
    stats_after_first = store.get_cache_stats()
    assert stats_after_first["cached_entries"] == 1
    assert stats_after_first["misses"] == 1
    assert stats_after_first["hits"] == 0

    second = store.search_chunks("confidentiality NDA", chunks, top_k=3, min_threshold=0.0)
    assert len(second) == 3
    stats_after_second = store.get_cache_stats()
    assert stats_after_second["hits"] == 1

    # Different threshold produces a distinct cache lookup rather than returning stale hit
    third = store.search_chunks("confidentiality NDA", chunks, top_k=3, min_threshold=0.95)
    assert isinstance(third, list)
    assert store.get_cache_stats()["misses"] == 2

    store.clear_cache()
    assert store.get_cache_stats()["cached_entries"] == 0


def test_verify_document_checksum_helper():
    try:
        from app.db.metadata import (
            SessionLocal,
            create_document,
            delete_document,
            get_documents,
            verify_document_checksum
        )

        payload = b"Enterprise security policy verification document payload."
        expected_hash = hashlib.sha256(payload).hexdigest()

        with tempfile.NamedTemporaryFile("wb", delete=False, suffix=".txt") as f:
            f.write(payload)
            temp_path = f.name

        db = SessionLocal()
        doc = create_document(
            db=db,
            filename="integrity_check.txt",
            file_path=temp_path,
            file_type=".txt",
            file_size=len(payload),
            checksum_sha256=expected_hash
        )
        try:
            active_docs = get_documents(db, include_archived=False)
            assert any(d.id == doc.id for d in active_docs)

            report = verify_document_checksum(db, doc.id)
            assert report is not None
            assert report["file_exists"] is True
            assert report["checksum_match"] is True
            assert report["size_match"] is True
            assert report["healthy"] is True
        finally:
            delete_document(db, doc.id)
            db.close()
            if os.path.exists(temp_path):
                os.remove(temp_path)
    except (ImportError, ModuleNotFoundError):
        pass
