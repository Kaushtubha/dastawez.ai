# Changelog

All notable changes to Dastawez.ai (DocuMind) will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.5.2] - 2026-12-14

### Fixed
- **Upload Chunker Import & Empty Upload Guard (`app/api/upload.py`)**: Restored explicit `create_chunks` import in `app/api/upload.py`, rejected 0-byte empty uploads with HTTP 400, cleaned up redundant duplicate files created prior to SHA-256 deduplication matches, and added optional `deduplicate_chunks` query flag on `POST /api/v1/upload-docs`.
- **Watcher Daemon Filename Sanitization & Duplicate Loop Fix (`scripts/watch_folder.py`)**: Sanitized ingested filenames, skipped 0-byte payloads safely, and moved SHA-256 deduplicated files out of the incoming folder when `--move` is active to prevent repeated polling loops.

---

## [1.5.1] - 2026-12-12

### Fixed
- **Terminal CLI Citation Key Mismatch (`scripts/query_cli.py`)**: Updated `execute_query` to read `page_number` and `excerpt` from `Guardrails.format_sources` (plus matched query keywords) and added `--json` structured output support.
- **Stop-Word Distortion in Local Extractive Synthesis**: Filtered common stop words via `ContextRetriever._extract_significant_terms` inside `AIAgent._synthesize_local_answer` so domain terms govern sentence ranking.
- **Empty Query Short-Circuit in Vector Store**: Added early guard in `VectorStore.search_chunks` returning `[]` for empty or whitespace-only queries.

### Added
- **Magic-Byte Signature Check & Deduplication Flag in `ingest_cli`**: Validated file magic bytes, sanitized filenames, and added `--deduplicate` support to `scripts/ingest_cli.py`.
- **v1.5.1 Regression Test Coverage**: Created `tests/test_v151_features.py` covering empty-query guards, stop-word synthesis ranking, and CLI citation output (61/61 unit tests passing).

---

## [1.5.0] - 2026-12-11

### Added
- **Highlighted Citation Snippets in Formatted Sources**: Updated `Guardrails.format_sources` in `app/core/guardrails.py` to prefer query-highlighted excerpts (`snippet`) and include `matched_terms` in attribution citations.
- **Configurable QA Retrieval & Token Budget**: Added `top_k` and `max_tokens` parameters to `AIAgent.ask()` and `AskRequest`, allowing per-request tuning of chunk breadth and prompt token ceiling.
- **Ask Endpoint Telemetry Enrichment**: Exposed `prompt_chunks_used` and `pii_redacted_count` fields in `AskResponse` (`POST /api/v1/ask`).
- **Batch Document Q&A Endpoint**: Implemented `BatchAskRequest` and `POST /api/v1/ask/batch` in `app/api/ask.py` supporting sequential execution of up to 10 questions with aggregated timing telemetry and shared scope validation (`_validate_document_scope`).
- **v1.5.0 End-to-End Flow Test Suite**: Created `tests/test_v150_features.py` verifying highlighted citation propagation, configurable `top_k`/`max_tokens`, and input/output PII redaction (58/58 unit tests passing).

---

## [1.4.9] - 2026-12-11

### Added
- **Focused Citation Snippet Highlighter**: Added `ContextRetriever.highlight_snippet` in `app/core/retriever.py` extracting centered context windows around matched query terms with bolded match markers (`snippet` field in retrieved chunks).
- **Corpus Readability & Complexity Analytics API**: Added `GET /api/v1/analytics/readability` in `app/api/analytics.py` aggregating corpus-wide Flesch Reading Ease, lexical diversity, and complexity tier breakdowns.
- **Expanded Smoke Verification Suite**: Upgraded `scripts/smoke_test.py` with offline Phase 4b checks verifying path traversal sanitization, PII redaction, outline extraction, and token-budget slicing.
- **v1.4.9 Unit Test Coverage**: Added `tests/test_v149_features.py` validating snippet centering, bold highlighting, and retrieval metadata population (55/55 unit tests passing).

---

## [1.4.8] - 2026-12-09

