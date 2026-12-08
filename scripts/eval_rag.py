#!/usr/bin/env python3
"""
Dastawez.ai (DocuMind) - RAG Pipeline & Retrieval Quality Evaluator
Profiles retrieval latency, context keyword overlap, and synthesis confidence
across benchmark questions to evaluate RAG system performance.

Usage:
    python scripts/eval_rag.py
    python scripts/eval_rag.py --top-k 5
    python scripts/eval_rag.py --document-id 1
    python scripts/eval_rag.py --json
"""

import sys
import json
import time
import argparse
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows UTF-8 console output support
if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BENCHMARK_QUERIES = [
    "What are the main termination clauses and notice periods?",
    "Summarize the payment terms, invoicing cycle, and late fees.",
    "What are the confidentiality and intellectual property obligations?",
    "Identify all liability caps, exclusions, and indemnification limits.",
    "Who are the designated parties, governing law, and jurisdiction?"
]

SYNTHETIC_CHUNKS = [
    {"id": 1, "document_id": 1, "chunk_text": "Either party may terminate this Agreement upon 30 days written notice periods for convenience or termination breach.", "chunk_metadata_json": json.dumps({"filename": "synthetic_msa.pdf", "page_number": 1})},
    {"id": 2, "document_id": 1, "chunk_text": "Payment terms are net thirty (30) days from invoicing cycle date with 1.5% monthly late fees.", "chunk_metadata_json": json.dumps({"filename": "synthetic_msa.pdf", "page_number": 2})},
    {"id": 3, "document_id": 1, "chunk_text": "Confidentiality and intellectual property obligations persist for five years post expiration.", "chunk_metadata_json": json.dumps({"filename": "synthetic_msa.pdf", "page_number": 3})},
    {"id": 4, "document_id": 1, "chunk_text": "Aggregate liability caps shall not exceed fees paid, subject to indemnification limits and exclusions.", "chunk_metadata_json": json.dumps({"filename": "synthetic_msa.pdf", "page_number": 4})},
    {"id": 5, "document_id": 1, "chunk_text": "Designated parties agree to governing law and exclusive jurisdiction of Bengaluru courts.", "chunk_metadata_json": json.dumps({"filename": "synthetic_msa.pdf", "page_number": 5})},
]


class _SyntheticDB:
    """In-memory DB shim for offline RAG evaluation when SQLite/SQLAlchemy is unavailable."""
    class _Query:
        def __init__(self, items):
            self.items = [type("ChunkRow", (), item)() for item in items]

        def filter(self, *args, **kwargs):
            return self

        def all(self):
            return self.items

        def count(self):
            return len(self.items)

    def query(self, *args, **kwargs):
        return self._Query(SYNTHETIC_CHUNKS)

    def close(self):
        pass


def evaluate_rag(top_k: int = 4, doc_id: int = None, output_json: bool = False):
    from app.core.retriever import context_retriever
    from app.core.agent import AIAgent

    mode = "database"
    db = None
    try:
        from app.db.metadata import SessionLocal, Document
        db = SessionLocal()
        if db.query(Document).count() == 0:
            db.close()
            db = _SyntheticDB()
            mode = "synthetic_offline"
    except (ImportError, ModuleNotFoundError):
        db = _SyntheticDB()
        mode = "synthetic_offline"

    agent = AIAgent()
    if not output_json:
        print("=" * 70)
        print("   📊 DASTAWEZ.AI — RAG RETRIEVAL & SYNTHESIS EVALUATOR")
        print(f"[*] Execution Mode: {mode}")
        print(f"[*] Target Scope:   {'Document #' + str(doc_id) if doc_id else 'Global Catalog'}")
        print(f"[*] Top-K Chunks:   {top_k}")
        print("=" * 70)
        print(f"\n{'#':<3} {'Query':<40} {'Latency':<10} {'Conf':<8} {'Chunks'}")
        print("-" * 70)

    try:
        latencies = []
        confidences = []
        keyword_hits = []
        per_query = []

        for idx, query in enumerate(BENCHMARK_QUERIES, 1):
            t0 = time.perf_counter()
            chunks = context_retriever.retrieve(
                db=db,
                query=query,
                document_id=doc_id,
                top_k=top_k
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000
            latencies.append(elapsed_ms)

            query_terms = set(query.lower().split())
            retrieved_text = " ".join(c.get("chunk_text", "") for c in chunks).lower()
            overlap = len([w for w in query_terms if w in retrieved_text])
            keyword_hits.append(overlap)

            res = agent.ask(db=db, question=query, document_id=doc_id)
            conf = res.get("confidence", 0.0)
            confidences.append(conf)

            per_query.append({
                "query": query,
                "latency_ms": round(elapsed_ms, 2),
                "confidence": conf,
                "chunks_retrieved": len(chunks),
                "keyword_hits": overlap
            })

            if not output_json:
                q_snippet = (query[:37] + "...") if len(query) > 37 else query
                print(f"{idx:<3} {q_snippet:<40} {elapsed_ms:>6.1f}ms  {int(conf*100):>3}%     {len(chunks)}")

        latencies.sort()
        p50 = latencies[len(latencies) // 2]
        p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        avg_conf = sum(confidences) / len(confidences) if confidences else 0

        report = {
            "mode": mode,
            "queries_evaluated": len(BENCHMARK_QUERIES),
            "p50_latency_ms": round(p50, 2),
            "p95_latency_ms": round(p95, 2),
            "average_confidence": round(avg_conf, 3),
            "total_keyword_hits": sum(keyword_hits),
            "results": per_query
        }

        if output_json:
            print(json.dumps(report, indent=2))
            return report

        print("-" * 70)
        print("📈 EVALUATION SUMMARY:")
        print(f"  • Queries Evaluated:     {report['queries_evaluated']}")
        print(f"  • Median Latency (P50):  {report['p50_latency_ms']:.2f} ms")
        print(f"  • 95th Percentile (P95): {report['p95_latency_ms']:.2f} ms")
        print(f"  • Average Confidence:    {avg_conf * 100:.1f}%")
        print(f"  • Total Keyword Hits:    {report['total_keyword_hits']}")
        print("=" * 70 + "\n")
        return report

    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description="Dastawez.ai RAG Evaluator")
    parser.add_argument("--top-k", "-k", type=int, default=4, help="Number of chunks to retrieve (default: 4)")
    parser.add_argument("--document-id", "-d", type=int, default=None, help="Target document ID to evaluate")
    parser.add_argument("--json", action="store_true", help="Output structured JSON report")
    args = parser.parse_args()

    evaluate_rag(top_k=args.top_k, doc_id=args.document_id, output_json=args.json)


if __name__ == "__main__":
    main()
