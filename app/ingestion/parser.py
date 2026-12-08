import re
import os
import collections
from typing import List, Dict, Any, Tuple
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

# Common stop words for keyword extraction
STOP_WORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are",
    "aren't", "as", "at", "be", "because", "been", "before", "being", "below", "between", "both",
    "but", "by", "can't", "cannot", "could", "couldn't", "did", "didn't", "do", "does", "doesn't",
    "doing", "don't", "down", "during", "each", "few", "for", "from", "further", "had", "hadn't",
    "has", "hasn't", "have", "haven't", "having", "he", "he'd", "he'll", "he's", "her", "here",
    "here's", "hers", "herself", "him", "himself", "his", "how", "how's", "i", "i'd", "i'll",
    "i'm", "i've", "if", "in", "into", "is", "isn't", "it", "it's", "its", "itself", "let's",
    "me", "more", "most", "mustn't", "my", "myself", "no", "nor", "not", "of", "off", "on", "once",
    "only", "or", "other", "ought", "our", "ours", "ourselves", "out", "over", "own", "same",
    "shan't", "she", "she'd", "she'll", "she's", "should", "shouldn't", "so", "some", "such",
    "than", "that", "that's", "the", "their", "theirs", "them", "themselves", "then", "there",
    "there's", "these", "they", "they'd", "they'll", "they're", "they've", "this", "those",
    "through", "to", "too", "under", "until", "up", "very", "was", "wasn't", "we", "we'd",
    "we'll", "we're", "we've", "were", "weren't", "what", "what's", "when", "when's", "where",
    "where's", "which", "while", "who", "who's", "whom", "why", "why's", "with", "won't", "would",
    "wouldn't", "you", "you'd", "you'll", "you're", "you've", "your", "yours", "yourself", "yourselves"
}

WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5",
    "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5",
    "LPT6", "LPT7", "LPT8", "LPT9"
}


def sanitize_filename(filename: str) -> str:
    """
    Sanitizes uploaded filenames to prevent directory traversal and filesystem injection.
    Strips path separators, null bytes, control characters, and reserved Windows identifiers.
    """
    if not filename:
        return "uploaded_document.pdf"

    base = Path(filename).name
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    base = re.sub(r'[\\/*?:"<>|]', "_", base).strip()
    base = base.lstrip(".-") or "document"

    stem = Path(base).stem.upper()
    if stem in WINDOWS_RESERVED_NAMES:
        base = f"safe_{base}"

    return base[:200]


class ParsedElement:
    def __init__(
        self,
        text: str,
        element_type: str = "NarrativeText",
        page_number: int = 1,
        coordinates: Tuple[int, int, int, int] = (100, 100, 500, 150)
    ):
        self.text = text.strip()
        self.element_type = element_type
        self.page_number = page_number
        self.coordinates = coordinates

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "element_type": self.element_type,
            "page_number": self.page_number,
            "coordinates": list(self.coordinates)
        }


