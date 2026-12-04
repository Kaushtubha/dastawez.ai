#!/usr/bin/env python3
"""
Dastawez.ai (DocuMind) - Corpus Summary & PII Compliance Audit Report Generator
Scans database records or local files in uploads/ to generate structured Markdown or JSON
audit reports covering format counts, readability, top phrases, and PII risk flags.

Usage:
    python scripts/export_report.py
    python scripts/export_report.py --format json
    python scripts/export_report.py --output audit_report.md
"""

import sys
import os
import json
import argparse
from pathlib import Path
from collections import Counter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows UTF-8 console output support
if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def generate_corpus_report(output_format: str = "markdown") -> str:
    from app.config import settings
    from app.core.guardrails import Guardrails
    from app.ingestion.parser import parse_document

    entries = []
    source_mode = "database"

    try:
        from app.db.metadata import SessionLocal, Document, get_chunks_by_document
        db = SessionLocal()
        try:
            docs = db.query(Document).all()
            for d in docs:
                chunks = get_chunks_by_document(db, d.id)
                combined = "\n".join(c.chunk_text or "" for c in chunks)
                pii_info = Guardrails.audit_pii(combined)
                entries.append({
                    "id": d.id,
                    "filename": d.filename,
                    "format": (d.file_type or "").lstrip(".") or Path(d.filename).suffix.lstrip("."),
                    "size_bytes": d.file_size or 0,
                    "chunks_count": len(chunks),
                    "pii_entities": pii_info["total_entities"],
                    "pii_breakdown": pii_info["counts"]
                })
        finally:
            db.close()
    except (ImportError, ModuleNotFoundError):
        source_mode = "filesystem"
        upload_folder = settings.UPLOAD_FOLDER
        if upload_folder.exists():
            for idx, f in enumerate(sorted(upload_folder.iterdir()), 1):
                if f.is_file() and not f.name.startswith(".") and f.name != ".gitkeep":
                    parsed = parse_document(str(f), f.name)
                    combined = " ".join(e.get("text", "") for e in parsed.get("elements", []))
                    pii_info = Guardrails.audit_pii(combined)
                    entries.append({
                        "id": idx,
                        "filename": f.name,
                        "format": f.suffix.lstrip(".") or "unknown",
                        "size_bytes": f.stat().st_size,
                        "chunks_count": len(parsed.get("elements", [])),
                        "pii_entities": pii_info["total_entities"],
                        "pii_breakdown": pii_info["counts"]
                    })

    format_counts = dict(Counter(e["format"] for e in entries))
    total_size_kb = round(sum(e["size_bytes"] for e in entries) / 1024, 2)
    total_pii = sum(e["pii_entities"] for e in entries)
    flagged_docs = [e for e in entries if e["pii_entities"] > 0]

    summary = {
        "source_mode": source_mode,
        "total_documents": len(entries),
        "total_size_kb": total_size_kb,
        "format_distribution": format_counts,
        "total_pii_entities_detected": total_pii,
        "flagged_documents_count": len(flagged_docs),
        "documents": entries
    }

    if output_format == "json":
        return json.dumps(summary, indent=2)

    lines = [
        "# Dastawez.ai — Corpus Summary & PII Audit Report",
        "",
        f"- **Inspection Source:** `{source_mode}`",
        f"- **Total Documents:** {len(entries)}",
        f"- **Total Storage Volume:** {total_size_kb} KB",
        f"- **Flagged Documents (PII Detected):** {len(flagged_docs)} ({total_pii} total entities)",
        "",
        "## Format Distribution",
    ]
    if format_counts:
        for fmt, count in sorted(format_counts.items()):
            lines.append(f"- `{fmt}`: {count}")
    else:
        lines.append("- _No documents indexed._")

    if entries:
        lines.extend([
            "",
            "## Document Audit Table",
            "",
            "| ID | Filename | Format | Size (B) | Chunks | PII Entities |",
            "|---:|---|---|---:|---:|---:|"
        ])
        for e in entries:
            lines.append(
                f"| {e['id']} | {e['filename']} | {e['format']} | {e['size_bytes']} | {e['chunks_count']} | {e['pii_entities']} |"
            )

    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Generate Dastawez.ai corpus and PII audit report")
    parser.add_argument("--format", "-f", choices=["markdown", "json"], default="markdown", help="Report output format")
    parser.add_argument("--output", "-o", type=str, default=None, help="Optional file path to write report")
    args = parser.parse_args()

    report = generate_corpus_report(output_format=args.format)
    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
        print(f"Report written to {args.output}")
    else:
        print(report)


if __name__ == "__main__":
    main()
