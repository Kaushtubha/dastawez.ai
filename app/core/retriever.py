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

    @staticmethod
    def _calculate_lexical_boost(query: str, chunk_text: str) -> float:
        """Computes lexical boost based on exact query phrase and identifier overlap."""
        if not query or not chunk_text:
            return 0.0

        query_lower = query.lower()
        chunk_lower = chunk_text.lower()

        # 1. Exact full-query phrase match receives high bonus
        if len(query_lower) > 5 and query_lower in chunk_lower:
            return 0.35

        # 2. Key identifier & alphanumeric terms (excluding common stop words)
        stop_words = {
            "what", "which", "when", "where", "who", "whom", "this", "that", "these",
            "those", "have", "from", "with", "about", "under", "over", "into", "the",
            "for", "and", "are", "can", "how", "why", "all", "any"
        }
        all_terms = set(re.findall(r"\b[A-Za-z0-9_.-]{3,}\b", query_lower))
        significant_terms = all_terms - stop_words
        if not significant_terms:
            return 0.0

        matches = sum(1 for term in significant_terms if term in chunk_lower)
        ratio = matches / len(significant_terms)
        return round(ratio * 0.25, 3)

    def retrieve(
        self,
        db: Session,
        query: str,
        document_id: Optional[int] = None,
        document_ids: Optional[List[int]] = None,
        top_k: int = 5,
        hybrid_boost: bool = True,
        min_score: Optional[float] = None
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

        return results[:top_k]


context_retriever = ContextRetriever()

