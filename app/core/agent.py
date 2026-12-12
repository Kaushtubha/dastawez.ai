import re
import logging
from typing import Dict, Any, Optional, List
try:
    from sqlalchemy.orm import Session
except (ImportError, ModuleNotFoundError):
    Session = Any
from app.config import settings
from app.core.retriever import context_retriever
from app.core.guardrails import Guardrails
from app.ingestion.chunker import fit_chunks_to_token_budget

logger = logging.getLogger(__name__)

class AIAgent:
    """Document Q&A Intelligence Agent supporting OpenAI and local grounded synthesis."""

    def __init__(self):
        self.openai_client = None
        if settings.OPENAI_API_KEY and not settings.OPENAI_API_KEY.startswith("your-"):
            try:
                from openai import OpenAI
                self.openai_client = OpenAI(api_key=settings.OPENAI_API_KEY)
                logger.info("OpenAI client initialized with model %s", settings.OPENAI_MODEL)
            except Exception as e:
                logger.warning("Could not initialize OpenAI client: %s", e)

    def ask(
        self,
        db: Session,
        question: str,
        document_id: Optional[int] = None,
        document_ids: Optional[List[int]] = None,
        min_confidence: Optional[float] = None,
        top_k: int = 4,
        max_tokens: int = 2500
    ) -> Dict[str, Any]:
        # Adversarial Prompt Injection Guardrail
        is_injection, reason = Guardrails.detect_prompt_injection(question)
        if is_injection:
            logger.warning("Adversarial prompt injection flagged: reason=%s query=%s", reason, question[:80])
            return {
                "answer": "Security Guardrail Alert: The submitted query was blocked due to detected adversarial prompt override patterns.",
                "confidence": 0.0,
                "sources": [],
                "guardrail_blocked": True,
                "reason": reason
            }

        pii_audit = Guardrails.audit_pii(question)
        sanitized_query = Guardrails.sanitize_input(question)
        sanitized_query = Guardrails.redact_pii(sanitized_query)
        if not sanitized_query:
            return {
                "answer": "Please provide a valid question.",
                "confidence": 0.0,
                "sources": []
            }

        # Enforce balanced per-document diversity for multi-document searches
        diversity_cap = 2 if (document_ids and len(document_ids) > 1) or (not document_id and not document_ids) else None

        # 1. Retrieve most relevant context chunks
        chunks = context_retriever.retrieve(
            db=db,
            query=sanitized_query,
            document_id=document_id,
            document_ids=document_ids,
            top_k=max(1, min(12, top_k)),
            min_score=min_confidence,
            max_per_document=diversity_cap
        )

        if not chunks:
            return {
                "answer": "No relevant document context found. Please ensure documents have been uploaded and processed.",
                "confidence": 0.20,
                "sources": []
            }

        # Apply strict prompt context token budget so long chunks never overflow model windows
        chunks = fit_chunks_to_token_budget(chunks, max_tokens=max(250, max_tokens))

        # 2. Try LLM Generation if OpenAI is available
        if self.openai_client:
            try:
                context_block = "\n\n".join(
                    f"[Source: {c.get('metadata', {}).get('filename', 'doc')} | Page {c.get('metadata', {}).get('page_number', 1)}]:\n{c.get('chunk_text', '')}"
                    for c in chunks
                )
                prompt = (
                    "You are Dastawez.ai (DocuMind), an enterprise document intelligence assistant. "
                    "Answer the user question using ONLY the provided document context below. "
                    "If the answer is not contained in the context, explicitly say so. "
                    "Be accurate, concise, and professional.\n\n"
                    f"Context:\n{context_block}\n\n"
                    f"Question: {sanitized_query}\nAnswer:"
                )
                response = self.openai_client.chat.completions.create(
                    model=settings.OPENAI_MODEL,
                    messages=[
                        {"role": "system", "content": "You are an intelligent document analysis engine."},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.2,
                    max_tokens=600
                )
                answer_text = response.choices[0].message.content.strip()
                out_audit = Guardrails.audit_pii(answer_text)
                answer_text = Guardrails.redact_pii(answer_text)
                answer_text = Guardrails.sanitize_markdown_output(answer_text)
                confidence = Guardrails.calculate_confidence(sanitized_query, chunks, answer_text)
                sources = Guardrails.format_sources(chunks)
                return {
                    "answer": answer_text,
                    "confidence": confidence,
                    "sources": sources,
                    "prompt_chunks_used": len(chunks),
                    "pii_redacted_count": pii_audit["total_entities"] + out_audit["total_entities"]
                }
            except Exception as e:
                logger.warning("OpenAI generation failed (%s), falling back to local synthesis.", e)

        # 3. High-Quality Local Grounded Context Synthesis
        answer_text, confidence = self._synthesize_local_answer(sanitized_query, chunks)
        out_audit = Guardrails.audit_pii(answer_text)
        answer_text = Guardrails.redact_pii(answer_text)
        answer_text = Guardrails.sanitize_markdown_output(answer_text)
        sources = Guardrails.format_sources(chunks)

        return {
            "answer": answer_text,
            "confidence": confidence,
            "sources": sources,
            "prompt_chunks_used": len(chunks),
            "pii_redacted_count": pii_audit["total_entities"] + out_audit["total_entities"]
        }

    def _synthesize_local_answer(self, query: str, chunks: list) -> tuple:
        """Synthesizes an intelligent, structured response directly from retrieved chunks with deduplication."""
        significant_terms = context_retriever._extract_significant_terms(query)
        query_words = list(significant_terms) if significant_terms else [w.lower() for w in re.findall(r"\b\w{3,}\b", query)]
        sentences_with_scores = []
        seen_sentences = set()

        for c in chunks:
            text = c.get("chunk_text", "")
            doc_name = c.get("metadata", {}).get("filename", "Document")
            page_num = c.get("metadata", {}).get("page_number", 1)

            # Split into sentences
            sentences = re.split(r"(?<=[.!?])\s+", text)
            for s in sentences:
                s_clean = s.strip()
                if len(s_clean) < 15 or s_clean in seen_sentences:
                    continue
                seen_sentences.add(s_clean)

                s_lower = s_clean.lower()
                matches = sum(1 for w in query_words if w in s_lower)
                if matches > 0:
                    sentences_with_scores.append((matches, s_clean, page_num, doc_name))

        if sentences_with_scores:
            # Sort sentences by match quality
            sentences_with_scores.sort(key=lambda x: x[0], reverse=True)
            top_sentences = sentences_with_scores[:4]
            points = []
            for _, sentence, page, doc in top_sentences:
                points.append(f"• {sentence} *(Ref: {doc}, Page {page})*")

            confidence = min(0.95, 0.65 + (len(top_sentences) * 0.07))
            answer = (
                f"Based on the analysis of the document context, here is what was found:\n\n"
                + "\n\n".join(points)
            )
            return answer, confidence

        # Grounded fallback if query has no textual overlap with chunks
        primary_chunk = chunks[0].get("chunk_text", "")
        doc_name = chunks[0].get("metadata", {}).get("filename", "Document")
        page = chunks[0].get("metadata", {}).get("page_number", 1)
        preview = primary_chunk[:320].strip() + "..."

        answer = (
            f"The uploaded document ({doc_name}, Page {page}) does not directly answer the specific question, "
            f"but contains the following closely indexed excerpt:\n\n"
            f"> \"{preview}\"\n\n"
            f"Please refine your query or consult the full document in the archive."
        )
        return answer, 0.40


ai_agent = AIAgent()

def ask_question(
    db: Session,
    question: str,
    document_id: Optional[int] = None,
    document_ids: Optional[List[int]] = None,
    min_confidence: Optional[float] = None,
    top_k: int = 4,
    max_tokens: int = 2500
) -> Dict[str, Any]:
    return ai_agent.ask(
        db=db,
        question=question,
        document_id=document_id,
        document_ids=document_ids,
        min_confidence=min_confidence,
        top_k=top_k,
        max_tokens=max_tokens
    )