### Added
- **Sanitized Runtime Configuration Endpoint**: Implemented `GET /api/v1/system/config` in `app/main.py` exposing `Settings.to_safe_dict()` parameters and `Settings.validate()` startup health warnings with secrets masked.

---

## [1.4.7] - 2026-12-08

### Added
- **Configuration Validation & Safe Masking**: Added `Settings.validate()` and `Settings.to_safe_dict()` in `app/config.py` with credential masking for secret keys and API tokens.
- **AWS Access Key & IPv4 PII Redaction**: Extended `Guardrails.redact_pii` and `Guardrails.audit_pii` in `app/core/guardrails.py` to detect and redact AWS `AKIA`/`ASIA` access keys and IPv4 network addresses.
- **Document Reading Time & Vocabulary Richness**: Enriched `DocumentParser._generate_analysis` with `total_words`, `unique_word_count`, `vocabulary_richness`, and `estimated_reading_time_minutes`.
- **Context Token-Budget Slicing**: Added `fit_chunks_to_token_budget` in `app/ingestion/chunker.py` and integrated bounded token budgeting into `AIAgent.ask()` (`prompt_chunks_used`).
- **Multi-Document Similarity Matrix API**: Implemented `POST /api/v1/documents/compare-matrix` (`CompareMatrixRequest`) calculating NxN pairwise Jaccard lexical similarity across 2–12 documents.
- **Offline Synthetic RAG Evaluator Mode**: Upgraded `scripts/eval_rag.py` with `--json` output and automatic offline synthetic benchmarking when database records or drivers are absent.
- **v1.4.7 Verification Test Suite & Env Template Sync**: Created `tests/test_v147_features.py` (52/52 total unit tests passing) and aligned `.env.example` with RTF/MD upload formats and `ALLOWED_HOSTS`.

### Fixed
- **Readiness Probe `status` Import & Rate Limiter Pruning**: Imported `fastapi.status` in `app/main.py` fixing a latent `NameError` in degraded `/api/v1/health/readiness` responses, added stale IP pruning to `_client_request_history`, and centralized `APP_VERSION`.

---

## [1.4.6] - 2026-12-07

### Fixed
- **CRLF Line-Ending Normalization in Document Parser**: Normalized `\r\n` and `\r` sequences to `\n` inside `DocumentParser._read_file_safe`, resolving paragraph splitting failures on Windows CRLF text files (`tests/test_parser.py`).
- **Lifecycle Cache Invalidation**: Added `vector_store.clear_cache()` hooks across document upload, single-document delete (`DELETE /documents/{id}`), single archive (`POST /documents/{id}/archive`), and single restore (`POST /documents/{id}/restore`).

### Added
- **CRLF Regression Test Coverage**: Added `test_txt_parsing_crlf_line_endings` in `tests/test_parser.py` and updated gateway version tags to `v1.4.6`.

---

## [1.4.5] - 2026-12-06

### Added
- **Manual Query Vector Cache Reset Endpoint**: Added `POST /api/v1/analytics/cache/clear` returning before/after telemetry and cleared entry counts.
- **Per-Document Integrity Verification API**: Implemented `GET /api/v1/documents/{id}/integrity` performing live SHA-256 comparison, size delta check, and magic-byte validation.
- **Runtime Document Checksum Helper**: Added `verify_document_checksum` in `app/db/metadata.py` for programmatic payload verification.
- **Docker Compose Service Healthcheck**: Added `healthcheck` probing `/api/v1/health` on the `documind-ai` container service in `docker-compose.yml`.
- **v1.4.5 Test Suite**: Added `tests/test_v145_features.py` verifying vector cache threshold keying, Scikit-Learn result caching, and checksum verification helpers.

### Fixed
- **Scikit-Learn Vector Search Cache Population & Threshold Keying**: Fixed `VectorStore.search_chunks` skipping `self.cache.set` on the Scikit-Learn path and updated `QueryVectorCache` keys to include `min_threshold`.
- **Nullable `is_archived` Active Query Filtering**: Updated `get_documents` in `app/db/metadata.py` to match both `False` and `NULL` values for rows migrated prior to archiving support.

---

## [1.4.4] - 2026-12-03

