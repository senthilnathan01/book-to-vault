"""Dataclasses shared across the CLI and services."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class SectionMetadata:
    """Normalized metadata for one studied section."""

    book_slug: str
    book_title: str
    book_author: str
    chapter_number: int
    chapter_title: str
    section_number: int
    section_title: str
    date_studied: str
    source_export_path: str | None = None

    @property
    def chapter_tag(self) -> str:
        return f"{self.chapter_number:02d}"

    @property
    def section_tag(self) -> str:
        return f"{self.section_number:02d}"


@dataclass(frozen=True)
class Workflow:
    """A numbered process extracted from a note or source."""

    title: str
    steps: list[str]


@dataclass(frozen=True)
class Misunderstanding:
    """A misunderstanding/correction pair."""

    misunderstanding: str
    correction: str


@dataclass(frozen=True)
class ExampleItem:
    """A concrete example extracted from a note."""

    title: str
    scenario: str
    explanation: str
    why_it_helps: str


@dataclass
class SectionDigest:
    """Structured representation of one generated section note."""

    metadata: SectionMetadata
    source_context: str
    big_picture: str
    why_it_matters: str
    core_ideas: list[dict[str, str]]
    first_principles: str
    sequential_parts: list[tuple[str, str]]
    key_definitions: list[tuple[str, str]]
    mechanisms: list[Workflow]
    important_details: list[str]
    confusions_resolved: list[str]
    better_explanations: list[str]
    distinctions_clearer: list[str]
    corrections: list[str]
    mental_models: list[str]
    practical_relevance: list[str]
    common_misunderstandings: list[Misunderstanding]
    prior_connections: list[str]
    later_connections: list[str]
    examples: list[ExampleItem]
    open_questions: list[str]
    key_takeaways: list[str]
    reusable_notes: list[tuple[str, str]]
    related_concepts: list[str]
    source_excerpt: str = ""
    path: Path | None = None


@dataclass(frozen=True)
class ManagedPaths:
    """Resolved managed vault paths for a section/chapter/book."""

    global_working_memory: Path
    book_index: Path
    chapter_dir: Path
    chapter_summary: Path
    section_note: Path
    concept_dir: Path


@dataclass(frozen=True)
class MarkdownSignals:
    """Signals extracted from markdown for deterministic synthesis."""

    headings: list[str]
    bullets: list[str]
    numbered_groups: list[list[str]]
    paragraphs: list[str]
    sentences: list[str]
    definitions: list[tuple[str, str]]
    questions: list[str]
    candidate_concepts: list[str]
    ordered_blocks: list[str]


@dataclass(frozen=True)
class PdfPage:
    """Extracted text for a single PDF page."""

    page_number: int
    text: str


@dataclass(frozen=True)
class HeadingCandidate:
    """A likely structural heading detected from extracted PDF text."""

    page_number: int
    line_number: int
    text: str
    level: int
    kind: str
    confidence: float


@dataclass(frozen=True)
class PreparedChunk:
    """One chat-ready section or fallback chunk produced from a PDF."""

    chunk_id: str
    chapter_number: int | None
    chapter_title: str | None
    section_number: str | None
    section_title: str | None
    page_start: int
    page_end: int
    text: str
    heading_confidence: str
    output_path: Path | None = None


@dataclass(frozen=True)
class PdfInspectionReport:
    """PDF structure analysis summary."""

    heading_patterns: list[str]
    sample_headings: list[HeadingCandidate]
    chapter_heading_count: int
    section_heading_count: int
    confidence: str
    average_chars_per_page: float


@dataclass
class ValidationReport:
    """Validation results for the managed vault surface."""

    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked_paths: list[Path] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.errors
