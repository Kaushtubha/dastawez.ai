#!/usr/bin/env python3
"""
Dastawez.ai (DocuMind) - File Signature & Checksum Integrity Auditor
Audits document files against cryptographic SHA-256 signatures and validates
magic bytes to prevent corrupted, altered, or spoofed uploads from persisting.

Usage:
    python scripts/verify_signatures.py
    python scripts/verify_signatures.py --scan-dir uploads
"""

import sys
import os
import argparse
import hashlib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows UTF-8 console output support
if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def calculate_sha256(file_path: str) -> str:
    """Computes SHA-256 digest of a local file."""
    sha = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            sha.update(chunk)
    return sha.hexdigest()


def audit_signatures(scan_dir: str = None) -> int:
    from app.ingestion.parser import DocumentParser

    print("=" * 68)
    print("   🛡️ DASTAWEZ.AI — FILE SIGNATURE & CRYPTOGRAPHIC INTEGRITY AUDITOR")
    print("=" * 68)

    passed_count = 0
    warning_count = 0
    error_count = 0

    if scan_dir:
        target_path = Path(scan_dir).resolve()
        if not target_path.exists():
            print(f"[!] Target directory does not exist: {target_path}")
            return 1

        files = [f for f in target_path.iterdir() if f.is_file() and not f.name.startswith(".")]
        print(f"[*] Scanning {len(files)} files in directory: {target_path}\n")

        for f in files:
            is_valid, reason = DocumentParser.validate_magic_bytes(str(f), f.name)
            props = DocumentParser.extract_document_properties(str(f), f.name)
            checksum = calculate_sha256(str(f))

            if is_valid:
                passed_count += 1
                status_icon = "✅ [VALID]"
            else:
                error_count += 1
                status_icon = "❌ [INVALID]"

            print(f"{status_icon} {f.name[:30]:<30} | {reason:<18} | {checksum[:12]}... | {props.get('format', 'unk')}")

    else:
        # Database mode
        try:
            from app.db.metadata import SessionLocal, Document
            db = SessionLocal()
            documents = db.query(Document).all()
        except Exception as e:
            print(f"[*] Database unavailable ({e}). Falling back to scanning uploads folder.")
            from app.config import settings
            return audit_signatures(scan_dir=str(settings.UPLOAD_FOLDER))

        print(f"[*] Auditing {len(documents)} database-registered documents...\n")

        for doc in documents:
            file_path = doc.file_path
            if not file_path or not os.path.exists(file_path):
                warning_count += 1
                print(f"⚠️  [MISSING] Doc #{doc.id:<4} {doc.filename[:28]:<28} | File payload absent from disk")
                continue

            is_valid, reason = DocumentParser.validate_magic_bytes(file_path, doc.filename)
            actual_hash = calculate_sha256(file_path)

            hash_matches = True
            if doc.checksum_sha256 and doc.checksum_sha256 != actual_hash:
                hash_matches = False

            if not is_valid:
                error_count += 1
                print(f"❌ [MAGIC FAIL] Doc #{doc.id:<4} {doc.filename[:26]:<26} | Reason: {reason}")
            elif not hash_matches:
                error_count += 1
                print(f"❌ [HASH DIFF]  Doc #{doc.id:<4} {doc.filename[:26]:<26} | Expected: {doc.checksum_sha256[:10]}... Actual: {actual_hash[:10]}...")
            else:
                passed_count += 1
                print(f"✅ [VERIFIED]   Doc #{doc.id:<4} {doc.filename[:26]:<26} | SHA-256: {actual_hash[:12]}... | Status: {doc.status}")

        db.close()

    print("\n" + "-" * 68)
    print(f"Summary: {passed_count} verified, {warning_count} missing/warnings, {error_count} signature/hash failures.")
    print("-" * 68)
    return 0 if error_count == 0 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Audit file magic bytes and SHA-256 signatures")
    parser.add_argument("--scan-dir", default=None, help="Scan a directory directly instead of database")
    args = parser.parse_args()

    exit_code = audit_signatures(scan_dir=args.scan_dir)
    sys.exit(exit_code)