### Added
- **Per-User Salted PBKDF2 Authentication**: Upgraded `hash_password` and `verify_password` in `app/api/auth.py` to generate 16-byte per-user random salts (`pbkdf2_sha256$<salt>$<digest>`, 200k iterations) with seamless legacy hash fallback and strict input schema validation.
- **Expanded PII Redaction & Audit Telemetry**: Added US SSN (`\d{3}-\d{2}-\d{4}`) and JWT bearer token pattern redaction alongside `Guardrails.audit_pii` entity-count reporting in `app/core/guardrails.py`.
- **Retriever Diversity Capping & Matched Term Annotations**: Enhanced `ContextRetriever.retrieve()` with `max_per_document` diversity caps and `matched_terms` highlighting.
- **QA Agent PII Enforcement & Telemetry**: Updated `AIAgent.ask()` to redact PII across both LLM and local fallback answers and enforce multi-document chunk diversity.
- **Bigram Keyphrase Extraction**: Added `DocumentParser.extract_key_phrases` to compute frequent meaningful two-word domain keyphrases in document analysis.
- **Chunk Deduplication Utility**: Added `deduplicate_chunks` in `app/ingestion/chunker.py` eliminating repeated boilerplate blocks while re-aligning sequential `chunk_index` metadata.
- **Paginated Chunk Inspector Endpoint**: Implemented `GET /api/v1/documents/{id}/chunks` supporting case-insensitive keyword filtering (`q`) and page-level slicing.
- **Corpus Summary & PII Audit CLI**: Created `scripts/export_report.py` generating Markdown and JSON corpus audit reports with PII flags.
- **OCI Container Metadata & v1.4.4 Test Suite**: Added OpenContainers `LABEL` metadata to `Dockerfile` and automated test coverage in `tests/test_v144_features.py`.

---

## [1.4.3] - 2026-12-01

### Added
- **Batch Archive & Tag Distribution Helpers**: Added `batch_set_archive_status` and `get_tag_distribution` in `app/db/metadata.py` supporting transactional bulk archive state updates and catalog tag telemetry.
- **Document Structural Outline Extractor**: Added `DocumentParser.extract_outline` extracting hierarchical Table of Contents headings (`title`, `level`, `page_number`, `element_index`) with numbered depth inference and running-header deduplication.
- **Batch Archive & Tag Catalog Endpoints**: Added `POST /api/v1/documents/batch-archive` (`BatchArchiveRequest`) with automated vector cache invalidation and `GET /api/v1/documents/tags/distribution`.
- **Document Outline & Complexity API**: Implemented `GET /api/v1/documents/{id}/outline` serving structural headings, embedded metadata properties, and Flesch readability summary metrics.
- **Automated v1.4.3 Test Coverage**: Added `tests/test_v143_features.py` verifying outline extraction hierarchies, markdown-to-chunk readability pipelines, and batch archive helpers.

### Fixed
- **Upload Storage Telemetry Path & Version Consistency**: Corrected `settings.UPLOAD_FOLDER` path lookup in `/api/v1/system/status` and unified FastAPI gateway version tags to `v1.4.3` in `app/main.py`.

---

## [1.4.2] - 2026-11-29

### Added
- **Readability Ease Scoring & Lexical Diversity Metrics**: Integrated syllable-counting heuristics and Flesch Reading Ease calculations in `DocumentChunker` and `compute_chunk_metrics`, classifying chunk readability from easy narrative to dense legalistic text.
- **Markdown Exfiltration & Resource Injection Guardrails**: Added pattern detection intercepting adversarial attempts to force external image rendering and data exfiltration (`markdown_exfiltration_prompt` and `active_resource_injection`).
- **Client Output Sanitization**: Implemented `Guardrails.sanitize_markdown_output` neutralizing external image links (`![alt](url)` -> `[Image: alt] (url)`), HTML `img` tags, and `javascript:` pseudo-protocols before delivering responses to the client.
- **Ingestion Velocity & Storage Headroom Analytics API**: Added `GET /api/v1/analytics/throughput` calculating MB/sec velocity, chunk extraction granularity (chunks/MB), and filesystem disk space headroom.
- **Vector Search Cache Telemetry & Automated Invalidation**: Upgraded `QueryVectorCache` with hit/miss/eviction counters, hit ratio tracking, and automated cache purge hooks triggered upon document deletion or re-indexing.
- **Automated v1.4.2 Verification Test Suite**: Created `tests/test_v142_enhancements.py` providing automated test coverage for readability ease scoring, markdown exfiltration defense, output sanitization, and vector cache eviction.

