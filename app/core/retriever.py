import json
import re
from typing import List, Dict, Any, Optional
try:
    from sqlalchemy.orm import Session
    from app.db.metadata import Document, Chunk
except (ImportError, ModuleNotFoundError):
    Session = Any
    Document = None
    Chunk = None

from app.db.vector_store import vector_store

class ContextRetriever:
    """
    Hybrid Context Retriever combining vector semantic similarity with
    exact lexical boosting for critical legal/business tokens, numbers, and identifiers.
    """

    STOP_WORDS = {
        "what", "which", "when", "where", "who", "whom", "this", "that", "these",
        "those", "have", "from", "with", "about", "under", "over", "into", "the",
        "for", "and", "are", "can", "how", "why", "all", "any"
    }

    @classmethod
    def _extract_significant_terms(cls, query: str) -> set:
        """Extracts non-stopword alphanumeric terms from a query."""
        if not query:
            return set()
        all_terms = set(re.findall(r"\b[A-Za-z0-9_.-]{3,}\b", query.lower()))
        return all_terms - cls.STOP_WORDS

    @classmethod
    def _calculate_lexical_boost(cls, query: str, chunk_text: str) -> float:
        """Computes lexical boost based on exact query phrase and identifier overlap."""
        if not query or not chunk_text:
            return 0.0

        query_lower = query.lower()
        chunk_lower = chunk_text.lower()

        # 1. Exact full-query phrase match receives high bonus
        if len(query_lower) > 5 and query_lower in chunk_lower:
            return 0.35

        # 2. Key identifier & alphanumeric terms (excluding common stop words)
        significant_terms = cls._extract_significant_terms(query)
        if not significant_terms:
            return 0.0

        matches = sum(1 for term in significant_terms if term in chunk_lower)
        ratio = matches / len(significant_terms)
        return round(ratio * 0.25, 3)

    @classmethod
    def _extract_matched_terms(cls, query: str, chunk_text: str) -> List[str]:
        """Returns sorted significant query terms that appear in chunk_text."""
        significant_terms = cls._extract_significant_terms(query)
        if not significant_terms or not chunk_text:
            return []
        chunk_lower = chunk_text.lower()
        return sorted([term for term in significant_terms if term in chunk_lower])

    @classmethod
    def highlight_snippet(cls, query: str, chunk_text: str, max_chars: int = 220) -> str:
        """
        Extracts a focused excerpt centered around the earliest matched query term
        and bolds matched keywords for citation preview UI rendering.
        """
        if not chunk_text:
            return ""
        text = chunk_text.strip()
        terms = cls._extract_matched_terms(query, text)

        if len(text) <= max_chars:
            snippet = text
        elif not terms:
            snippet = text[:max_chars].rstrip() + "..."
        else:
            lower = text.lower()
            positions = [lower.find(t) for t in terms if lower.find(t) != -1]
            anchor = min(positions) if positions else 0
            start = max(0, anchor - max_chars // 3)
            end = min(len(text), start + max_chars)
            prefix = "..." if start > 0 else ""
            suffix = "..." if end < len(text) else ""
            snippet = f"{prefix}{text[start:end].strip()}{suffix}"

        if terms:
            pattern = re.compile(r"\b(" + "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)) + r")\b", re.IGNORECASE)
            snippet = pattern.sub(lambda m: f"**{m.group(0)}**", snippet)

        return snippet

    def retrieve(
        self,
        db: Session,
        query: str,
        document_id: Optional[int] = None,
        document_ids: Optional[List[int]] = None,
        top_k: int = 5,
        hybrid_boost: bool = True,
        min_score: Optional[float] = None,
        max_per_document: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        # Query chunks from database
        chunk_query = db.query(Chunk) if Chunk is not None else db.query()
        if Chunk is not None and hasattr(Chunk, "document_id"):
            if document_ids:
                chunk_query = chunk_query.filter(Chunk.document_id.in_(document_ids))
            elif document_id:
                chunk_query = chunk_query.filter(Chunk.document_id == document_id)

        db_chunks = chunk_query.all()
        if not db_chunks:
            return []

        # In-memory document scoping fallback if SQL filtering was bypassed
        if document_ids:
            doc_id_set = set(document_ids)
            db_chunks = [c for c in db_chunks if getattr(c, "document_id", None) in doc_id_set]
        elif document_id:
            db_chunks = [c for c in db_chunks if getattr(c, "document_id", None) == document_id]

        if not db_chunks:
            return []

        # Prepare formatted chunk dicts for vector ranking
        chunk_records = []
        for c in db_chunks:
            meta = {}
            if c.chunk_metadata_json:
                try:
                    meta = json.loads(c.chunk_metadata_json)
                except Exception:
                    meta = {}
            chunk_records.append({
                "id": c.id,
                "document_id": c.document_id,
                "chunk_text": c.chunk_text or "",
                "metadata": meta
            })

        # Fetch slightly larger candidate set for hybrid re-ranking
        candidate_k = min(len(chunk_records), max(top_k * 2, 10))
        ranked_chunks = vector_store.search_chunks(query=query, chunks=chunk_records, top_k=candidate_k)

        if not hybrid_boost:
            results = ranked_chunks
        else:
            # Apply hybrid score fusion: 75% vector score + 25% lexical boost
            for chunk in ranked_chunks:
                raw_vector_score = chunk.get("score", 0.5)
                lex_boost = self._calculate_lexical_boost(query, chunk.get("chunk_text", ""))
                fused_score = min(0.99, round(raw_vector_score * 0.75 + lex_boost, 4))
                chunk["score"] = fused_score
                chunk["lexical_boost"] = lex_boost

            # Sort descending by fused score
            ranked_chunks.sort(key=lambda x: x.get("score", 0.0), reverse=True)
            results = ranked_chunks

        # Apply minimum score threshold if specified
        if min_score is not None:
            results = [c for c in results if c.get("score", 0.0) >= min_score]

        # Enforce per-document diversity cap if requested
        if max_per_document is not None and max_per_document > 0:
            diverse_results = []
            doc_counts: Dict[Any, int] = {}
            for c in results:
                did = c.get("document_id")
                cnt = doc_counts.get(did, 0)
                if cnt < max_per_document:
                    diverse_results.append(c)
                    doc_counts[did] = cnt + 1
            results = diverse_results

        final_results = results[:top_k]
        for chunk in final_results:
            c_text = chunk.get("chunk_text", "")
            chunk["matched_terms"] = self._extract_matched_terms(query, c_text)
            chunk["snippet"] = self.highlight_snippet(query, c_text)

        return final_results


context_retriever = ContextRetriever()

