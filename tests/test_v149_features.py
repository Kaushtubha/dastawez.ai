import pytest
from app.core.retriever import ContextRetriever


def test_highlight_snippet_centers_and_bolds_matches():
    long_prefix = "This preamble describes general corporate governance policies across departments. " * 3
    target_clause = "The indemnification cap under this contract is strictly limited to twelve months fees."
    long_text = long_prefix + target_clause + " Additional boilerplate terms follow here."

    snippet = ContextRetriever.highlight_snippet("indemnification cap fees", long_text, max_chars=180)
    assert "**indemnification**" in snippet.lower()
    assert "**cap**" in snippet.lower()
    assert len(snippet) <= 210  # bounded with ellipsis and bold markers


def test_highlight_snippet_short_text_and_no_matches():
    short = "Termination requires 30 days prior written notice."
    snippet = ContextRetriever.highlight_snippet("termination notice", short, max_chars=220)
    assert "**Termination**" in snippet
    assert "**notice**" in snippet

    long_text = "word " * 100
    no_match_snippet = ContextRetriever.highlight_snippet("nonexistent keyword", long_text, max_chars=50)
    assert no_match_snippet.endswith("...")
    assert len(no_match_snippet) <= 55


def test_retrieve_populates_snippet_field():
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
                MockChunk(1, 10, "Confidentiality obligations survive termination for three years."),
                MockChunk(2, 10, "Standard invoice terms specify net 30 payments."),
            ])

    results = retriever.retrieve(db=MockDB(), query="confidentiality obligations", top_k=2)
    assert len(results) == 2
    assert "snippet" in results[0]
    assert "**Confidentiality**" in results[0]["snippet"]
    assert "**obligations**" in results[0]["snippet"]