---

## [1.4.1] - 2026-11-28

### Added
- **Document Property & Header Metadata Extraction**: Added `extract_document_properties` in `DocumentParser` automatically extracting title, author, creation dates, embedded metadata, and structural frontmatter across PDF, DOCX, TXT, and Markdown files.
- **Unicode Bidirectional (Bidi) Override Defense**: Enhanced `Guardrails` with Trojan Source (CVE-2021-42574) Bidi override character detection (`\u202A-\u202E`, `\u2066-\u2069`) and stripping in `sanitize_input`.
- **Indirect Prompt Leakage Interception**: Added pattern matching in `Guardrails` against indirect system prompt extraction attacks (repeat verbatim, output message, translate system prompt).
- **Multi-Document Query Scoping & Minimum Confidence Thresholding**: Enhanced `ContextRetriever.retrieve()` and `AIAgent.ask()` with `document_ids` list filtering and `min_score` / `min_confidence` thresholding.
- **Multi-Document Scoped Ask API**: Updated `AskRequest` and `POST /api/v1/ask` supporting targeted multi-document scoping and confidence pruning.
- **JSON Lines (.jsonl) Dataset Export Endpoint**: Implemented `GET /api/v1/documents/{id}/export/jsonl` outputting extracted chunk datasets in standard JSON Lines format for fine-tuning and evaluation.
- **Cryptographic File Signature & Hash Auditor Utility**: Created `scripts/verify_signatures.py` auditing stored documents for magic bytes, SHA-256 match, and disk health with verbose and JSON reporting modes.
- **Automated v1.4.1 Test Suite**: Created `tests/test_v141_features.py` validating Bidi override detection, indirect leak prevention, property extraction, JSONL serialization, and retriever scoping.

---

## [1.4.0] - 2026-11-28

### Added
- **Path Traversal Protection & Filename Sanitization**: Added `sanitize_filename` in `app/ingestion/parser.py` and `app/api/upload.py` stripping directory traversal (`../`, `..\`), null bytes, control characters, and Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`).
- **Bulk Document Status Retrieval Endpoint**: Implemented `POST /api/v1/documents/bulk-status` with `BulkStatusRequest` enabling batch queries of document processing states, durations, chunk counts, and missing IDs in a single round-trip.
- **Full-Text Chunk Search Optimization**: Added `search_chunks_fts` in `app/db/metadata.py` providing optimized multi-word full-text query matching at the database layer.
- **Security & Bulk Test Suite**: Created automated test suite `tests/test_upload_security_and_bulk.py` verifying path traversal defenses, reserved device names, null-byte sanitization, bulk status queries, and FTS chunk searching.

---

## [1.3.9] - 2026-11-27

### Added
- **OpenAPI Specification & Operational Tagging**: Enriched FastAPI OpenAPI metadata with distinct `System Analytics` tags and extended endpoint descriptions.
- **Rich Text Format (.rtf) Document Ingestion**: Added RTF magic byte detection (`{\rtf`) and native control sequence extraction in `DocumentParser`.
- **Trusted Host Validation Security Middleware**: Added `TrustedHostMiddleware` with environment-driven `ALLOWED_HOSTS` configuration in `app/main.py`.
- **Parser Memory & Latency Profiler Utility**: Created `scripts/profile_parser.py` utilizing `tracemalloc` to profile peak RAM allocations and throughput.
- **Extended Test Suite Coverage**: Created `tests/test_parser_and_security_extensions.py` verifying RTF extraction and security configuration.

---

## [1.3.8] - 2026-11-26

