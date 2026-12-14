import os
import io
import re
import csv
import json
import time
import shutil
import hashlib
import zipfile
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, status, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.db.metadata import (
    get_db,
    create_document,
    get_documents,
    get_document_by_id,
    get_document_by_hash,
    delete_document,
    create_chunk,
    get_chunks_by_document,
    Chunk
)
from app.ingestion.parser import parse_document, sanitize_filename, WINDOWS_RESERVED_NAMES
from app.ingestion.chunker import create_chunks
from app.db.vector_store import vector_store


router = APIRouter()

@router.post("/upload-docs", summary="Upload & Process Document")
async def upload_document(
    file: UploadFile = File(...),
    force_reindex: bool = Query(False, description="Force re-indexing even if identical SHA-256 hash exists"),
    deduplicate_chunks: bool = Query(False, description="Remove duplicate boilerplate chunks during indexing"),
    db: Session = Depends(get_db)
):
    """Uploads, hashes (SHA-256), parses, segments into chunks, and indexes a document."""
    start_time = time.perf_counter()
    raw_filename = file.filename or "uploaded_document.pdf"
    filename = sanitize_filename(raw_filename)
    ext = Path(filename).suffix.lower().lstrip(".")

    if ext not in settings.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'. Supported formats: {', '.join(settings.ALLOWED_EXTENSIONS)}"
        )

    settings.UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    destination_path = settings.UPLOAD_FOLDER / filename

    try:
        with open(destination_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to save file: {str(e)}"
        )
    finally:
        file.file.close()

    file_size = os.path.getsize(destination_path)
    if file_size == 0:
        if os.path.exists(destination_path):
            os.remove(destination_path)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty (0 bytes)."
        )

    if file_size > settings.MAX_UPLOAD_SIZE:
        if os.path.exists(destination_path):
            os.remove(destination_path)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File exceeds maximum allowed size ({settings.MAX_UPLOAD_SIZE // (1024*1024)} MB)"
        )

    # Magic byte signature sniffing & integrity verification
    from app.ingestion.parser import DocumentParser
    is_valid_format, validation_reason = DocumentParser.validate_magic_bytes(str(destination_path), filename)
    if not is_valid_format:
        if os.path.exists(destination_path):
            os.remove(destination_path)
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Invalid file payload: {validation_reason}"
        )

    # Cryptographic SHA-256 Checksum Calculation
    hasher = hashlib.sha256()
    with open(destination_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    checksum = hasher.hexdigest()

    # Deduplication check
    existing_doc = get_document_by_hash(db, checksum)
    if existing_doc and not force_reindex:
        # Remove newly written redundant duplicate payload if stored under another filename
        if existing_doc.file_path and str(destination_path) != str(existing_doc.file_path):
            if os.path.exists(destination_path):
                os.remove(destination_path)
        return {
            "success": True,
            "deduplicated": True,
            "message": "Existing document recognized via SHA-256 fingerprint; returned cached indexing.",
            "document_id": existing_doc.id,
            "filename": existing_doc.filename,
            "file_size": existing_doc.file_size,
            "checksum_sha256": checksum,
            "analysis": existing_doc.to_dict().get("metadata", {}).get("analysis", {})
        }

    try:
        parsed_result = parse_document(str(destination_path), filename)
        elements = parsed_result.get("elements", [])
        analysis = parsed_result.get("analysis", {})

        chunks_data = create_chunks(elements, filename, deduplicate=deduplicate_chunks)

        doc_metadata = {
            "chunks_added": len(chunks_data),
            "upload_timestamp": None,
            "analysis": analysis
        }

        processing_duration_ms = int((time.perf_counter() - start_time) * 1000)

        db_doc = create_document(
            db=db,
            filename=filename,
            file_path=str(destination_path),
            file_type=f".{ext}",
            file_size=file_size,
            metadata_json=json.dumps(doc_metadata),
            checksum_sha256=checksum,
            processing_duration_ms=processing_duration_ms,
            status="processed"
        )

        for c in chunks_data:
            create_chunk(
                db=db,
                document_id=db_doc.id,
                chunk_text=c["chunk_text"],
                chunk_metadata_json=c["chunk_metadata_json"]
            )

        vector_store.clear_cache()

        return {
            "success": True,
            "deduplicated": False,
            "message": "Document uploaded and analyzed successfully",
            "document_id": db_doc.id,
            "filename": filename,
            "file_size": file_size,
            "checksum_sha256": checksum,
            "processing_duration_ms": processing_duration_ms,
            "total_elements": len(elements),
            "chunks_count": len(chunks_data),
            "analysis": analysis
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Document processing failed: {str(e)}"
        )


@router.get("/document-history", summary="List All Ingested Documents")
def list_documents(
    include_archived: bool = Query(False, description="Whether to include soft-deleted/archived documents"),
    db: Session = Depends(get_db)
):
    """Retrieves all uploaded documents with metadata & statistics."""
    docs = get_documents(db, include_archived=include_archived)
    return {
        "total": len(docs),
        "include_archived": include_archived,
        "documents": [doc.to_dict() for doc in docs]
    }


@router.get("/documents/search", summary="Search Document Catalog and Content")
def search_documents_catalog(
    q: Optional[str] = Query(None, description="Search keyword against filename and extracted text"),
    file_type: Optional[str] = Query(None, description="Optional extension filter (e.g. pdf, docx, txt, md)"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """
    Performs server-side filtered search across ingested document catalog and chunk texts.
    """
    from app.db.metadata import Document
    query_builder = db.query(Document)

    if file_type:
        clean_ext = file_type.lower().strip().lstrip(".")
        query_builder = query_builder.filter(Document.file_type.ilike(f"%{clean_ext}%"))

    if q and q.strip():
        term = q.strip()
        # Find document IDs that match filename or have chunks matching term
        matching_chunk_doc_ids = [
            row[0] for row in db.query(Chunk.document_id).filter(Chunk.chunk_text.ilike(f"%{term}%")).distinct().all()
        ]
        query_builder = query_builder.filter(
            (Document.filename.ilike(f"%{term}%")) | (Document.id.in_(matching_chunk_doc_ids))
        )

    total_count = query_builder.count()
    matching_docs = query_builder.order_by(Document.id.desc()).offset(offset).limit(limit).all()

    return {
        "query": q,
        "file_type_filter": file_type,
        "total": total_count,
        "limit": limit,
        "offset": offset,
        "documents": [d.to_dict() for d in matching_docs]
    }



@router.get("/documents/duplicates", summary="Detect Catalog Duplicate Documents")
def detect_duplicate_documents(db: Session = Depends(get_db)):
    """
    Identifies exact binary duplicates (matching SHA-256) across all stored documents
    and calculates reclaimable disk storage.
    """
    from collections import defaultdict
    all_docs = get_documents(db, limit=1000)
    hash_map = defaultdict(list)

    for d in all_docs:
        if d.checksum_sha256:
            hash_map[d.checksum_sha256].append(d)

    duplicate_groups = []
    reclaimable_bytes = 0

    for chk, docs_group in hash_map.items():
        if len(docs_group) > 1:
            size = docs_group[0].file_size or 0
            wasted = size * (len(docs_group) - 1)
            reclaimable_bytes += wasted
            duplicate_groups.append({
                "checksum_sha256": chk,
                "copies_count": len(docs_group),
                "file_size_bytes": size,
                "reclaimable_bytes": wasted,
                "documents": [
                    {"id": d.id, "filename": d.filename, "upload_date": d.upload_date.isoformat() if d.upload_date else None}
                    for d in docs_group
                ]
            })

    return {
        "duplicate_groups_count": len(duplicate_groups),
        "total_duplicate_documents": sum(g["copies_count"] for g in duplicate_groups),
        "total_reclaimable_bytes": reclaimable_bytes,
        "total_reclaimable_kb": round(reclaimable_bytes / 1024, 2),
        "groups": duplicate_groups
    }


class BulkStatusRequest(BaseModel):
    document_ids: List[int] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="List of document IDs to query in a single request"
    )


@router.post("/documents/bulk-status", summary="Get Bulk Document Statuses")
def get_bulk_document_status(req: BulkStatusRequest, db: Session = Depends(get_db)):
    """
    Returns processing status, chunk count, file size, and duration for multiple documents.
    """
    from app.db.metadata import Document
    queried_docs = db.query(Document).filter(Document.id.in_(req.document_ids)).all()
    found_map = {d.id: d for d in queried_docs}

    statuses = {}
    missing_ids = []

    for doc_id in req.document_ids:
        if doc_id in found_map:
            d = found_map[doc_id]
            chunks_count = len(d.chunks) if d.chunks else 0
            statuses[str(doc_id)] = {
                "id": d.id,
                "filename": d.filename,
                "status": d.status or "processed",
                "chunks_count": chunks_count,
                "file_size_bytes": d.file_size,
                "processing_duration_ms": d.processing_duration_ms,
                "is_archived": bool(d.is_archived),
                "error_message": d.error_message
            }
        else:
            missing_ids.append(doc_id)

    return {
        "requested_count": len(req.document_ids),
        "found_count": len(statuses),
        "statuses": statuses,
        "missing_ids": missing_ids
    }


@router.get("/documents/{id}", summary="Get Single Document Details")
def get_document_details(id: int, db: Session = Depends(get_db)):
    """Retrieves specific document details and chunk previews."""
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    
    chunks = get_chunks_by_document(db, id)
    doc_dict = doc.to_dict()
    doc_dict["chunks"] = [c.to_dict() for c in chunks[:50]]
    doc_dict["chunks_count"] = len(chunks)
    return doc_dict


@router.get("/documents/{id}/status", summary="Get Document Ingestion Status")
def get_document_status(id: int, db: Session = Depends(get_db)):
    """
    Retrieves processing lifecycle status, duration, chunk count, and health of an ingested document.
    """
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")

    chunks = get_chunks_by_document(db, id)
    doc_dict = doc.to_dict()
    analysis = doc_dict.get("metadata", {}).get("analysis", {})

    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "status": doc.status or "processed",
        "chunks_count": len(chunks),
        "total_elements": analysis.get("total_elements", 0),
        "total_pages": analysis.get("total_pages", 1),
        "file_size_bytes": doc.file_size,
        "checksum_sha256": doc.checksum_sha256,
        "processing_duration_ms": doc.processing_duration_ms,
        "error_message": doc.error_message,
        "upload_date": doc.upload_date.isoformat() if doc.upload_date else None
    }


@router.get("/documents/{id}/export", summary="Export Document Metadata & Chunks")
def export_document_data(
    id: int,
    format: str = Query("json", pattern="^(json|csv)$", description="Export format: json or csv"),
    db: Session = Depends(get_db)
):
    """Exports document structural metrics and text chunks as downloadable JSON or CSV."""
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    chunks = get_chunks_by_document(db, id)
    doc_dict = doc.to_dict()

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Chunk_ID", "Document_ID", "Filename", "Page_Number", "Element_Type", "Chunk_Size", "Chunk_Preview"])
        for c in chunks:
            c_dict = c.to_dict()
            meta = c_dict.get("metadata", {})
            clean_text = (c.chunk_text or "").replace("\n", " ").strip()
            writer.writerow([
                c_dict.get("id"),
                doc.id,
                doc.filename,
                meta.get("page_number", 1),
                meta.get("element_type", "NarrativeText"),
                meta.get("chunk_size", len(clean_text)),
                clean_text[:500]
            ])
        output.seek(0)
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=document_{id}_export.csv"}
        )

    export_payload = {
        "document": doc_dict,
        "total_chunks": len(chunks),
        "chunks": [c.to_dict() for c in chunks]
    }
    return Response(
        content=json.dumps(export_payload, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename=document_{id}_export.json"}
    )


class UpdateTagsRequest(BaseModel):
    tags: List[str] = Field(..., description="Array of category or organizational tags")


@router.patch("/documents/{id}/tags", summary="Update Document Category Tags")
def update_document_tags_endpoint(id: int, req: UpdateTagsRequest, db: Session = Depends(get_db)):
    """Assigns custom metadata tags (e.g. Legal, Finance, HR) to an existing document."""
    from app.db.metadata import update_document_tags
    updated_doc = update_document_tags(db, id, req.tags)
    if not updated_doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")

    return {
        "success": True,
        "document_id": updated_doc.id,
        "filename": updated_doc.filename,
        "tags": updated_doc.to_dict().get("metadata", {}).get("tags", []),
        "message": f"Updated tags for document #{id}"
    }


@router.get("/documents/tags/distribution", summary="Get Catalog Tag Distribution")
def get_tags_distribution_endpoint(
    include_archived: bool = Query(False, description="Include archived documents in tag metrics"),
    db: Session = Depends(get_db)
):
    """Returns frequency counts of organizational tags across ingested documents."""
    from app.db.metadata import get_tag_distribution
    return get_tag_distribution(db, include_archived=include_archived)


@router.get("/documents/{id}/chunks", summary="List Paginated Document Chunks")
def list_document_chunks(
    id: int,
    q: Optional[str] = Query(None, description="Optional case-insensitive filter across chunk text"),
    page: Optional[int] = Query(None, ge=1, description="Optional page number filter"),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """
    Retrieves paginated text chunks and spatial/readability metadata for a given document,
    with optional keyword and page filtering.
    """
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")

    all_chunks = get_chunks_by_document(db, id)
    filtered = []

    term = q.strip().lower() if q and q.strip() else None
    for c in all_chunks:
        c_dict = c.to_dict()
        c_meta = c_dict.get("metadata", {})
        if page is not None and c_meta.get("page_number") != page:
            continue
        if term and term not in (c_dict.get("chunk_text") or "").lower():
            continue
        filtered.append(c_dict)

    total = len(filtered)
    paginated = filtered[offset: offset + limit]

    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "total_chunks": len(all_chunks),
        "filtered_count": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(paginated)) < total,
        "chunks": paginated
    }


