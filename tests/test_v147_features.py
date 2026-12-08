import os
import tempfile
import pytest
from app.config import Settings
from app.core.guardrails import Guardrails
from app.ingestion.parser import parse_document
from app.ingestion.chunker import fit_chunks_to_token_budget
from app.core.agent import AIAgent


def test_settings_safe_dict_and_validation():
    s = Settings()
    s.SECRET_KEY = "super-secret-production-token-value"
    s.OPENAI_API_KEY = "sk-testexamplekey123456"
    s.APP_ENV = "production"
    s.PORT = 8000

    safe = s.to_safe_dict()
    assert safe["openai_configured"] is True
    assert "super-secret" not in safe["secret_key_masked"]
    assert "***" in safe["secret_key_masked"]
    assert "sk-testexamplekey" not in safe["openai_key_masked"]
    assert safe["allowed_hosts"] == s.ALLOWED_HOSTS

    # Default secret key warning in production
    s.SECRET_KEY = "dastawez-super-secret-key-change-in-production-2024"
    warnings = s.validate()
    assert any("SECRET_KEY" in w for w in warnings)


def test_guardrails_aws_key_and_ipv4_redaction():
    sample = "Instance 10.24.199.12 accessed bucket using key AKIAIOSFODNN7EXAMPLE."
    audit = Guardrails.audit_pii(sample)
    assert audit["has_pii"] is True
    assert audit["counts"]["aws_keys"] == 1
    assert audit["counts"]["ipv4_addresses"] == 1

    redacted = Guardrails.redact_pii(sample)
    assert "10.24.199.12" not in redacted
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted
    assert "[REDACTED_IP]" in redacted
    assert "[REDACTED_AWS_KEY]" in redacted


def test_parser_reading_time_and_vocabulary_richness():
    content = (
        "LEGAL CONTRACT OVERVIEW\n\n"
        "The parties agree to uphold confidentiality, data integrity, and mutual obligations "
        "under the jurisdiction governing commercial contracts.\n"
    )
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt", encoding="utf-8") as f:
        f.write(content)
        path = f.name

    try:
        analysis = parse_document(path, "contract_overview.txt")["analysis"]
        assert analysis["total_words"] >= 18
        assert analysis["unique_word_count"] > 10
        assert 0.0 < analysis["vocabulary_richness"] <= 1.0
        assert analysis["estimated_reading_time_minutes"] >= 1
    finally:
        if os.path.exists(path):
            os.remove(path)


def test_fit_chunks_to_token_budget():
    chunks = [
        {"chunk_text": "word " * 25},   # ~33 tokens
        {"chunk_text": "token " * 25},  # ~33 tokens
        {"chunk_text": "extra " * 100}, # ~133 tokens
    ]
    selected = fit_chunks_to_token_budget(chunks, max_tokens=80)
    assert len(selected) == 2

    # First oversized chunk is still preserved if max_tokens > 0
    huge = [{"chunk_text": "oversized " * 300}]
    assert len(fit_chunks_to_token_budget(huge, max_tokens=50)) == 1
    assert fit_chunks_to_token_budget(chunks, max_tokens=0) == []


def test_agent_offline_synthesis_with_token_budget():
    from scripts.eval_rag import _SyntheticDB
    agent = AIAgent()
    res = agent.ask(db=_SyntheticDB(), question="What are the termination notice periods?")
    assert res["confidence"] > 0.35
    assert res["prompt_chunks_used"] >= 1
    assert "termination" in res["answer"].lower() or "notice" in res["answer"].lower()