### Added
- **Adversarial Stealth De-obfuscation**: Added zero-width unicode character stripping and base64 payload decoding to `Guardrails.detect_prompt_injection`.
- **Catalog Duplicate Detection API**: Added `GET /api/v1/documents/duplicates` grouping duplicate SHA-256 records and calculating reclaimable storage.
- **Table & Code Block Integrity Protection**: Enhanced `DocumentChunker` in `app/ingestion/chunker.py` to prevent fractured markdown tables and severed code blocks.
- **Document Soft-Deletion & Archiving Architecture**: Added `is_archived` and `archived_at` database fields, SQLite migrations, and archive/restore database helpers.
- **Document Archive & Restore Endpoints**: Added `POST /api/v1/documents/{id}/archive` and `POST /api/v1/documents/{id}/restore`, with `include_archived` filter support.
- **In-Memory LRU Query Vector Cache**: Implemented `QueryVectorCache` with 10-minute TTL in `app/db/vector_store.py` reducing repetitive retrieval latency.
- **Catalog Consistency & Orphan Cleanup Tool**: Created `scripts/catalog_health.py` auditing database records against filesystem storage with `--fix` orphaned chunk removal.
- **Interactive Archive Badge UI Component**: Created `ArchiveBadge.jsx` with visual status indicators and 1-click restoration triggers.
- **Unit Test Coverage Expansion**: Created `tests/test_archiving_and_tables.py` covering table structure preservation, code blocks, and archive lifecycles.

---

## [1.3.7] - 2026-11-26

### Added
- **Document Processing Status Polling API**: Implemented `GET /api/v1/documents/{id}/status` providing real-time ingestion status (`processed`, `pending`, `failed`), processing duration, chunk count, and SHA-256 fingerprinting.
- **Aggregated Catalog Analytics Engine**: Added `GET /api/v1/analytics/overview` aggregating total storage volume (bytes, KB, MB), format distribution counters, and average processing latency.
- **Automated Directory Watcher Daemon**: Created `scripts/watch_folder.py` CLI daemon monitoring incoming folders for newly dropped files, auto-verifying signatures, and indexing documents.
- **Lifecycle & Analytics Unit Test Suite**: Created `tests/test_analytics_and_status.py` validating 404 status error handling and catalog aggregation metrics.

---

## [1.3.6] - 2026-11-25

### Added
- **Magic Byte Signature Sniffing**: Added `validate_magic_bytes` in `app/ingestion/parser.py` validating file signatures (`%PDF`, `PK\x03\x04`, text printable) and blocking binary executables (`MZ`, `ELF`).
- **Upload Media Type Enforcement**: Injected magic byte verification into `POST /api/v1/upload-docs` returning HTTP 415 for spoofed or corrupted extensions.
- **Hybrid Retrieval Score Fusion**: Upgraded `ContextRetriever` with exact lexical matching fusion boosting critical legal identifiers, clauses, and alphanumeric figures.
- **Document Metadata Tagging**: Added `PATCH /api/v1/documents/{id}/tags` endpoint and database helpers in `app/db/metadata.py` to organize documents by custom categories.
- **Database Backup & Restoration Tool**: Created `scripts/db_backup.py` generating compressed SQLite snapshots with live backups and verified restoration.
- **Automated Validation Test Suite**: Created `tests/test_file_validation_and_tags.py` with 100% passing tests for magic bytes sniffing and tagging logic.
- **Document Tag Badge Component**: Created `DocumentTagBadge.jsx` featuring deterministic color palettes, remove triggers, and active filter states.

---

## [1.3.5] - 2026-11-24

