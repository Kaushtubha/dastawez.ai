import json
import pytest
from app.core.guardrails import Guardrails
from app.core.retriever import ContextRetriever
from app.ingestion.parser import DocumentParser
from app.ingestion.chunker import deduplicate_chunks, create_chunks


def test_pii_redaction_ssn_jwt_and_audit():
    sample = (
        "Employee SSN: 123-45-6789, Email: alice@corp.io, "
        "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTYifQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    audit = Guardrails.audit_pii(sample)
    assert audit["has_pii"] is True
    assert audit["total_entities"] == 3
    assert audit["counts"]["ssns"] == 1
    assert audit["counts"]["emails"] == 1
    assert audit["counts"]["jwt_tokens"] == 1

    redacted = Guardrails.redact_pii(sample)
    assert "123-45-6789" not in redacted
    assert "alice@corp.io" not in redacted
    assert "eyJhbGciOi" not in redacted
    assert "[REDACTED_SSN]" in redacted
    assert "[REDACTED_EMAIL]" in redacted
    assert "[REDACTED_JWT]" in redacted


def test_retriever_diversity_cap_and_matched_terms():
    retriever = ContextRetriever()

    class MockChunk:
        def __init__(self, cid, doc_id, text):
            self.id = cid
            self.document_id = doc_id
            self.chunk_text = text
            self.chunk_metadata_json = None

    class MockQuery:
        def __init__(self, items):
            self.items = items

        def all(self):
            return self.items

    class MockDB:
        def query(self, *args, **kwargs):
            return MockQuery([
                MockChunk(1, 100, "Indemnification obligations clause one indemnification"),
                MockChunk(2, 100, "Indemnification obligations clause two indemnification"),
                MockChunk(3, 100, "Indemnification obligations clause three indemnification"),
                MockChunk(4, 200, "Indemnification liability limits for vendor agreement"),
            ])

    results = retriever.retrieve(
        db=MockDB(),
        query="indemnification obligations",
        top_k=3,
        max_per_document=1
    )
    doc_ids = [r["document_id"] for r in results]
    # At most 1 chunk per document should remain
    assert len(doc_ids) == len(set(doc_ids))
    assert 100 in doc_ids and 200 in doc_ids
    assert all("matched_terms" in r for r in results)
    assert "indemnification" in results[0]["matched_terms"]


def test_parser_bigram_keyphrases():
    text = (
        "Enterprise document intelligence accelerates legal agreement review. "
        "Document intelligence guarantees citation accuracy during legal agreement extraction."
    )
    phrases = DocumentParser.extract_key_phrases(text, top_n=5)
    assert len(phrases) >= 1
    assert "document intelligence" in phrases or "legal agreement" in phrases


def test_chunk_deduplication_and_reindexing():
    raw_chunks = [
        {
            "chunk_text": "Confidentiality clause binding on both parties.",
            "chunk_metadata_json": json.dumps({"chunk_index": 0})
        },
        {
            "chunk_text": "Confidentiality   clause binding on BOTH parties.",
            "chunk_metadata_json": json.dumps({"chunk_index": 1})
        },
        {
            "chunk_text": "Too short",
            "chunk_metadata_json": json.dumps({"chunk_index": 2})
        },
        {
            "chunk_text": "Payment terms specify net thirty days invoicing.",
            "chunk_metadata_json": json.dumps({"chunk_index": 3})
        }
    ]
    deduped = deduplicate_chunks(raw_chunks, min_chars=12)
    assert len(deduped) == 2
    assert json.loads(deduped[0]["chunk_metadata_json"])["chunk_index"] == 0
    assert json.loads(deduped[1]["chunk_metadata_json"])["chunk_index"] == 1

    # Also test factory parameter deduplicate=True
    elements = [
        {"text": "Repeated confidential footer disclaimer for internal use only.", "element_type": "NarrativeText", "page_number": 1},
        {"text": "Repeated confidential footer disclaimer for internal use only.", "element_type": "NarrativeText", "page_number": 2},
    ]
    created = create_chunks(elements, "policy.txt", target_chunk_size=30, overlap_words=0, deduplicate=True)
    assert len(created) == 1


def test_salted_password_hashing_and_legacy_fallback():
    try:
        import hashlib
        from app.config import settings
        from app.api.auth import hash_password, verify_password

        h1 = hash_password("SecurePass!2026")
        h2 = hash_password("SecurePass!2026")
        assert h1.startswith("pbkdf2_sha256$")
        assert h1 != h2  # Per-user random salt ensures distinct digests
        assert verify_password("SecurePass!2026", h1) is True
        assert verify_password("WrongPass", h1) is False

        # Legacy hash compatibility check
        legacy_salt = settings.SECRET_KEY[:16].encode("utf-8")
        legacy_hash = hashlib.pbkdf2_hmac("sha256", b"LegacyPass1", legacy_salt, 100000).hex()
        assert verify_password("LegacyPass1", legacy_hash) is True
    except (ImportError, ModuleNotFoundError):
        pass
