import json
import shutil
from typing import Dict, Any
from collections import Counter
from pathlib import Path
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.config import settings
from app.db.vector_store import vector_store
from app.db.metadata import get_db, Document, Chunk
from app.ingestion.chunker import calculate_readability

router = APIRouter()


@router.get("/analytics/overview", summary="Get Aggregated Catalog Analytics")
def get_catalog_analytics_overview(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Computes system-wide catalog metrics including format distribution,
    total chunks, storage utilization, and average processing speed.
    """
    total_docs = db.query(Document).count()
    total_chunks = db.query(Chunk).count()

    docs = db.query(Document).all()

    # Format distribution
    format_counts: Dict[str, int] = Counter()
    total_bytes = 0
    processing_durations = []

    for d in docs:
        ext = (d.file_type or "unknown").lower().strip()
        format_counts[ext] += 1
        if d.file_size:
            total_bytes += d.file_size
        if d.processing_duration_ms:
            processing_durations.append(d.processing_duration_ms)

    avg_duration_ms = (
        round(sum(processing_durations) / len(processing_durations), 1)
        if processing_durations else 0.0
    )
    avg_chunks_per_doc = (
        round(total_chunks / max(1, total_docs), 1)
        if total_docs else 0.0
    )

    return {
        "total_documents": total_docs,
        "total_chunks": total_chunks,
        "format_distribution": dict(format_counts),
        "storage": {
            "total_bytes": total_bytes,
            "total_kb": round(total_bytes / 1024, 2),
            "total_mb": round(total_bytes / (1024 * 1024), 2)
        },
        "performance": {
            "avg_chunks_per_doc": avg_chunks_per_doc,
            "avg_processing_duration_ms": avg_duration_ms,
            "samples_measured": len(processing_durations)
        },
        "vector_cache": vector_store.get_cache_stats()
    }


@router.get("/analytics/throughput", summary="Get Ingestion Velocity and Storage Headroom")
def get_ingestion_throughput(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Measures processing velocity (MB/s and chunks/s), granularity ratios,
    and filesystem disk storage headroom.
    """
    docs = db.query(Document).all()
    total_chunks = db.query(Chunk).count()

    total_bytes = sum(d.file_size or 0 for d in docs)
    total_duration_ms = sum(d.processing_duration_ms or 0 for d in docs)
    total_duration_sec = total_duration_ms / 1000.0

    total_mb = total_bytes / (1024 * 1024)
    mb_per_sec = round(total_mb / max(0.001, total_duration_sec), 2) if total_duration_sec > 0 else 0.0
    chunks_per_sec = round(total_chunks / max(0.001, total_duration_sec), 1) if total_duration_sec > 0 else 0.0
    chunks_per_mb = round(total_chunks / max(0.001, total_mb), 1) if total_mb > 0 else 0.0

    # Disk headroom evaluation
    upload_path = settings.UPLOAD_FOLDER if settings.UPLOAD_FOLDER.exists() else Path(".")
    try:
        usage = shutil.disk_usage(upload_path)
        disk_free_gb = round(usage.free / (1024 ** 3), 2)
        disk_total_gb = round(usage.total / (1024 ** 3), 2)
        disk_free_pct = round((usage.free / max(1, usage.total)) * 100, 1)
    except Exception:
        disk_free_gb = 0.0
        disk_total_gb = 0.0
        disk_free_pct = 100.0

    health_status = "Optimal" if disk_free_pct > 20 else ("Healthy" if disk_free_pct > 10 else "Constrained")

    return {
        "status": health_status,
        "metrics": {
            "total_documents": len(docs),
            "total_chunks": total_chunks,
            "total_size_mb": round(total_mb, 2),
            "total_processing_time_sec": round(total_duration_sec, 2),
            "velocity_mb_per_second": mb_per_sec,
            "velocity_chunks_per_second": chunks_per_sec,
            "granularity_chunks_per_mb": chunks_per_mb
        },
        "storage_headroom": {
            "free_space_gb": disk_free_gb,
            "total_space_gb": disk_total_gb,
            "free_percentage": disk_free_pct,
            "max_single_upload_mb": round(settings.MAX_UPLOAD_SIZE / (1024 * 1024), 1)
        }
    }


@router.post("/analytics/cache/clear", summary="Clear Query Vector Cache")
def clear_vector_query_cache() -> Dict[str, Any]:
    """Flushes the in-memory query vector cache and returns pre/post cache telemetry."""
    before_stats = vector_store.get_cache_stats()
    cleared_count = before_stats.get("cached_entries", 0)
    vector_store.clear_cache()
    after_stats = vector_store.get_cache_stats()

    return {
        "success": True,
        "cleared_entries": cleared_count,
        "before": before_stats,
        "after": after_stats,
        "message": f"Cleared {cleared_count} cached query vector entries."
    }


@router.get("/analytics/readability", summary="Get Corpus Readability and Complexity Distribution")
def get_corpus_readability_breakdown(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Aggregates Flesch Reading Ease, lexical diversity, and complexity tier distribution
    across indexed document chunks.
    """
    chunks = db.query(Chunk).all()
    if not chunks:
        return {
            "total_chunks_analyzed": 0,
            "avg_reading_ease": 0.0,
            "avg_lexical_diversity": 0.0,
            "complexity_distribution": {}
        }

    reading_scores = []
    diversities = []
    tier_counts: Dict[str, int] = Counter()

    for c in chunks:
        meta = {}
        if c.chunk_metadata_json:
            try:
                meta = json.loads(c.chunk_metadata_json)
            except Exception:
                meta = {}

        if "reading_ease" in meta and "complexity_level" in meta:
            score = float(meta["reading_ease"])
            div = float(meta.get("lexical_diversity", 0.5))
            level = str(meta["complexity_level"])
        else:
            res = calculate_readability(c.chunk_text or "")
            score = res["reading_ease"]
            div = res["lexical_diversity"]
            level = res["level"]

        reading_scores.append(score)
        diversities.append(div)
        tier_counts[level] += 1

    return {
        "total_chunks_analyzed": len(chunks),
        "avg_reading_ease": round(sum(reading_scores) / len(reading_scores), 1),
        "avg_lexical_diversity": round(sum(diversities) / len(diversities), 3),
        "complexity_distribution": dict(tier_counts)
    }
