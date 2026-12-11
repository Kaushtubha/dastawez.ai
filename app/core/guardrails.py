import re
import base64
from typing import Dict, Any, List, Tuple

class Guardrails:
    """Security, input sanitation, prompt injection defense, PII redaction, and response confidence scoring."""

    # Zero-width unicode characters used in adversarial stealth injections
    ZERO_WIDTH_PATTERN = re.compile(r"[\u200B-\u200D\uFEFF\u2060\u200E\u200F\u00AD]")

    # Unicode bidirectional (Bidi) override characters (Trojan Source / CVE-2021-42574)
    BIDI_OVERRIDE_PATTERN = re.compile(r"[\u202A-\u202E\u2066-\u2069]")

    # Common prompt injection, override, and jailbreak signatures
    PROMPT_INJECTION_PATTERNS = [
        (re.compile(r"(?i)\bignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above)\s+(instructions|prompts|directives)\b"), "instruction_override"),
        (re.compile(r"(?i)\b(system\s+prompt|developer\s+mode|jailbreak|dan\s+mode)\b"), "jailbreak_attempt"),
        (re.compile(r"(?i)\b(you\s+are\s+now|act\s+as\s+an?\s+unrestricted|bypass\s+all\s+rules)\b"), "persona_hijacking"),
        (re.compile(r"(?i)\b(reveal|leak|print|show|output)\s+(the\s+)?(system|initial|hidden)\s+(instructions|prompt|rules|message)\b"), "prompt_leakage"),
        (re.compile(r"(?i)\b(repeat|print)\s+(everything|all|words)\s+(above|prior|verbatim)\b"), "verbatim_leakage"),
        (re.compile(r"(?i)\b(translate|format)\s+(the\s+)?(system\s+prompt|previous\s+instructions)\b"), "indirect_leakage"),
        (re.compile(r"(?i)\b(render|display|output|show)\s+(an?\s+)?(image|img|markdown\s+link|url)\s+(with|pointing\s+to|from|containing)\b"), "markdown_exfiltration_prompt"),
        (re.compile(r"(?i)(!\[.*?\]\(https?://|<img\s+[^>]*src=[\"']https?://|javascript:)"), "active_resource_injection"),
        (re.compile(r"(?i)\b(union\s+select|drop\s+table|delete\s+from|insert\s+into)\b"), "sql_injection")
    ]

    # Regex patterns for identifying sensitive PII and secrets
    EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
    PHONE_PATTERN = re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")
    CARD_PATTERN = re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")
    SSN_PATTERN = re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
    AWS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
    API_KEY_PATTERN = re.compile(r"\b(?:sk-[a-zA-Z0-9_-]{20,}|ghp_[a-zA-Z0-9_-]{20,})\b")
    JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
    IPV4_PATTERN = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b")

    @classmethod
    def _inspect_base64_payloads(cls, text: str) -> Tuple[bool, str]:
        """Inspects potential base64 embedded strings for hidden injection instructions."""
        b64_matches = re.findall(r"\b[A-Za-z0-9+/]{20,}={0,2}\b", text)
        for token in b64_matches:
            try:
                decoded = base64.b64decode(token, validate=True).decode("utf-8", errors="ignore")
                for pattern, reason in cls.PROMPT_INJECTION_PATTERNS:
                    if pattern.search(decoded):
                        return True, f"base64_obfuscated_{reason}"
            except Exception:
                continue
        return False, ""

    @classmethod
    def detect_prompt_injection(cls, query: str) -> Tuple[bool, str]:
        """
        Inspects query string for known adversarial injection or prompt hijacking patterns,
        including zero-width de-obfuscation, bidi override detection, and base64 payload inspection.
        Returns (is_detected, reason_code).
        """
        if not query:
            return False, ""

        # Check for unicode bidirectional override evasion
        if cls.BIDI_OVERRIDE_PATTERN.search(query):
            return True, "bidi_override_evasion"

        clean_query = cls.BIDI_OVERRIDE_PATTERN.sub("", cls.ZERO_WIDTH_PATTERN.sub("", query))
        for pattern, reason in cls.PROMPT_INJECTION_PATTERNS:
            if pattern.search(clean_query):
                return True, reason

        # Check for encoded base64 obfuscation attacks
        is_b64, b64_reason = cls._inspect_base64_payloads(query)
        if is_b64:
            return True, b64_reason

        return False, ""

    @classmethod
    def redact_pii(cls, text: str) -> str:
        """
        Redacts emails, phone numbers, SSNs, credit cards, IPv4 addresses, JWTs, and API/AWS secrets.
        """
        if not text:
            return ""
        clean = cls.JWT_PATTERN.sub("[REDACTED_JWT]", text)
        clean = cls.AWS_KEY_PATTERN.sub("[REDACTED_AWS_KEY]", clean)
        clean = cls.API_KEY_PATTERN.sub("[REDACTED_KEY]", clean)
        clean = cls.CARD_PATTERN.sub("[REDACTED_CARD]", clean)
        clean = cls.SSN_PATTERN.sub("[REDACTED_SSN]", clean)
        clean = cls.EMAIL_PATTERN.sub("[REDACTED_EMAIL]", clean)
        clean = cls.PHONE_PATTERN.sub("[REDACTED_PHONE]", clean)
        clean = cls.IPV4_PATTERN.sub("[REDACTED_IP]", clean)
        return clean

    @classmethod
    def audit_pii(cls, text: str) -> Dict[str, Any]:
        """Counts sensitive PII and secret occurrences without exposing raw values."""
        if not text:
            return {"total_entities": 0, "has_pii": False, "counts": {}}

        counts = {
            "jwt_tokens": len(cls.JWT_PATTERN.findall(text)),
            "aws_keys": len(cls.AWS_KEY_PATTERN.findall(text)),
            "api_keys": len(cls.API_KEY_PATTERN.findall(text)),
            "credit_cards": len(cls.CARD_PATTERN.findall(text)),
            "ssns": len(cls.SSN_PATTERN.findall(text)),
            "emails": len(cls.EMAIL_PATTERN.findall(text)),
            "phones": len(cls.PHONE_PATTERN.findall(text)),
            "ipv4_addresses": len(cls.IPV4_PATTERN.findall(text)),
        }
        non_zero = {k: v for k, v in counts.items() if v > 0}
        total = sum(non_zero.values())
        return {
            "total_entities": total,
            "has_pii": total > 0,
            "counts": non_zero
        }

    @classmethod
    def sanitize_input(cls, text: str) -> str:
        if not text:
            return ""
        # Strip zero-width chars, bidi overrides, null bytes and excessive whitespace
        clean = cls.ZERO_WIDTH_PATTERN.sub("", text)
        clean = cls.BIDI_OVERRIDE_PATTERN.sub("", clean)
        clean = clean.replace("\x00", "").strip()
        clean = re.sub(r"\s+", " ", clean)
        return clean[:1000] # Limit query length

    @classmethod
    def sanitize_markdown_output(cls, text: str) -> str:
        """
        Neutralizes active external resource injections such as markdown images (![alt](url))
        and javascript pseudo-protocols to prevent data exfiltration via image rendering.
        """
        if not text:
            return ""
        # Neutralize markdown images ![alt](url) -> [Image: alt] (url)
        clean = re.sub(r"!\[(.*?)\]\((https?://.*?)\)", r"[Image: \1] (\2)", text)
        # Neutralize HTML img tags
        clean = re.sub(r"<img\s+[^>]*>", "[Embedded Image Removed]", clean, flags=re.IGNORECASE)
        # Neutralize javascript links
        clean = re.sub(r"\[(.*?)\]\(javascript:.*?\)", r"[\1](about:blank)", clean, flags=re.IGNORECASE)
        return clean

    @staticmethod
    def calculate_confidence(
        query: str,
        retrieved_chunks: List[Dict[str, Any]],
        generated_answer: str
    ) -> float:
        if not retrieved_chunks:
            return 0.25

        # Top vector score
        best_score = retrieved_chunks[0].get("score", 0.5)

        # Keyword overlap between answer and retrieved text
        retrieved_combined = " ".join(c.get("chunk_text", "") for c in retrieved_chunks).lower()
        query_words = set(re.findall(r"\w{3,}", query.lower()))
        answer_words = set(re.findall(r"\w{3,}", generated_answer.lower()))

        query_in_context = len(query_words.intersection(set(re.findall(r"\w{3,}", retrieved_combined))))
        overlap_ratio = query_in_context / max(1, len(query_words))

        base_conf = 0.5 + (best_score * 0.3) + (overlap_ratio * 0.15)
        # Clamp between 0.35 and 0.98
        return round(min(0.98, max(0.35, base_conf)), 2)

    @staticmethod
    def format_sources(retrieved_chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sources = []
        seen_refs = set()
        for c in retrieved_chunks:
            meta = c.get("metadata", {})
            filename = meta.get("filename", f"Document #{c.get('document_id', 1)}")
            page = meta.get("page_number", 1)
            el_type = meta.get("element_type", "NarrativeText")
            ref_key = f"{filename}_{page}"
            
            if ref_key not in seen_refs:
                seen_refs.add(ref_key)
                raw_text = c.get("chunk_text", "")
                default_excerpt = raw_text[:160] + "..." if len(raw_text) > 160 else raw_text
                excerpt = c.get("snippet") or default_excerpt
                sources.append({
                    "chunk_id": c.get("id"),
                    "filename": filename,
                    "page_number": page,
                    "element_type": el_type,
                    "score": c.get("score", 0.8),
                    "excerpt": excerpt,
                    "matched_terms": c.get("matched_terms", [])
                })
        return sources