class DocumentParser:
    """Multi-format Document Parser supporting PDF, DOCX, TXT, and Markdown with layout intelligence."""

    @staticmethod
    def _sanitize_text(text: str) -> str:
        """Sanitizes text by removing null bytes and non-printable control characters."""
        if not text:
            return ""
        # Strip null bytes and stray control chars except standard whitespace (\t, \n, \r)
        cleaned = text.replace("\x00", "")
        return re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", "", cleaned)

    @classmethod
    def _read_file_safe(cls, file_path: str) -> str:
        """Reads file content with multi-encoding fallback and control-character sanitization."""
        encodings = ["utf-8", "utf-8-sig", "cp1252", "latin-1"]
        with open(file_path, "rb") as f:
            raw_bytes = f.read()

        for enc in encodings:
            try:
                decoded = raw_bytes.decode(enc)
                normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
                return cls._sanitize_text(normalized)
            except (UnicodeDecodeError, LookupError):
                continue

        # Ultimate fallback with character replacement
        fallback = raw_bytes.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        return cls._sanitize_text(fallback)

    @classmethod
    def validate_magic_bytes(cls, file_path: str, filename: str) -> Tuple[bool, str]:
        """
        Validates file signature / magic bytes to prevent file extension spoofing
        or binary executable injection.
        """
        if not os.path.exists(file_path):
            return False, "File does not exist on disk"

        ext = Path(filename).suffix.lower().lstrip(".")
        try:
            with open(file_path, "rb") as f:
                header = f.read(512)
        except Exception as e:
            return False, f"Could not read file header: {e}"

        # Prevent executable payload uploads
        if header.startswith(b"MZ"):
            return False, "Disallowed executable format (DOS/Windows PE detected)"
        if header.startswith(b"\x7fELF"):
            return False, "Disallowed executable format (Linux ELF detected)"
        if header.startswith(b"\xca\xfe\xba\xbe") or header.startswith(b"\xfe\xed\xfa\xce"):
            return False, "Disallowed binary executable format detected"

        if ext == "pdf":
            if not header.startswith(b"%PDF"):
                return False, "Invalid PDF header: Missing %PDF signature"
            return True, "valid_pdf"

        if ext == "docx":
            if not header.startswith(b"PK\x03\x04"):
                return False, "Invalid DOCX header: Missing PK ZIP signature"
            return True, "valid_docx"

        if ext == "rtf":
            if not header.startswith(b"{\\rtf"):
                return False, "Invalid RTF header: Missing {\\rtf signature"
            return True, "valid_rtf"

        if ext in ("txt", "md", "markdown"):
            if b"\x00" in header:
                return False, "Binary data detected in text document payload"
            return True, "valid_text"

        return True, "valid"

    def parse(self, file_path: str, filename: str) -> Dict[str, Any]:
        ext = Path(filename).suffix.lower()
        if ext == ".pdf":
            elements, total_pages = self._parse_pdf(file_path, filename)
        elif ext in (".docx", ".doc"):
            elements, total_pages = self._parse_docx(file_path)
        elif ext in (".md", ".markdown"):
            elements, total_pages = self._parse_markdown(file_path)
        elif ext == ".rtf":
            elements, total_pages = self._parse_rtf(file_path)
        else:
            elements, total_pages = self._parse_txt(file_path)

        analysis = self._generate_analysis(elements, total_pages, file_path, filename, ext)
        return {
            "elements": [e.to_dict() for e in elements],
            "analysis": analysis,
            "total_pages": total_pages
        }

    def _parse_pdf(self, file_path: str, filename: str) -> Tuple[List[ParsedElement], int]:
        elements: List[ParsedElement] = []
        total_pages = 1

        # Try Unstructured first
        try:
            from unstructured.partition.pdf import partition_pdf
            raw_elements = partition_pdf(filename=file_path)
            for el in raw_elements:
                el_type = type(el).__name__
                page = getattr(el.metadata, "page_number", 1) or 1
                total_pages = max(total_pages, page)
                elements.append(ParsedElement(text=str(el), element_type=el_type, page_number=page))
            return elements, total_pages
        except Exception as e:
            logger.info("Unstructured PDF partition unavailable or failed (%s). Falling back to PyPDF.", e)

        # PyPDF Fallback
        try:
            import pypdf
            reader = pypdf.PdfReader(file_path)
            total_pages = len(reader.pages)
            for idx, page in enumerate(reader.pages):
                text = page.extract_text() or ""
                lines = [line.strip() for line in text.split("\n") if line.strip()]
                for line in lines:
                    if len(line) < 60 and line.isupper():
                        el_type = "Title"
                    elif line.startswith(("-", "*", "•")):
                        el_type = "ListItem"
                    elif "|" in line:
                        el_type = "Table"
                    else:
                        el_type = "NarrativeText"
                    elements.append(ParsedElement(text=line, element_type=el_type, page_number=idx + 1))
            return elements, total_pages
        except Exception as e:
            logger.error("PyPDF parsing failed: %s", e)

        # Fallback dummy element if file reading completely fails
        return [ParsedElement(text="Empty or unreadable document content.", element_type="NarrativeText")], 1

    def _parse_docx(self, file_path: str) -> Tuple[List[ParsedElement], int]:
        elements: List[ParsedElement] = []
        try:
            import docx
            doc = docx.Document(file_path)
            total_paragraphs = len(doc.paragraphs)
            page_estimate = max(1, total_paragraphs // 15)

            for idx, p in enumerate(doc.paragraphs):
                text = p.text.strip()
                if not text:
                    continue

                if p.style and "heading" in p.style.name.lower():
                    el_type = "Title"
                elif p.style and "list" in p.style.name.lower() or text.startswith(("-", "*", "•")):
                    el_type = "ListItem"
                else:
                    el_type = "NarrativeText"

                elements.append(ParsedElement(text=text, element_type=el_type, page_number=page_estimate))

            # Parse docx tables
            for table in doc.tables:
                table_lines = []
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    table_lines.append(" | ".join(cells))
                if table_lines:
                    elements.append(
                        ParsedElement(
                            text="\n".join(table_lines),
                            element_type="Table",
                            page_number=page_estimate
                        )
                    )
            return elements, page_estimate
        except Exception as e:
            logger.error("Docx parsing failed: %s", e)
            return [ParsedElement(text="Docx content.", element_type="NarrativeText")], 1

    def _parse_txt(self, file_path: str) -> Tuple[List[ParsedElement], int]:
        elements: List[ParsedElement] = []
        content = self._read_file_safe(file_path)

        paragraphs = [p.strip() for p in content.split("\n\n") if p.strip()]
        total_pages = max(1, len(paragraphs) // 10)

        for idx, para in enumerate(paragraphs):
            page_num = (idx // 10) + 1
            if len(para) < 60 and (para.isupper() or para.endswith(":")):
                el_type = "Title"
            elif any(para.startswith(bullet) for bullet in ("-", "*", "1.", "2.")):
                el_type = "ListItem"
            elif "|" in para:
                el_type = "Table"
            else:
                el_type = "NarrativeText"
            elements.append(ParsedElement(text=para, element_type=el_type, page_number=page_num))

        return elements, total_pages

    def _parse_rtf(self, file_path: str) -> Tuple[List[ParsedElement], int]:
        """Parses Rich Text Format (RTF) documents by stripping control codes."""
        raw_content = self._read_file_safe(file_path)
        # Strip RTF font/color table groups
        cleaned = re.sub(r"\{\\[^{}]*\}", "", raw_content)
        # Replace paragraph and line breaks
        cleaned = re.sub(r"\\(par|line)\b", "\n", cleaned)
        # Strip formatting control words
        cleaned = re.sub(r"\\[a-zA-Z0-9-]+\s?", "", cleaned)
        cleaned = cleaned.replace("{", "").replace("}", "").strip()

        paragraphs = [p.strip() for p in cleaned.split("\n") if p.strip()]
        if not paragraphs:
            return [ParsedElement(text="Empty RTF document.", element_type="NarrativeText")], 1

        elements: List[ParsedElement] = []
        total_pages = max(1, len(paragraphs) // 10)
        for idx, p in enumerate(paragraphs):
            page_num = (idx // 10) + 1
            el_type = "Title" if len(p) < 60 and (p.isupper() or p.endswith(":")) else "NarrativeText"
            elements.append(ParsedElement(text=p, element_type=el_type, page_number=page_num))

        return elements, total_pages

    def _parse_markdown(self, file_path: str) -> Tuple[List[ParsedElement], int]:
        """Parses Markdown files preserving header hierarchy, lists, tables, and code blocks."""
        elements: List[ParsedElement] = []
        content = self._read_file_safe(file_path)
        lines = content.splitlines(keepends=True)

        page_estimate = max(1, len(lines) // 35)
        in_code_block = False
        code_lines = []

        for idx, line in enumerate(lines):
            stripped = line.strip()
            if not stripped:
                continue

            page_num = max(1, (idx // 35) + 1)

            if stripped.startswith("```"):
                if in_code_block:
                    in_code_block = False
                    elements.append(
                        ParsedElement(
                            text="\n".join(code_lines),
                            element_type="CodeBlock",
                            page_number=page_num
                        )
                    )
                    code_lines = []
                else:
                    in_code_block = True
                continue

            if in_code_block:
                code_lines.append(line.rstrip())
                continue

            if stripped.startswith("#"):
                header_text = stripped.lstrip("#").strip()
                elements.append(
                    ParsedElement(
                        text=header_text,
                        element_type="Title",
                        page_number=page_num
                    )
                )
            elif stripped.startswith("|") and stripped.endswith("|"):
                elements.append(
                    ParsedElement(
                        text=stripped,
                        element_type="Table",
                        page_number=page_num
                    )
                )
            elif any(stripped.startswith(b) for b in ("- ", "* ", "+ ")) or re.match(r"^\d+\.\s+", stripped):
                elements.append(
                    ParsedElement(
                        text=stripped,
                        element_type="ListItem",
                        page_number=page_num
                    )
                )
            else:
                elements.append(
                    ParsedElement(
                        text=stripped,
                        element_type="NarrativeText",
                        page_number=page_num
                    )
                )

        if code_lines:
            elements.append(
                ParsedElement(
                    text="\n".join(code_lines),
                    element_type="CodeBlock",
                    page_number=page_estimate
                )
            )

        if not elements:
            elements = [ParsedElement(text="Empty markdown document.", element_type="NarrativeText")]

        return elements, page_estimate

    @classmethod
    def extract_document_properties(cls, file_path: str, filename: str) -> Dict[str, Any]:
        """
        Extracts document-level properties including embedded metadata, title, author,
        creation timestamp, and structural headers across supported formats.
        """
        props: Dict[str, Any] = {
            "title": Path(filename).stem,
            "author": None,
            "created": None,
            "producer": None,
            "format": Path(filename).suffix.lower().lstrip("."),
            "file_size": os.path.getsize(file_path) if os.path.exists(file_path) else 0,
            "has_embedded_metadata": False
        }

        ext = props["format"]

        if ext == "pdf" and os.path.exists(file_path):
            try:
                import pypdf
                reader = pypdf.PdfReader(file_path)
                meta = reader.metadata
                if meta:
                    props["title"] = getattr(meta, "title", None) or props["title"]
                    props["author"] = getattr(meta, "author", None)
                    props["creator"] = getattr(meta, "creator", None)
                    props["producer"] = getattr(meta, "producer", None)
                    props["has_embedded_metadata"] = bool(props["author"] or getattr(meta, "title", None))
            except Exception:
                pass

        elif ext == "docx" and os.path.exists(file_path):
            try:
                import docx
                doc = docx.Document(file_path)
                cp = doc.core_properties
                if cp:
                    props["title"] = cp.title or props["title"]
                    props["author"] = cp.author
                    props["created"] = str(cp.created) if cp.created else None
                    props["has_embedded_metadata"] = bool(cp.title or cp.author)
            except Exception:
                pass

        elif ext in ("md", "markdown") and os.path.exists(file_path):
            content = cls._read_file_safe(file_path)
            # Frontmatter check
            frontmatter_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
            if frontmatter_match:
                fm_text = frontmatter_match.group(1)
                for line in fm_text.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        k = k.strip().lower()
                        v = v.strip().strip("'\"")
                        if k in ("title", "author", "date"):
                            props[k] = v
                            props["has_embedded_metadata"] = True
            else:
                h1_match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
                if h1_match:
                    props["title"] = h1_match.group(1).strip()

        elif ext in ("txt", "rtf") and os.path.exists(file_path):
            content = cls._read_file_safe(file_path)
            lines = [l.strip() for l in content.splitlines() if l.strip()]
            if lines and len(lines[0]) <= 80:
                props["title"] = lines[0]

        return props

    @staticmethod
    def extract_outline(elements: List[ParsedElement]) -> List[Dict[str, Any]]:
        """
        Constructs a structured Table of Contents / document outline from parsed
        heading and title elements, inferring section depth where numbered.
        """
        outline: List[Dict[str, Any]] = []
        seen_titles = set()

        for idx, el in enumerate(elements):
            if el.element_type not in ("Title", "Header"):
                continue

            heading = el.text.strip()
            if not heading or len(heading) > 160:
                continue

            # Deduplicate identical headers appearing repeatedly (e.g., running page headers)
            dedup_key = heading.lower()
            if dedup_key in seen_titles:
                continue
            seen_titles.add(dedup_key)

            # Infer hierarchical depth: e.g. "1." -> level 1, "1.1" -> level 2, "1.1.1" -> level 3
            level = 1
            num_match = re.match(r"^(\d+(?:\.\d+)*)\b", heading)
            if num_match:
                parts = [p for p in num_match.group(1).split(".") if p]
                level = min(4, max(1, len(parts)))

            outline.append({
                "index": len(outline) + 1,
                "element_index": idx,
                "title": heading,
                "level": level,
                "page_number": el.page_number,
                "element_type": el.element_type
            })

        return outline

    @staticmethod
    def extract_key_phrases(text: str, top_n: int = 8) -> List[str]:
        """Extracts frequent meaningful two-word keyphrases (bigrams) excluding stop words."""
        if not text:
            return []
        tokens = re.findall(r"\b[A-Za-z][A-Za-z0-9_-]{2,}\b", text.lower())
        bigrams = []
        for i in range(len(tokens) - 1):
            w1, w2 = tokens[i], tokens[i + 1]
            if w1 not in STOP_WORDS and w2 not in STOP_WORDS and w1 != w2:
                bigrams.append(f"{w1} {w2}")

        if not bigrams:
            return []

        counts = collections.Counter(bigrams)
        return [phrase for phrase, _ in counts.most_common(top_n)]

    def _generate_analysis(
        self,
        elements: List[ParsedElement],
        total_pages: int,
        file_path: str,
        filename: str,
        ext: str
    ) -> Dict[str, Any]:
        """Calculates element distributions, keyword frequencies, and document statistics."""
        element_types_count = collections.Counter([e.element_type for e in elements])
        all_text = " ".join([e.text for e in elements])
        
        words = re.findall(r"\b[A-Za-z0-9_-]{3,}\b", all_text.lower())
        filtered_words = [w for w in words if w not in STOP_WORDS]
        word_freq = collections.Counter(filtered_words)

        top_keywords = [word for word, count in word_freq.most_common(12)]
        top_word_freq = dict(word_freq.most_common(10))

        file_size = os.path.getsize(file_path) if os.path.exists(file_path) else len(all_text)

        total_elements = len(elements)
        avg_len = round(len(all_text) / max(1, total_elements), 1)
        all_word_tokens = re.findall(r"\b\w+\b", all_text.lower())
        total_words = len(all_word_tokens)
        unique_word_count = len(set(all_word_tokens))
        vocabulary_richness = round(unique_word_count / max(1, total_words), 3) if total_words > 0 else 0.0
        estimated_reading_time_minutes = max(1, round(total_words / 200)) if total_words > 0 else 0

        pages_list = sorted(list(set(e.page_number for e in elements))) or [1]

        doc_props = self.extract_document_properties(file_path, filename)
        outline = self.extract_outline(elements)
        top_phrases = self.extract_key_phrases(all_text, top_n=8)

        return {
            "total_elements": total_elements,
            "element_types": dict(element_types_count),
            "element_type_distribution": dict(element_types_count),
            "total_pages": total_pages,
            "total_chunks": total_elements,
            "top_keywords": top_keywords,
            "top_phrases": top_phrases,
            "word_frequency": top_word_freq,
            "total_text_length": len(all_text),
            "total_words": total_words,
            "unique_word_count": unique_word_count,
            "vocabulary_richness": vocabulary_richness,
            "estimated_reading_time_minutes": estimated_reading_time_minutes,
            "average_text_length_per_element": avg_len,
            "page_numbers": pages_list,
            "document_properties": doc_props,
            "outline": outline,
            "outline_sections_count": len(outline),
            "file_info": {
                filename: {
                    "pages": total_pages,
                    "size": file_size,
                    "type": ext,
                    "elements": total_elements
                }
            }
        }


def parse_document(file_path: str, filename: str) -> Dict[str, Any]:
    parser = DocumentParser()
    return parser.parse(file_path, filename)
