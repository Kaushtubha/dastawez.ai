import json
import time
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.db.metadata import get_db, get_document_by_id, get_documents, get_chunks_by_document
from app.core.agent import ask_question
from app.ingestion.chunker import compute_chunk_metrics

router = APIRouter()

class SourceCitation(BaseModel):
    chunk_id: Optional[int] = None
    filename: str
    page_number: int
    element_type: str
    score: float
    excerpt: str

class AskRequest(BaseModel):
    question: str = Field(
        ...,
        min_length=2,
        max_length=1500,
        description="The natural language question to ask against document context.",
        examples=["What are the termination clauses in this agreement?"]
    )
    document_id: Optional[int] = Field(
        None,
        gt=0,
        description="Optional unique identifier of the document to scope the query."
    )
    document_ids: Optional[List[int]] = Field(
        None,
        description="Optional list of document IDs to scope the query across a subset of documents."
    )
    min_confidence: Optional[float] = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Optional minimum retrieval confidence threshold."
    )
    top_k: int = Field(
        4,
        ge=1,
        le=12,
        description="Maximum number of ranked context chunks to retrieve."
    )
    max_tokens: int = Field(
        2500,
        ge=250,
        le=8000,
        description="Maximum prompt context token budget."
    )

    @field_validator("question")
    @classmethod
    def validate_non_empty(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Question cannot be blank or contain only whitespace.")
        return clean

class AskResponse(BaseModel):
    question: str
    answer: str
    confidence: float = Field(..., ge=0.0, le=1.0, description="Calculated confidence score between 0.0 and 1.0.")
    sources: List[Dict[str, Any]]
    guardrail_blocked: Optional[bool] = Field(False, description="Whether guardrails flagged and blocked an adversarial query.")
    prompt_chunks_used: Optional[int] = Field(0, description="Count of context chunks fitted within prompt token budget.")
    pii_redacted_count: Optional[int] = Field(0, description="Count of PII/secret entities redacted from input and output.")

def _validate_document_scope(
    db: Session,
    document_id: Optional[int],
    document_ids: Optional[List[int]]
) -> None:
    """Validates optional document_id and document_ids filters exist in the database."""
    if document_id and not get_document_by_id(db, document_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document with ID {document_id} not found."
        )
    if document_ids:
        for did in document_ids:
            if not get_document_by_id(db, did):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Document with ID {did} not found."
                )


def _format_ask_payload(question: str, result: Dict[str, Any]) -> Dict[str, Any]:
    """Formats raw AIAgent output into a standardized AskResponse dict."""
    return {
        "question": question,
        "answer": result["answer"],
        "confidence": result["confidence"],
        "sources": result["sources"],
        "guardrail_blocked": result.get("guardrail_blocked", False),
        "prompt_chunks_used": result.get("prompt_chunks_used", len(result.get("sources", []))),
        "pii_redacted_count": result.get("pii_redacted_count", 0)
    }


@router.post("/ask", response_model=AskResponse, summary="Query Document Context")
def ask_document_endpoint(
    req: AskRequest,
    db: Session = Depends(get_db)
):
    """
    Submits a natural language query against indexed document chunks.
    Returns synthesized answer, attribution citations, and confidence scoring.
    """
    _validate_document_scope(db, req.document_id, req.document_ids)
    result = ask_question(
        db=db,
        question=req.question,
        document_id=req.document_id,
        document_ids=req.document_ids,
        min_confidence=req.min_confidence,
        top_k=req.top_k,
        max_tokens=req.max_tokens
    )
    return _format_ask_payload(req.question, result)


class BatchAskRequest(BaseModel):
    questions: List[str] = Field(
        ...,
        min_length=1,
        max_length=10,
        description="List of 1 to 10 natural language questions to evaluate in batch."
    )
    document_id: Optional[int] = Field(None, gt=0)
    document_ids: Optional[List[int]] = None
    min_confidence: Optional[float] = Field(None, ge=0.0, le=1.0)
    top_k: int = Field(4, ge=1, le=12)
    max_tokens: int = Field(2500, ge=250, le=8000)


@router.post("/ask/batch", summary="Batch Query Document Context")
def batch_ask_document_endpoint(
    req: BatchAskRequest,
    db: Session = Depends(get_db)
):
    """
    Processes multiple questions sequentially against the same document scope
    and returns aggregated Q&A responses along with total elapsed latency.
    """
    _validate_document_scope(db, req.document_id, req.document_ids)
    t0 = time.perf_counter()
    results = []
    for raw_q in req.questions:
        clean_q = raw_q.strip()
        if len(clean_q) < 2:
            results.append({
                "question": raw_q,
                "answer": "Please provide a valid question of at least 2 characters.",
                "confidence": 0.0,
                "sources": [],
                "guardrail_blocked": False,
                "prompt_chunks_used": 0,
                "pii_redacted_count": 0
            })
            continue

        res = ask_question(
            db=db,
            question=clean_q,
            document_id=req.document_id,
            document_ids=req.document_ids,
            min_confidence=req.min_confidence,
            top_k=req.top_k,
            max_tokens=req.max_tokens
        )
        results.append(_format_ask_payload(clean_q, res))

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "total_questions": len(req.questions),
        "elapsed_ms": elapsed_ms,
        "results": results
    }

