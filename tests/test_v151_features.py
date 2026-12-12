import pytest
from app.core.agent import AIAgent
from app.db.vector_store import VectorStore
from scripts.query_cli import execute_query, render_confidence_meter


def test_vector_store_empty_query_returns_empty():
    store = VectorStore()
    chunks = [{"id": 1, "chunk_text": "Some document text."}]
    assert store.search_chunks("", chunks) == []
    assert store.search_chunks("   \n\t ", chunks) == []


def test_local_synthesis_ignores_stopwords_when_scoring():
    agent = AIAgent()
    chunks = [
        {
            "id": 1,
            "document_id": 1,
            "chunk_text": (
                "What this document has from all those sections is what this party has with that other. "
                "Indemnification caps are strictly limited to direct damages."
            ),
            "metadata": {"filename": "terms.pdf", "page_number": 2}
        }
    ]
    # Sentence 1 matches many stop words ('what', 'this', 'from', 'with', 'that');
    # Sentence 2 matches the real domain keyword 'indemnification'.
    answer, conf = agent._synthesize_local_answer("What is this indemnification clause with that?", chunks)
    assert "Indemnification caps" in answer
    assert conf > 0.5


def test_query_cli_execute_query_reads_page_number_and_excerpt(capsys):
    class FakeAgent:
        def ask(self, db, question, document_id=None):
            return {
                "answer": "Net 30 payment terms apply.",
                "confidence": 0.88,
                "sources": [
                    {
                        "filename": "invoice_policy.pdf",
                        "page_number": 7,
                        "excerpt": "Invoices are due within **net 30** days.",
                        "matched_terms": ["net", "30"]
                    }
                ]
            }

    res = execute_query(FakeAgent(), db=None, question="What are the payment terms?", doc_id=1)
    captured = capsys.readouterr().out
    assert "invoice_policy.pdf (Page 7)" in captured
    assert "Invoices are due within **net 30** days." in captured
    assert "[Matched: net, 30]" in captured
    assert res["confidence"] == 0.88
    assert "%" in render_confidence_meter(0.88)