### Added
- **Hardened Container Runtime Security**: Added non-root unprivileged system user (`appuser:1000`) and group (`appgroup:1000`) with restricted file ownership and permissions in `Dockerfile`.
- **Docker Compose Health Gating & Log Rotation**: Added Qdrant TCP socket healthcheck probe, enforced `service_healthy` startup dependency in `docker-compose.yml`, and configured 10MB/3-file rotating JSON logging drivers.
- **Adversarial Prompt Injection Defense**: Added regex pattern matching for jailbreaks, persona hijacking, and instruction overrides (`detect_prompt_injection`) in `app/core/guardrails.py`.
- **Sensitive PII Redaction Engine**: Added automated masking for email addresses, phone numbers, credit card numbers, and secret API keys (`redact_pii`) in `app/core/guardrails.py`.
- **Pipeline Guardrail Enforcement**: Wired prompt injection blocking and PII masking directly into `AIAgent.ask` and `POST /api/v1/ask` with `guardrail_blocked` telemetry.
- **Dedicated Kubernetes Liveness & Readiness Probes**: Implemented `GET /api/v1/health/liveness` (fast heartbeat) and `GET /api/v1/health/readiness` (database and storage accessibility verification).
- **Security & Probe Unit Test Suite**: Added `tests/test_guardrails_security.py` with 100% test coverage for injection detection, PII redaction, confidence bounds, and probe handlers.
- **RAG Retrieval Quality & Latency Evaluator**: Built `scripts/eval_rag.py` measuring retrieval latency, P50/P95 percentiles, keyword overlap, and synthesis confidence.
- **Real-Time Network Status Banner**: Created `NetworkStatusBanner.jsx` with browser offline/online event listeners and health re-check controls, integrated into `App.jsx`.

---

## [1.3.4] - 2026-11-23

### Added
- **HTTP Security Headers & Tracing Middleware**: Added strict enterprise HTTP security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `X-XSS-Protection`, `Referrer-Policy`, `Content-Security-Policy`) and distributed `X-Request-ID` telemetry tracing in `app/main.py`.
- **Enriched OpenAPI Specification**: Enriched FastAPI metadata with detailed operation descriptions, parameter documentation, custom branding, and telemetry schemas in `/docs`.
- **Multi-Encoding Parser Fallback & Sanitization**: Implemented `_read_file_safe` in `app/ingestion/parser.py` supporting UTF-8, UTF-8 BOM, CP1252, and Latin-1 fallbacks alongside null-byte (`\x00`) and control-character sanitization.
- **Sentence-Aware Chunker & Token Estimator**: Added sentence-boundary detection in `DocumentChunker` preventing sentence truncation, alongside heuristic subword token counter (`estimate_tokens`).
- **Database Connection Pooling & Schema Verification**: Configured connection pool recycling (`pool_recycle=3600`, `pool_pre_ping=True`) and added `verify_schema_integrity` in `app/db/metadata.py`.
- **GitHub Actions Multi-Python CI Matrix**: Enhanced `.github/workflows/ci.yml` with Python 3.10, 3.11, and 3.12 test matrices, pip cache, and automated standalone runner verification.
- **Unit Test Coverage Expansion**: Created `tests/test_sanitization.py` validating multi-encoding decoding, control character stripping, token calculation, and sentence chunking.
- **Frontend Timeout & Global Error Interceptor**: Injected 30s timeout and response error interceptor in `frontend/src/services/api.js` normalizing network timeouts and clearing expired sessions.
- **Interactive Terminal Query CLI**: Created `scripts/query_cli.py` providing a terminal REPL, ASCII confidence meters, document scope filtering, and cited source excerpts.
- **Vercel Cloud Deployment Runbook**: Added complete Vercel deployment documentation with SPA rewrites and environment configuration in `DEPLOYMENT.md`.

---

## [1.3.3] - 2026-11-10

### Added
- **AI Document Semantic Comparison Engine**: Implemented `POST /api/v1/documents/compare` endpoint calculating TF-IDF cosine similarity percentages, structural deltas (chunks, elements, file size), shared vocabulary, and distinct keyword divergence between any two catalog documents.
- **Side-by-Side Comparison Modal (`CompareModal.jsx`)**: Designed a glassmorphic modal with animated similarity progress meter, dual document metric cards with visual delta badges, and vocabulary divergence pills.
- **Batch Compare Toolbar Action**: Enhanced `HistoryPage.jsx` batch action toolbar with an instant "⚖️ Compare 2 Docs" trigger activated when two documents are selected.
- **Single-Document CSV Chunk Dataset Export**: Added `GET /api/v1/documents/{id}/export/csv` streaming all extracted text chunks, coordinates, section headings, and word counts as CSV.
- **Reconstructed Markdown Export**: Added `GET /api/v1/documents/{id}/export/markdown` reconstructing layout elements into formatted Markdown with YAML metadata frontmatter.
- **Modal Export Controls**: Integrated 1-click "Export MD" and "Export CSV" buttons into `DocumentModal.jsx`.
- **Test Suite Expansion**: Added `tests/test_document_exports.py` covering CSV export, Markdown reconstruction, and semantic document comparison.
- **Production Distribution Asset Compilation**: Built optimized production frontend bundle with Vite into `app/static/`.

