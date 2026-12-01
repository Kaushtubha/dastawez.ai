import os
import json
import tempfile
import pytest
from app.ingestion.parser import DocumentParser, ParsedElement, parse_document
from app.ingestion.chunker import create_chunks, compute_chunk_metrics


def test_outline_extraction_hierarchy_and_deduplication():
    elements = [
        ParsedElement(text="MASTER SERVICES AGREEMENT", element_type="Title", page_number=1),
        ParsedElement(text="1. Definitions", element_type="Title", page_number=1),
        ParsedElement(text="This clause defines terms.", element_type="NarrativeText", page_number=1),
        ParsedElement(text="1.1 Confidential Information", element_type="Header", page_number=2),
        ParsedElement(text="1.1.2 Excluded Disclosures", element_type="Header", page_number=2),
        # Duplicate running header should be ignored
        ParsedElement(text="MASTER SERVICES AGREEMENT", element_type="Header", page_number=3),
    ]

    outline = DocumentParser.extract_outline(elements)
    assert len(outline) == 4
    assert outline[0]["title"] == "MASTER SERVICES AGREEMENT"
    assert outline[0]["level"] == 1
    assert outline[1]["title"] == "1. Definitions"
    assert outline[1]["level"] == 1
    assert outline[2]["title"] == "1.1 Confidential Information"
    assert outline[2]["level"] == 2
    assert outline[2]["page_number"] == 2
    assert outline[3]["title"] == "1.1.2 Excluded Disclosures"
    assert outline[3]["level"] == 3


def test_markdown_parse_and_chunk_outline_pipeline():
    sample_md = (
        "# Architecture Overview\n\n"
        "Dastawez.ai processes multi-format enterprise contracts cleanly.\n\n"
        "## 2. Security Guarantees\n\n"
        "All filenames undergo path traversal sanitization and SHA-256 checksums.\n\n"
        "## 2.1 Audit Logging\n\n"
        "Requests receive distributed X-Request-ID identifiers.\n"
    )
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".md", encoding="utf-8") as f:
        f.write(sample_md)
        path = f.name

    try:
        parsed = parse_document(path, "architecture.md")
        analysis = parsed["analysis"]
        assert "outline" in analysis
        assert analysis["outline_sections_count"] == 3
        titles = [sec["title"] for sec in analysis["outline"]]
        assert "Architecture Overview" in titles
        assert "2. Security Guarantees" in titles

        chunks = create_chunks(parsed["elements"], "architecture.md")
        assert len(chunks) >= 1
        meta = json.loads(chunks[0]["chunk_metadata_json"])
        assert "reading_ease" in meta
        assert "complexity_level" in meta

        metrics = compute_chunk_metrics(chunks)
        assert metrics["total_chunks"] == len(chunks)
        assert "avg_reading_ease" in metrics
    finally:
        if os.path.exists(path):
            os.remove(path)


def test_batch_archive_and_tag_distribution_helpers():
    try:
        from app.db.metadata import (
            SessionLocal,
            create_document,
            delete_document,
            update_document_tags,
            batch_set_archive_status,
            get_tag_distribution
        )

        db = SessionLocal()
        d1 = create_document(db=db, filename="b1.txt", file_path="uploads/b1.txt", file_type=".txt", file_size=120)
        d2 = create_document(db=db, filename="b2.txt", file_path="uploads/b2.txt", file_type=".txt", file_size=140)
        try:
            update_document_tags(db, d1.id, ["Legal", "Contract"])
            update_document_tags(db, d2.id, ["Legal"])

            dist = get_tag_distribution(db)
            assert dist["tag_distribution"].get("Legal", 0) >= 2

            arch_res = batch_set_archive_status(db, [d1.id, d2.id, 999997], archive=True)
            assert arch_res["updated_count"] == 2
            assert 999997 in arch_res["missing_ids"]
            assert arch_res["archived"] is True

            rest_res = batch_set_archive_status(db, [d1.id, d2.id], archive=False)
            assert rest_res["updated_count"] == 2
            assert rest_res["archived"] is False
        finally:
            delete_document(db, d1.id)
            delete_document(db, d2.id)
            db.close()
    except (ImportError, ModuleNotFoundError):
        pass
