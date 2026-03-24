"""PDF inspection and section-preparation pipeline."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
import re

from .config import AppConfig
from .errors import PdfExtractionError
from .markdown_tools import dump_frontmatter, slugify, truncate_words, word_count
from .models import HeadingCandidate, PdfInspectionReport, PdfPage, PreparedChunk

CHAPTER_RE = re.compile(r"^(chapter|chap\.)\s+(\d+)\s*[:.\-]?\s*(.*)$", re.IGNORECASE)
SECTION_RE = re.compile(r"^(\d+(?:\.\d+){1,3})\s+(.+)$")
PAGE_NUMBER_RE = re.compile(r"^(?:page\s+)?\d+\s*$", re.IGNORECASE)
ROMAN_NUMERAL_RE = re.compile(r"^[ivxlcdm]+\s*$", re.IGNORECASE)


def _load_pypdf():
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise PdfExtractionError(
            "The PDF pipeline requires the 'pypdf' package. Install project dependencies first, for example: "
            "pip install -e '.[dev]'"
        ) from exc
    return PdfReader


def _strip_noise_lines(page_lines: list[list[str]]) -> list[list[str]]:
    first_line_counter = Counter()
    last_line_counter = Counter()
    for lines in page_lines:
        non_empty = [line.strip() for line in lines if line.strip()]
        if not non_empty:
            continue
        first_line_counter[non_empty[0]] += 1
        last_line_counter[non_empty[-1]] += 1

    repeated_headers = {
        line
        for line, count in first_line_counter.items()
        if count >= max(2, len(page_lines) // 3) and len(line) <= 120
    }
    repeated_footers = {
        line
        for line, count in last_line_counter.items()
        if count >= max(2, len(page_lines) // 3) and len(line) <= 120
    }

    cleaned_pages: list[list[str]] = []
    for lines in page_lines:
        cleaned: list[str] = []
        for raw_line in lines:
            line = raw_line.rstrip()
            stripped = line.strip()
            if not stripped:
                cleaned.append("")
                continue
            if stripped in repeated_headers or stripped in repeated_footers:
                continue
            if PAGE_NUMBER_RE.match(stripped) or ROMAN_NUMERAL_RE.match(stripped):
                continue
            cleaned.append(line)
        cleaned_pages.append(cleaned)
    return cleaned_pages


def _reflow_lines(lines: list[str]) -> str:
    """Reflow plain wrapped lines while preserving obvious lists and code-like indentation."""

    paragraphs: list[str] = []
    current = ""
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if current:
                paragraphs.append(current.strip())
                current = ""
            continue
        is_heading_like = bool(CHAPTER_RE.match(stripped) or SECTION_RE.match(stripped))
        is_list_like = bool(re.match(r"^[-*+]\s+", stripped) or re.match(r"^\d+\.\s+", stripped))
        is_code_like = line.startswith("    ") or line.startswith("\t")

        if is_heading_like or is_list_like or is_code_like:
            if current:
                paragraphs.append(current.strip())
                current = ""
            paragraphs.append(stripped if not is_code_like else line.rstrip())
            continue

        if not current:
            current = stripped
            continue

        if current.endswith("-"):
            current = current[:-1] + stripped
        else:
            current = current + " " + stripped

    if current:
        paragraphs.append(current.strip())
    return "\n\n".join(paragraphs).strip()


def extract_pdf_pages(pdf_path: Path, config: AppConfig) -> tuple[list[PdfPage], float]:
    """Extract text from a PDF, clean repeated noise, and enforce a minimum quality bar."""

    if not pdf_path.exists():
        raise PdfExtractionError(f"PDF file not found: {pdf_path}")

    PdfReader = _load_pypdf()
    reader = PdfReader(str(pdf_path))
    raw_pages: list[list[str]] = []
    char_counts: list[int] = []

    for page in reader.pages:
        text = page.extract_text() or ""
        raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
        raw_pages.append(raw_lines)
        char_counts.append(len(text.strip()))

    if not raw_pages:
        raise PdfExtractionError(f"No pages were found in PDF: {pdf_path}")

    average_chars = sum(char_counts) / len(char_counts)
    if average_chars < config.pdf.min_average_chars_per_page:
        raise PdfExtractionError(
            f"Extracted text quality is too low from {pdf_path} "
            f"(average {average_chars:.1f} characters/page). OCR is likely required."
        )

    cleaned_page_lines = _strip_noise_lines(raw_pages)
    pages: list[PdfPage] = []
    for index, lines in enumerate(cleaned_page_lines, start=1):
        text = _reflow_lines(lines)
        pages.append(PdfPage(page_number=index, text=text))

    if sum(1 for page in pages if page.text.strip()) <= max(1, len(pages) // 4):
        raise PdfExtractionError(
            f"Most pages in {pdf_path} do not contain usable extractable text after cleanup. OCR is likely required."
        )

    return pages, average_chars


def _classify_heading(line: str, max_heading_words: int) -> tuple[str, int, float] | None:
    stripped = line.strip()
    if not stripped:
        return None
    chapter_match = CHAPTER_RE.match(stripped)
    if chapter_match:
        return ("chapter", 1, 0.98)
    section_match = SECTION_RE.match(stripped)
    if section_match and len(stripped.split()) <= max_heading_words:
        depth = section_match.group(1).count(".") + 2
        return ("section", depth, 0.92)
    if stripped.isupper() and 1 <= len(stripped.split()) <= max_heading_words and not stripped.endswith("."):
        return ("heading", 2, 0.58)
    title_case_words = stripped.split()
    if (
        1 <= len(title_case_words) <= max_heading_words
        and not stripped.endswith(".")
        and sum(word[:1].isupper() for word in title_case_words if word[:1].isalpha()) >= max(1, len(title_case_words) - 1)
    ):
        return ("heading", 3, 0.42)
    return None


def detect_headings(pages: list[PdfPage], config: AppConfig) -> list[HeadingCandidate]:
    """Detect likely chapter/section headings from extracted page text."""

    candidates: list[HeadingCandidate] = []
    for page in pages:
        lines = page.text.splitlines()
        for index, line in enumerate(lines):
            classification = _classify_heading(line, config.pdf.max_heading_words)
            if not classification:
                continue
            kind, level, confidence = classification
            candidates.append(
                HeadingCandidate(
                    page_number=page.page_number,
                    line_number=index,
                    text=line.strip(),
                    level=level,
                    kind=kind,
                    confidence=confidence,
                )
            )
    return candidates


def _report_confidence(chapter_count: int, section_count: int, generic_count: int) -> str:
    if chapter_count >= 1 and section_count >= 3:
        return "high"
    if section_count >= 1 or generic_count >= 4:
        return "medium"
    return "low"


def inspect_pdf_structure(pdf_path: Path, config: AppConfig, book_title: str, author: str) -> PdfInspectionReport:
    """Analyze a PDF and report likely heading patterns and confidence."""

    pages, average_chars = extract_pdf_pages(pdf_path, config)
    headings = detect_headings(pages, config)
    chapter_count = sum(1 for heading in headings if heading.kind == "chapter")
    section_count = sum(1 for heading in headings if heading.kind == "section")
    generic_count = sum(1 for heading in headings if heading.kind == "heading")

    patterns = []
    if chapter_count:
        patterns.append("Chapter N style headings")
    if section_count:
        patterns.append("Decimal section headings like 1.1 or 2.3.4")
    if generic_count:
        patterns.append("Generic uppercase/title-case isolated headings")
    if not patterns:
        patterns.append("No reliable headings detected; fallback chunking likely required")

    confidence = _report_confidence(chapter_count, section_count, generic_count)
    return PdfInspectionReport(
        heading_patterns=patterns,
        sample_headings=headings[:12],
        chapter_heading_count=chapter_count,
        section_heading_count=section_count,
        confidence=confidence,
        average_chars_per_page=average_chars,
    )


def _parse_chapter(line: str) -> tuple[int | None, str | None]:
    match = CHAPTER_RE.match(line.strip())
    if not match:
        return None, None
    number = int(match.group(2))
    title = match.group(3).strip() if match.group(3) else None
    return number, title or f"Chapter {number}"


def _parse_section(line: str, fallback_counter: int) -> tuple[str | None, str | None]:
    match = SECTION_RE.match(line.strip())
    if not match:
        return None, None
    return match.group(1), match.group(2).strip() or f"Section {fallback_counter}"


def _finalize_chunk(
    chunks: list[PreparedChunk],
    chunk_id: str,
    chapter_number: int | None,
    chapter_title: str | None,
    section_number: str | None,
    section_title: str | None,
    page_start: int,
    page_end: int,
    lines: list[str],
    confidence: str,
) -> None:
    text = "\n\n".join(line.strip() for line in lines if line.strip()).strip()
    if not text:
        return
    chunks.append(
        PreparedChunk(
            chunk_id=chunk_id,
            chapter_number=chapter_number,
            chapter_title=chapter_title,
            section_number=section_number,
            section_title=section_title,
            page_start=page_start,
            page_end=page_end,
            text=text,
            heading_confidence=confidence,
        )
    )


def _chunk_by_headings(pages: list[PdfPage], report: PdfInspectionReport, config: AppConfig) -> list[PreparedChunk]:
    headings_by_position: dict[tuple[int, int], HeadingCandidate] = {}
    for heading in detect_headings(pages, config):
        headings_by_position[(heading.page_number, heading.line_number)] = heading

    chunks: list[PreparedChunk] = []
    current_lines: list[str] = []
    current_chapter_number: int | None = None
    current_chapter_title: str | None = None
    current_section_number: str | None = None
    current_section_title: str | None = None
    current_page_start: int = 1
    section_counter_by_chapter: dict[int | None, int] = defaultdict(int)

    for page in pages:
        lines = page.text.splitlines()
        for index, line in enumerate(lines):
            heading = headings_by_position.get((page.page_number, index))
            if heading and heading.kind == "chapter":
                if current_lines:
                    chunk_id = _chunk_id(current_chapter_number, current_section_number, len(chunks) + 1)
                    _finalize_chunk(
                        chunks,
                        chunk_id=chunk_id,
                        chapter_number=current_chapter_number,
                        chapter_title=current_chapter_title,
                        section_number=current_section_number,
                        section_title=current_section_title,
                        page_start=current_page_start,
                        page_end=page.page_number,
                        lines=current_lines,
                        confidence=report.confidence,
                    )
                    current_lines = []
                current_chapter_number, current_chapter_title = _parse_chapter(line)
                current_section_number = None
                current_section_title = None
                current_page_start = page.page_number
                continue
            if heading and heading.kind == "section":
                if current_lines:
                    chunk_id = _chunk_id(current_chapter_number, current_section_number, len(chunks) + 1)
                    _finalize_chunk(
                        chunks,
                        chunk_id=chunk_id,
                        chapter_number=current_chapter_number,
                        chapter_title=current_chapter_title,
                        section_number=current_section_number,
                        section_title=current_section_title,
                        page_start=current_page_start,
                        page_end=page.page_number,
                        lines=current_lines,
                        confidence=report.confidence,
                    )
                    current_lines = []
                section_counter_by_chapter[current_chapter_number] += 1
                current_section_number, parsed_title = _parse_section(line, section_counter_by_chapter[current_chapter_number])
                current_section_title = parsed_title or f"Section {section_counter_by_chapter[current_chapter_number]}"
                current_page_start = page.page_number
                current_lines.append(line.strip())
                continue
            current_lines.append(line)

    if current_lines:
        chunk_id = _chunk_id(current_chapter_number, current_section_number, len(chunks) + 1)
        _finalize_chunk(
            chunks,
            chunk_id=chunk_id,
            chapter_number=current_chapter_number,
            chapter_title=current_chapter_title,
            section_number=current_section_number,
            section_title=current_section_title,
            page_start=current_page_start,
            page_end=pages[-1].page_number,
            lines=current_lines,
            confidence=report.confidence,
        )

    return [chunk for chunk in chunks if chunk.text.strip()]


def _chunk_id(chapter_number: int | None, section_number: str | None, fallback_index: int) -> str:
    if chapter_number is not None and section_number is not None:
        return f"ch{chapter_number:02d}_sec{slugify(section_number)}"
    if chapter_number is not None:
        return f"ch{chapter_number:02d}_chunk{fallback_index:02d}"
    return f"chunk_{fallback_index:02d}"


def _fallback_chunks(pages: list[PdfPage], config: AppConfig) -> list[PreparedChunk]:
    chunks: list[PreparedChunk] = []
    current_lines: list[str] = []
    current_page_start = pages[0].page_number if pages else 1
    current_word_count = 0
    chunk_index = 1
    current_chapter_number: int | None = None
    current_chapter_title: str | None = None

    for page in pages:
        for line in page.text.splitlines():
            chapter_number, chapter_title = _parse_chapter(line)
            if chapter_number is not None:
                current_chapter_number = chapter_number
                current_chapter_title = chapter_title
            current_lines.append(line)
            current_word_count += word_count(line)
            if current_word_count >= config.pdf.fallback_chunk_word_count:
                _finalize_chunk(
                    chunks,
                    chunk_id=_chunk_id(current_chapter_number, None, chunk_index),
                    chapter_number=current_chapter_number,
                    chapter_title=current_chapter_title,
                    section_number=None,
                    section_title=f"Chunk {chunk_index}",
                    page_start=current_page_start,
                    page_end=page.page_number,
                    lines=current_lines,
                    confidence="low",
                )
                chunk_index += 1
                current_lines = []
                current_word_count = 0
                current_page_start = page.page_number + 1

    if current_lines:
        _finalize_chunk(
            chunks,
            chunk_id=_chunk_id(current_chapter_number, None, chunk_index),
            chapter_number=current_chapter_number,
            chapter_title=current_chapter_title,
            section_number=None,
            section_title=f"Chunk {chunk_index}",
            page_start=current_page_start,
            page_end=pages[-1].page_number,
            lines=current_lines,
            confidence="low",
        )
    return chunks


def _render_prepared_chunk(book_title: str, author: str, chunk: PreparedChunk) -> str:
    frontmatter = dump_frontmatter(
        {
            "note_type": "prepared_section",
            "book_title": book_title,
            "book_author": author,
            "chapter_number": chunk.chapter_number or "",
            "chapter_title": chunk.chapter_title or "",
            "section_number": chunk.section_number or "",
            "section_title": chunk.section_title or "",
            "source_page_range": f"{chunk.page_start}-{chunk.page_end}",
            "chunk_id": chunk.chunk_id,
            "heading_confidence": chunk.heading_confidence,
        }
    )
    body = [
        "# Study Chat Prep",
        "",
        "## Metadata",
        f"- Book: {book_title}",
        f"- Author: {author}",
        f"- Chapter number/title: {chunk.chapter_number or 'Unknown'} / {chunk.chapter_title or 'Unknown'}",
        f"- Section number/title: {chunk.section_number or 'Fallback chunk'} / {chunk.section_title or 'Unknown'}",
        f"- Source page range: {chunk.page_start}-{chunk.page_end}",
        f"- Chunk id: {chunk.chunk_id}",
        f"- Heading confidence: {chunk.heading_confidence}",
        "",
        "> Pair this file with `global_working_memory.md` in ChatGPT or Claude during the study chat.",
        "",
        "## Extracted Section Text",
        "",
        chunk.text.strip(),
        "",
    ]
    return frontmatter + "\n".join(body)


def _output_path_for_chunk(output_dir: Path, chunk: PreparedChunk, index: int) -> Path:
    chapter_dir = output_dir
    if chunk.chapter_number is not None:
        chapter_dir = output_dir / f"chapter_{chunk.chapter_number:02d}"
    chapter_dir.mkdir(parents=True, exist_ok=True)

    if chunk.section_number is not None:
        file_name = f"section_{slugify(chunk.section_number)}.md"
    else:
        file_name = f"chunk_{index:02d}.md"
    return chapter_dir / file_name


def prepare_sections_from_pdf(
    pdf_path: Path,
    output_dir: Path,
    config: AppConfig,
    book_title: str,
    author: str,
) -> list[PreparedChunk]:
    """Extract a PDF into chat-ready section files inside the app repo."""

    pages, _ = extract_pdf_pages(pdf_path, config)
    report = inspect_pdf_structure(pdf_path, config, book_title=book_title, author=author)
    if report.confidence in {"high", "medium"} and report.section_heading_count >= 1:
        chunks = _chunk_by_headings(pages, report, config)
    else:
        chunks = _fallback_chunks(pages, config)

    if not chunks:
        raise PdfExtractionError(
            f"No usable chunks were produced from {pdf_path}. The PDF may need OCR or manual heading hints."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    rendered_chunks: list[PreparedChunk] = []
    for index, chunk in enumerate(chunks, start=1):
        output_path = _output_path_for_chunk(output_dir, chunk, index)
        output_path.write_text(_render_prepared_chunk(book_title, author, chunk), encoding="utf-8")
        rendered_chunks.append(
            PreparedChunk(
                chunk_id=chunk.chunk_id,
                chapter_number=chunk.chapter_number,
                chapter_title=chunk.chapter_title,
                section_number=chunk.section_number,
                section_title=chunk.section_title,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                text=chunk.text,
                heading_confidence=chunk.heading_confidence,
                output_path=output_path,
            )
        )
    return rendered_chunks