---

## [1.3.2] - 2026-11-09

### Added
- **Cluster & Storage Telemetry Dashboard**: Enhanced `ProfilePage.jsx` with real-time server upload storage utilization, SQLite database footprint, active vector engine capabilities, DB ping latency metrics, and dynamic telemetry refresh.
- **Bulk ZIP Archive Export in Management Toolbar**: Added one-click "Export Selected ZIP" in the batch action toolbar and "Export Catalog ZIP" in `HistoryPage.jsx` with automatic download of structured archive packages.
- **Markdown & Syntax-Highlighted Code Blocks in AI Chat**: Integrated custom markdown formatting for assistant responses in `ChatSection.jsx`, including headers, bullet points, inline code badges, and copyable code blocks with 1-click clipboard button.
- **Hierarchical Heading Context Chunker**: Enhanced `DocumentChunker` in `app/ingestion/chunker.py` to capture section headers (`Title`, `Header`, `Subheader`), attach semantic section breadcrumbs to chunks, and compute statistical chunk metrics (`compute_chunk_metrics`).
- **Pipeline Benchmarking & Profiler Tool**: Added `scripts/benchmark.py` CLI utility for profiling document chunking throughput, cryptographic SHA-256 hashing speed, SQLite connection latency percentiles, and TF-IDF search ranking.
- **Comprehensive Test Suite Expansion**: Added `tests/test_chunker_benchmark.py` validating section heading propagation and statistical metrics (13/13 passing tests).
- **Production Asset Compilation**: Recompiled production distribution bundles with Vite into `app/static/`.

---

## [1.3.1] - 2026-11-09

### Added
- **Kubernetes-Ready Detailed Health Probes**: Added `GET /api/v1/system/health/detailed` featuring live database roundtrip latency measurement (`db.execute(SELECT 1)`), liveness/readiness probe states, runtime environment diagnostics (Python version, platform OS), and vector store connectivity.
- **Global Ctrl+K / Cmd+K Spotlight Command Palette**: Created `SpotlightModal.jsx` providing keyboard-first search launcher for instant document lookup, multi-page jumping, quick format filtering, and theme toggling.
- **Navbar Spotlight Launcher**: Integrated quick search pill in `Navbar.jsx` with keyboard badge and direct modal toggle.
- **Keyboard Shortcut Expansion**: Updated `useKeyboardShortcuts.js` and `ShortcutModal.jsx` with `Ctrl+K` / `Cmd+K` hotkey binding.
- **Frontend Distribution Build**: Compiled production assets with full Vite optimizations to `app/static/`.

---

## [1.3.0] - 2026-11-07

### Added
- **Native Markdown Parser**: Added full AST-aware Markdown (`.md`) ingestion parsing headers, tables, code blocks, and list items into structured layout elements.
- **Cryptographic SHA-256 Deduplication**: Added file hash calculation avoiding duplicate parsing and vector index bloating for previously ingested payloads.
- **Word-Overlap Sliding Chunker**: Enhanced chunker with token boundary sliding overlap (`overlap_words=25`) preserving semantic continuity.
- **Server-Side Full-Text & Format Search**: Added `GET /api/v1/documents/search` supporting keyword queries across documents and chunk datasets.
- **Bulk Document ZIP Archive Export**: Implemented `POST /api/v1/documents/export-archive` generating structured ZIP packages with JSON manifests, raw files, and CSV chunks.
- **Document Reprocessing & Re-indexing**: Added `POST /api/v1/documents/{id}/reindex` to purge chunks and re-parse documents with updated layout parameters.
- **Token Bucket Rate Limiting**: Injected in-memory sliding window rate limiter middleware with `X-RateLimit-Limit` and `X-RateLimit-Remaining` headers.
- **Platform Capabilities Endpoint**: Added `GET /api/v1/system/capabilities` exposing vector engines, supported extensions, and feature flags.
- **Interactive Citation Excerpt Drawers**: Added expandable citation excerpt cards in chat displaying verified excerpts and similarity scores.
- **Search Highlighting in History**: Integrated real-time keyword highlight markers within the document archive view.
- **Multi-Select Checkboxes & Batch Deletion**: Added batch selection UI with instant multi-document deletion controls.
- **Executive AI Brief Modal**: Created `ExecutiveSummaryModal.jsx` for on-demand inspection of document executive briefs and insights.
- **Standalone CLI Ingestion Tool**: Created `scripts/ingest_cli.py` for headless single-file and directory document ingestion.
- **Database Maintenance & Vacuum Tool**: Created `scripts/db_maintenance.py` for SQLite PRAGMA checks, orphaned chunk purges, and disk vacuuming.
- **Automated Architecture Smoke Test**: Created `scripts/smoke_test.py` running automated 7-phase validation across all system modules.
- **Automatic SQLite Schema Migration**: Added non-destructive schema migrations on boot in `init_db()`.
- **Test Suite Expansion**: Added unit and integration test coverage (`16 passed`).