@router.get("/documents/{id}/integrity", summary="Verify Document File Checksum & Signature")
def verify_document_integrity_endpoint(id: int, db: Session = Depends(get_db)):
    """
    Runs a live cryptographic SHA-256 hash comparison, file size check, and magic-byte
    signature validation on the stored document payload.
    """
    from app.db.metadata import verify_document_checksum
    from app.ingestion.parser import DocumentParser

    report = verify_document_checksum(db, id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")

    doc = get_document_by_id(db, id)
    magic_valid = False
    magic_reason = "file_missing"
    if report["file_exists"] and doc and doc.file_path:
        magic_valid, magic_reason = DocumentParser.validate_magic_bytes(doc.file_path, doc.filename)

    report["magic_bytes_valid"] = magic_valid
    report["magic_bytes_reason"] = magic_reason
    report["healthy"] = bool(report["healthy"] and magic_valid)
    return report


@router.delete("/documents/{id}", summary="Delete Document and Chunks")
def remove_document(id: int, db: Session = Depends(get_db)):
    """Deletes a document and its associated chunks and storage file."""
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    
    if doc.file_path and os.path.exists(doc.file_path):
        try:
            os.remove(doc.file_path)
        except Exception:
            pass

    success = delete_document(db, id)
    if success:
        vector_store.clear_cache()
    return {"success": success, "message": f"Document {id} deleted successfully"}


@router.post("/documents/{id}/archive", summary="Soft-Delete Archive Document")
def archive_document_endpoint(id: int, db: Session = Depends(get_db)):
    """Soft-deletes a document and hides it from default history views without losing vector chunks."""
    from app.db.metadata import archive_document
    success = archive_document(db, id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")
    vector_store.clear_cache()
    return {"success": True, "message": f"Document #{id} successfully archived"}


@router.post("/documents/{id}/restore", summary="Restore Archived Document")
def restore_document_endpoint(id: int, db: Session = Depends(get_db)):
    """Restores an archived document back into active catalog views."""
    from app.db.metadata import restore_document
    success = restore_document(db, id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")
    vector_store.clear_cache()
    return {"success": True, "message": f"Document #{id} successfully restored"}


class BatchArchiveRequest(BaseModel):
    document_ids: List[int] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Array of document IDs to archive or restore."
    )
    archive: bool = Field(
        True,
        description="Set true to archive documents, false to restore them."
    )


@router.post("/documents/batch-archive", summary="Batch Archive or Restore Documents")
def batch_archive_documents_endpoint(req: BatchArchiveRequest, db: Session = Depends(get_db)):
    """
    Soft-archives or restores multiple documents in a single transaction,
    clearing query cache when active catalog membership changes.
    """
    from app.db.metadata import batch_set_archive_status
    result = batch_set_archive_status(db, req.document_ids, archive=req.archive)
    if result["updated_count"] > 0:
        vector_store.clear_cache()

    action_label = "archived" if req.archive else "restored"
    return {
        "success": True,
        **result,
        "message": f"Successfully {action_label} {result['updated_count']} document(s)."
    }


class BatchDeleteRequest(BaseModel):
    document_ids: List[int] = Field(
        ...,
        min_length=1,
        description="Array of document IDs to batch remove."
    )


@router.post("/documents/batch-delete", summary="Batch Delete Documents and Chunks")
def batch_remove_documents(req: BatchDeleteRequest, db: Session = Depends(get_db)):
    """
    Deletes multiple documents, their associated vector chunks, and filesystem assets in batch.
    """
    deleted_ids = []
    not_found_ids = []

    for doc_id in req.document_ids:
        doc = get_document_by_id(db, doc_id)
        if not doc:
            not_found_ids.append(doc_id)
            continue
        if doc.file_path and os.path.exists(doc.file_path):
            try:
                os.remove(doc.file_path)
            except Exception:
                pass
        delete_document(db, doc_id)
        deleted_ids.append(doc_id)

    if deleted_ids:
        vector_store.clear_cache()

    return {
        "success": True,
        "deleted_count": len(deleted_ids),
        "deleted_ids": deleted_ids,
        "not_found_ids": not_found_ids,
        "message": f"Successfully deleted {len(deleted_ids)} documents."
    }


@router.post("/documents/{id}/reindex", summary="Reprocess and Re-index Document")
def reindex_document(id: int, db: Session = Depends(get_db)):
    """
    Purges existing chunks and re-runs layout extraction and chunking pipeline on the stored document file.
    """
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    if not doc.file_path or not os.path.exists(doc.file_path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Original document payload not found on disk; cannot re-index."
        )

    start_time = time.perf_counter()
    parsed_result = parse_document(doc.file_path, doc.filename)
    elements = parsed_result.get("elements", [])
    analysis = parsed_result.get("analysis", {})

    chunks_data = create_chunks(elements, doc.filename)

    # Delete previous chunks
    db.query(Chunk).filter(Chunk.document_id == id).delete()

    for c in chunks_data:
        create_chunk(
            db=db,
            document_id=id,
            chunk_text=c["chunk_text"],
            chunk_metadata_json=c["chunk_metadata_json"]
        )

    duration_ms = int((time.perf_counter() - start_time) * 1000)
    meta = doc.to_dict().get("metadata", {})
    meta["analysis"] = analysis
    meta["chunks_added"] = len(chunks_data)
    meta["last_reindexed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    doc.metadata_json = json.dumps(meta)
    doc.processing_duration_ms = duration_ms
    doc.status = "processed"
    db.commit()
    db.refresh(doc)
    vector_store.clear_cache()

    return {
        "success": True,
        "message": f"Document {id} re-indexed successfully",
        "document_id": doc.id,
        "total_elements": len(elements),
        "chunks_count": len(chunks_data),
        "processing_duration_ms": duration_ms,
        "analysis": analysis
    }


class ExportArchiveRequest(BaseModel):
    document_ids: List[int] = Field(..., min_length=1, description="List of document IDs to bundle into zip archive")
    include_raw_files: bool = Field(True, description="Whether to include original uploaded file if available")


@router.post("/documents/export-archive", summary="Export Bulk Documents as Zip Archive")
def export_documents_archive(req: ExportArchiveRequest, db: Session = Depends(get_db)):
    """
    Bundles selected documents, their extracted chunk datasets, and original files into a downloadable ZIP archive.
    """
    zip_buffer = io.BytesIO()
    manifest_docs = []

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for doc_id in req.document_ids:
            doc = get_document_by_id(db, doc_id)
            if not doc:
                continue

            chunks = get_chunks_by_document(db, doc_id)
            folder_prefix = f"doc_{doc.id}_{Path(doc.filename).stem}/"

            # 1. Metadata JSON
            doc_dict = doc.to_dict()
            doc_dict["chunks_count"] = len(chunks)
            zf.writestr(f"{folder_prefix}metadata.json", json.dumps(doc_dict, indent=2))

            # 2. Chunks CSV
            csv_out = io.StringIO()
            writer = csv.writer(csv_out)
            writer.writerow(["Chunk_ID", "Document_ID", "Page_Number", "Element_Type", "Chunk_Text"])
            for c in chunks:
                c_meta = json.loads(c.chunk_metadata_json) if c.chunk_metadata_json else {}
                writer.writerow([
                    c.id,
                    doc.id,
                    c_meta.get("page_number", 1),
                    c_meta.get("element_type", "Text"),
                    (c.chunk_text or "").replace("\n", " ")
                ])
            zf.writestr(f"{folder_prefix}chunks.csv", csv_out.getvalue())

            # 3. Raw file payload if requested
            if req.include_raw_files and doc.file_path and os.path.exists(doc.file_path):
                zf.write(doc.file_path, arcname=f"{folder_prefix}original_{doc.filename}")

            manifest_docs.append({
                "id": doc.id,
                "filename": doc.filename,
                "chunks_count": len(chunks)
            })

        # Manifest
        manifest = {
            "archive_generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "total_documents": len(manifest_docs),
            "documents": manifest_docs
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))

    zip_buffer.seek(0)
    return Response(
        content=zip_buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=dastawez_export_archive.zip"}
    )


@router.get("/documents/{id}/export/csv", summary="Export Document Chunks as CSV")
def export_document_csv(id: int, db: Session = Depends(get_db)):
    """
    Exports all extracted text chunks and spatial metadata for a single document as a downloadable CSV.
    """
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")

    chunks = get_chunks_by_document(db, id)
    csv_out = io.StringIO()
    writer = csv.writer(csv_out)
    writer.writerow(["chunk_id", "document_id", "page_number", "element_type", "section_heading", "word_count", "chunk_text"])

    for c in chunks:
        c_meta = json.loads(c.chunk_metadata_json) if c.chunk_metadata_json else {}
        writer.writerow([
            c.id,
            doc.id,
            c_meta.get("page_number", 1),
            c_meta.get("element_type", "NarrativeText"),
            c_meta.get("section_heading", ""),
            c_meta.get("word_count", len((c.chunk_text or "").split())),
            (c.chunk_text or "").replace("\r\n", " ").replace("\n", " ")
        ])

    clean_stem = Path(doc.filename).stem
    return Response(
        content=csv_out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{clean_stem}_chunks.csv"'}
    )


@router.get("/documents/{id}/export/markdown", summary="Export Document as Reconstructed Markdown")
def export_document_markdown(id: int, db: Session = Depends(get_db)):
    """
    Reconstructs document structure into clean Markdown with metadata frontmatter and sections.
    """
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")

    chunks = get_chunks_by_document(db, id)
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    md_lines = [
        "---",
        f"title: \"{doc.filename}\"",
        f"document_id: {doc.id}",
        f"file_type: \"{doc.file_type}\"",
        f"file_size_bytes: {doc.file_size}",
        f"total_chunks: {len(chunks)}",
        f"checksum_sha256: \"{doc.checksum_sha256 or 'N/A'}\"",
        f"exported_at: \"{timestamp}\"",
        "---",
        "",
        f"# {doc.filename}",
        ""
    ]

    for idx, c in enumerate(chunks, 1):
        c_meta = json.loads(c.chunk_metadata_json) if c.chunk_metadata_json else {}
        heading = c_meta.get("section_heading")
        page = c_meta.get("page_number", 1)
        el_type = c_meta.get("element_type", "Text")

        if heading:
            md_lines.append(f"## {heading}")
        else:
            md_lines.append(f"### Section {idx} (Page {page} • {el_type})")

        md_lines.append("")
        md_lines.append(c.chunk_text or "")
        md_lines.append("")

    clean_stem = Path(doc.filename).stem
    return Response(
        content="\n".join(md_lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{clean_stem}_reconstructed.md"'}
    )


@router.get("/documents/{id}/export/jsonl", summary="Export Document Chunks as JSON Lines (JSONL)")
def export_document_jsonl(id: int, db: Session = Depends(get_db)):
    """
    Exports all extracted text chunks and associated metadata in JSON Lines format (.jsonl)
    for downstream RAG pipelines, dataset training, and fine-tuning.
    """
    doc = get_document_by_id(db, id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{id} not found")

    chunks = get_chunks_by_document(db, id)
    lines = []
    for c in chunks:
        c_meta = json.loads(c.chunk_metadata_json) if c.chunk_metadata_json else {}
        record = {
            "chunk_id": c.id,
            "document_id": doc.id,
            "filename": doc.filename,
            "page_number": c_meta.get("page_number", 1),
            "element_type": c_meta.get("element_type", "NarrativeText"),
            "section_heading": c_meta.get("section_heading", ""),
            "word_count": len((c.chunk_text or "").split()),
            "chunk_text": c.chunk_text or "",
            "checksum_sha256": doc.checksum_sha256
        }
        lines.append(json.dumps(record, ensure_ascii=False))

    clean_stem = Path(doc.filename).stem
    return Response(
        content="\n".join(lines) + ("\n" if lines else ""),
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{clean_stem}_dataset.jsonl"'}
    )


class CompareDocumentsRequest(BaseModel):
    doc_id_a: int = Field(..., description="First document ID for comparison")
    doc_id_b: int = Field(..., description="Second document ID for comparison")


@router.post("/documents/compare", summary="Compare Two Documents Semantically")
def compare_documents(req: CompareDocumentsRequest, db: Session = Depends(get_db)):
    """
    Computes semantic similarity, structural deltas, and keyword divergence between two documents.
    """
    doc_a = get_document_by_id(db, req.doc_id_a)
    doc_b = get_document_by_id(db, req.doc_id_b)

    if not doc_a:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{req.doc_id_a} not found")
    if not doc_b:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{req.doc_id_b} not found")

    chunks_a = get_chunks_by_document(db, doc_a.id)
    chunks_b = get_chunks_by_document(db, doc_b.id)

    text_a = " ".join([c.chunk_text or "" for c in chunks_a]).strip()
    text_b = " ".join([c.chunk_text or "" for c in chunks_b]).strip()

    similarity_score = 1.0 if doc_a.id == doc_b.id else 0.0

    if text_a and text_b:
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.metrics.pairwise import cosine_similarity
            vec = TfidfVectorizer(stop_words="english", max_features=1000)
            tfidf_mat = vec.fit_transform([text_a, text_b])
            cos_sim = cosine_similarity(tfidf_mat[0:1], tfidf_mat[1:2])[0][0]
            similarity_score = round(float(cos_sim), 4)
        except Exception:
            similarity_score = 0.5
    elif not text_a and not text_b:
        similarity_score = 1.0

    import re
    words_a = set(re.findall(r"\b[a-zA-Z]{4,}\b", text_a.lower()))
    words_b = set(re.findall(r"\b[a-zA-Z]{4,}\b", text_b.lower()))

    shared_kw = sorted(list(words_a & words_b))[:10]
    unique_a = sorted(list(words_a - words_b))[:8]
    unique_b = sorted(list(words_b - words_a))[:8]

    meta_a = json.loads(doc_a.metadata_json) if doc_a.metadata_json else {}
    meta_b = json.loads(doc_b.metadata_json) if doc_b.metadata_json else {}

    elements_a = meta_a.get("analysis", {}).get("total_elements", len(chunks_a))
    elements_b = meta_b.get("analysis", {}).get("total_elements", len(chunks_b))

    similarity_pct = round(similarity_score * 100, 1)

    if similarity_pct >= 85:
        summary_text = f"High semantic equivalence ({similarity_pct}%). Documents share substantial structure and phrasing."
    elif similarity_pct >= 50:
        summary_text = f"Moderate semantic overlap ({similarity_pct}%). Documents share related subject matter with distinct sections."
    else:
        summary_text = f"Low semantic correlation ({similarity_pct}%). Documents cover divergent topics or formats."

    return {
        "similarity_score": similarity_score,
        "similarity_percentage": similarity_pct,
        "document_a": {
            "id": doc_a.id,
            "filename": doc_a.filename,
            "file_type": doc_a.file_type,
            "file_size": doc_a.file_size,
            "chunks_count": len(chunks_a),
            "elements_count": elements_a
        },
        "document_b": {
            "id": doc_b.id,
            "filename": doc_b.filename,
            "file_type": doc_b.file_type,
            "file_size": doc_b.file_size,
            "chunks_count": len(chunks_b),
            "elements_count": elements_b
        },
        "deltas": {
            "file_size_delta": (doc_b.file_size or 0) - (doc_a.file_size or 0),
            "chunks_delta": len(chunks_b) - len(chunks_a),
            "elements_delta": elements_b - elements_a
        },
        "vocabulary": {
            "shared_keywords": shared_kw,
            "unique_to_a": unique_a,
            "unique_to_b": unique_b
        },
        "summary": summary_text
    }


class CompareMatrixRequest(BaseModel):
    document_ids: List[int] = Field(
        ...,
        min_length=2,
        max_length=12,
        description="List of 2 to 12 document IDs for pairwise similarity matrix comparison"
    )


@router.post("/documents/compare-matrix", summary="Compute Multi-Document Similarity Matrix")
def compare_documents_matrix(req: CompareMatrixRequest, db: Session = Depends(get_db)):
    """
    Computes an NxN pairwise lexical Jaccard similarity matrix across a set of documents.
    """
    unique_ids = list(dict.fromkeys(req.document_ids))
    if len(unique_ids) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide at least 2 distinct document IDs."
        )

    docs_vocab = {}
    doc_records = []
    for did in unique_ids:
        doc = get_document_by_id(db, did)
        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Document #{did} not found")
        chunks = get_chunks_by_document(db, did)
        combined = " ".join(c.chunk_text or "" for c in chunks).lower()
        docs_vocab[did] = set(re.findall(r"\b[a-zA-Z0-9]{4,}\b", combined))
        doc_records.append({"id": did, "filename": doc.filename, "chunks_count": len(chunks)})

    matrix = {}
    for id_a in unique_ids:
        row = {}
        va = docs_vocab[id_a]
        for id_b in unique_ids:
            if id_a == id_b:
                row[str(id_b)] = 1.0
                continue
            vb = docs_vocab[id_b]
            union_len = len(va | vb)
            score = round(len(va & vb) / union_len, 4) if union_len > 0 else 0.0
            row[str(id_b)] = score
        matrix[str(id_a)] = row

    return {
        "documents": doc_records,
        "matrix": matrix
    }





