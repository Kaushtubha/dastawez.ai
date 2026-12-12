import pytest
from app.core.guardrails import Guardrails
from app.core.agent import AIAgent


def test_format_sources_uses_highlighted_snippet_and_matched_terms():
    chunks = [
        {
            "id": 11,
            "document_id": 2,
            "chunk_text": "Long original text without bolding.",
            "snippet": "Long original text with **highlighted** terms.",
            "matched_terms": ["highlighted"],
            "score": 0.91,
            "metadata": {
                "filename": "policy.pdf",
                "page_number": 3,
                "element_type": "NarrativeText"
            }
        }
    ]
    sources = Guardrails.format_sources(chunks)
    assert len(sources) == 1
    assert sources[0]["excerpt"] == "Long original text with **highlighted** terms."
    assert sources[0]["matched_terms"] == ["highlighted"]


def test_agent_configurable_top_k_and_max_tokens():
    from scripts.eval_rag import _SyntheticDB
    agent = AIAgent()

    res_k2 = agent.ask(
        db=_SyntheticDB(),
        question="What are the termination notice periods and payment terms?",
        top_k=2,
        max_tokens=2000
    )
    assert res_k2["prompt_chunks_used"] <= 2
    assert res_k2["confidence"] > 0.35

    res_tiny_budget = agent.ask(
        db=_SyntheticDB(),
        question="What are the confidentiality obligations?",
        top_k=4,
        max_tokens=250
    )
    assert res_tiny_budget["prompt_chunks_used"] >= 1


def test_agent_pii_redaction_and_highlighted_citation_flow():
    class PiiDB:
        class _Q:
            def all(self):
                return [
                    type("Row", (), {
                        "id": 1,
                        "document_id": 1,
                        "chunk_text": "Contact legal counsel at counsel@enterprise.org regarding arbitration notice periods.",
                        "chunk_metadata_json": '{"filename": "msa.pdf", "page_number": 4}'
                    })()
                ]
        def query(self, *args, **kwargs):
            return self._Q()

    agent = AIAgent()
    res = agent.ask(
        db=PiiDB(),
        question="Who handles arbitration notice periods for user@example.com?"
    )
    assert "counsel@enterprise.org" not in res["answer"]
    assert "user@example.com" not in res["answer"]
    assert res["pii_redacted_count"] >= 2
    assert len(res["sources"]) == 1
    assert "**arbitration**" in res["sources"][0]["excerpt"].lower()