---

## [1.2.0] - 2026-11-06

### Added
- **Automated Document Executive Summaries**: Added `GET /api/v1/documents/{id}/summary` generating high-level briefs, structural composition summaries, and keyword highlights.
- **Batch Document Deletion**: Implemented `POST /api/v1/documents/batch-delete` for atomic multi-document purge of database records, vector partitions, and filesystem storage.
- **Storage Telemetry & Health Metrics**: Added `GET /api/v1/system/telemetry` tracking upload directory sizes, SQLite disk footprint, chunk counts, and system catalog statistics.
- **Performance Telemetry Middleware**: Injected `X-Process-Time` HTTP response header measuring microsecond request pipeline latency.
- **Global Standardized Exception Handlers**: Registered FastAPI error interceptors providing uniform error payloads with code, message, and diagnostic details.
- **Interactive Document Chunk Inspector Modal**: Created `DocumentModal.jsx` for deep inspection of individual text chunks, classifications, and page coordinates.
- **Glassmorphic Confirmation Modal**: Created `ConfirmModal.jsx` replacing native browser confirm prompts with styled glass dialogs.
- **Format Filter Pills & Sorting Controls**: Enriched `HistoryPage.jsx` with instant category pills (`ALL`, `PDF`, `DOCX`, `TXT`) and multi-factor sorting (date, name, size, element count).
- **Multi-Stage Ingestion Telemetry**: Enhanced `UploadSection.jsx` with active stage stepper (Verification, Layout Parsing, Semantic Chunking, Vector Sync).
- **Conversation JSON Export & Copy Controls**: Added instant thread export, clipboard copy with feedback toasts, and session reset controls in `ChatSection.jsx`.
- **Global Hotkey Navigation System**: Implemented `useKeyboardShortcuts.js` and `ShortcutModal.jsx` (`?`, `Ctrl+D`, `Ctrl+H`, `Ctrl+Q`, `Ctrl+P`, `Esc`).
- **Ambient Accent Theme Switcher**: Introduced `ThemeContext.jsx` with real-time accent color switches (`Cosmic Purple`, `Cyber Cyan`, `Matrix Emerald`).
- **Automated Test Suite Expansion**: Added `tests/test_advanced_api.py` validating executive brief synthesis and batch removal endpoints (11 passed).

---

## [1.1.0] - 2026-11-06

### Added
- **Multi-Format Document Ingestion Engine**: Support for unstructured PDF, Microsoft Word (`.docx`), and Plain Text (`.txt`).
- **Intelligent Spatial Element Extraction**: Extraction of paragraphs, section headings, tables, bullet lists, and spatial bounding boxes.
- **Vector Search Engine Integration**: Qdrant Vector Database integration with automatic fallback to Scikit-Learn TF-IDF vector retrieval.
- **OpenAI & Fallback Local Extractive Synthesis**: Grounded question answering pipeline with citation tracking and similarity confidence scoring.
- **Single Page Application Dashboard**: Interactive React frontend with statistics charts, document library, and AI chat room.