@router.get("/analysis/{id}", summary="Get Document Analysis for Chart.js")
def get_document_analysis(id: int, db: Session = Depends(get_db)):
    """Retrieves document analysis and chart metrics formatted for Chart.js."""
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    
    doc_dict = doc.to_dict()
    analysis = doc_dict.get("metadata", {}).get("analysis", {})
    
    element_types = analysis.get("element_types", {})
    keywords = analysis.get("word_frequency", {})

    chart_element_distribution = {
        "labels": list(element_types.keys()),
        "datasets": [
            {
                "label": "Element Count",
                "data": list(element_types.values()),
                "backgroundColor": [
                    "rgba(102, 126, 234, 0.8)",
                    "rgba(240, 147, 251, 0.8)",
                    "rgba(79, 172, 254, 0.8)",
                    "rgba(0, 242, 254, 0.8)"
                ]
            }
        ]
    }

    chart_keyword_frequency = {
        "labels": list(keywords.keys()),
        "datasets": [
            {
                "label": "Occurrences",
                "data": list(keywords.values()),
                "backgroundColor": "rgba(102, 126, 234, 0.75)",
                "borderColor": "#667eea",
                "borderWidth": 1
            }
        ]
    }

    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "analysis": analysis,
        "charts": {
            "element_distribution": chart_element_distribution,
            "keyword_frequency": chart_keyword_frequency
        }
    }

@router.get("/stats/{id}", summary="Get Document Summary Statistics")
def get_document_stats(id: int, db: Session = Depends(get_db)):
    """Retrieves document statistics summary."""
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    
    doc_dict = doc.to_dict()
    analysis = doc_dict.get("metadata", {}).get("analysis", {})
    total_chars = analysis.get("total_text_length", 0)
    word_count = total_chars // 5
    reading_time_min = max(1, round(word_count / 200))

    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "file_size": doc.file_size,
        "total_pages": analysis.get("total_pages", 1),
        "total_elements": analysis.get("total_elements", 0),
        "total_chunks": doc_dict.get("metadata", {}).get("chunks_added", 0),
        "estimated_word_count": word_count,
        "estimated_reading_time_minutes": reading_time_min,
        "upload_date": doc.upload_date.isoformat() if doc.upload_date else None
    }

@router.get("/documents/{id}/summary", summary="Generate Automated Executive Document Summary")
def get_document_executive_summary(id: int, db: Session = Depends(get_db)):
    """
    Synthesizes an automated executive summary and highlights for an ingested document.
    """
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document with ID {id} not found."
        )

    doc_dict = doc.to_dict()
    meta = doc_dict.get("metadata", {})
    analysis = meta.get("analysis", {})
    chunks = meta.get("chunks", [])
    keywords = list(analysis.get("word_frequency", {}).keys())[:6]

    total_chars = analysis.get("total_text_length", 0)
    word_count = total_chars // 5
    reading_time = max(1, round(word_count / 200))
    element_types = analysis.get("element_types", {})

    # Generate synthesis highlights from initial chunks
    highlights = []
    for c in chunks[:5]:
        txt = (c.get("text") or c.get("content") or "").strip()
        if txt and len(txt) > 20:
            snippet = txt[:160] + "..." if len(txt) > 160 else txt
            highlights.append(snippet)

    if not highlights:
        highlights = [f"Processed document containing {analysis.get('total_elements', 0)} layout elements across {analysis.get('total_pages', 1)} page(s)."]

    exec_summary = (
        f"Document '{doc.filename}' ({doc.file_type or 'unspecified'}) comprises "
        f"{analysis.get('total_pages', 1)} page(s) and {analysis.get('total_elements', 0)} parsed layout elements. "
        f"Primary structural elements include: {', '.join(f'{k} ({v})' for k, v in element_types.items()) or 'standard text blocks'}. "
        f"Estimated content volume is approximately {word_count} words (~{reading_time} min read)."
    )

    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "file_type": doc.file_type,
        "executive_summary": exec_summary,
        "key_takeaways": highlights,
        "key_topics": keywords,
        "metrics": {
            "total_pages": analysis.get("total_pages", 1),
            "total_elements": analysis.get("total_elements", 0),
            "total_chunks": len(chunks),
            "estimated_word_count": word_count,
            "estimated_reading_time_minutes": reading_time
        }
    }


@router.get("/documents/{id}/outline", summary="Get Document Table of Contents and Readability Metrics")
def get_document_outline(id: int, db: Session = Depends(get_db)):
    """
    Returns extracted structural headings (Table of Contents), embedded document properties,
    and aggregated chunk readability & lexical complexity metrics.
    """
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document with ID {id} not found."
        )

    doc_dict = doc.to_dict()
    meta = doc_dict.get("metadata", {})
    analysis = meta.get("analysis", {})
    outline = analysis.get("outline", [])

    db_chunks = get_chunks_by_document(db, id)
    chunk_dicts = [
        {"chunk_text": c.chunk_text or "", "chunk_metadata_json": c.chunk_metadata_json}
        for c in db_chunks
    ]
    readability_summary = compute_chunk_metrics(chunk_dicts)

    # Fallback: derive outline headings from chunk metadata if legacy doc lacks precomputed outline
    if not outline and db_chunks:
        seen_headings = set()
        for idx, c in enumerate(db_chunks):
            c_meta = {}
            if c.chunk_metadata_json:
                try:
                    c_meta = json.loads(c.chunk_metadata_json)
                except Exception:
                    c_meta = {}
            heading = (c_meta.get("section_heading") or "").strip()
            if heading and heading.lower() not in seen_headings:
                seen_headings.add(heading.lower())
                outline.append({
                    "index": len(outline) + 1,
                    "chunk_index": idx,
                    "title": heading,
                    "level": 1,
                    "page_number": c_meta.get("page_number", 1),
                    "element_type": c_meta.get("element_type", "Title")
                })

    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "total_pages": analysis.get("total_pages", 1),
        "sections_count": len(outline),
        "outline": outline,
        "document_properties": analysis.get("document_properties", {}),
        "readability": readability_summary
    }

