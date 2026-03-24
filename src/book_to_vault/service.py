"""High-level orchestration for the study-to-vault workflow."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re

from .config import AppConfig, load_config
from .errors import MetadataError
from .markdown_tools import (
    extract_metadata_lines,
    extract_wikilinks,
    normalize_markdown,
    parse_frontmatter,
)
from .models import ManagedPaths, PreparedChunk, SectionDigest, SectionMetadata, ValidationReport
from .pdf_pipeline import inspect_pdf_structure, prepare_sections_from_pdf
from .render import (
    build_section_digest_from_export,
    parse_section_note,
    render_book_index,
    render_chapter_summary,
    render_global_working_memory,
    render_section_note,
)
from .safety import VaultPathGuard

FILENAME_CHAPTER_RE = re.compile(r"(?:^|[_-])ch(?:apter)?[_-]?(\d+)", re.IGNORECASE)
FILENAME_SECTION_RE = re.compile(r"(?:^|[_-])sec(?:tion)?[_-]?(\d+)", re.IGNORECASE)
CHAPTER_TITLE_RE = re.compile(r"^#{1,2}\s*chapter\s+(\d+)\s*[:.\-]?\s*(.+)?$", re.IGNORECASE | re.MULTILINE)
SECTION_TITLE_RE = re.compile(r"^#{1,3}\s*(?:section\s+)?(\d+(?:\.\d+)*)\s*[:.\-]?\s*(.+)?$", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class BookState:
    """Current state of ingested sections grouped by chapter."""

    sections: list[SectionDigest]

    @property
    def chapters(self) -> dict[int, list[SectionDigest]]:
        grouped: dict[int, list[SectionDigest]] = defaultdict(list)
        for digest in sorted(self.sections, key=lambda item: (item.metadata.chapter_number, item.metadata.section_number)):
            grouped[digest.metadata.chapter_number].append(digest)
        return dict(grouped)


class StudyPipeline:
    """Main application service."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.guard = VaultPathGuard(
            vault_root=self.config.vault.path,
            allowed_dirs=self.config.vault.allowed_dirs,
            dry_run=self.config.behavior.dry_run,
        )

    @classmethod
    def from_config_path(cls, config_path: str | Path | None = None) -> "StudyPipeline":
        return cls(load_config(config_path))

    def book_root(self) -> Path:
        return self.guard.ensure_allowed(self.config.book_root_relative)

    def book_system_root(self) -> Path:
        return self.guard.ensure_allowed(self.config.book_system_relative)

    def concept_root(self) -> Path:
        return self.guard.ensure_allowed(self.config.concept_root_relative)

    def chapter_dir(self, chapter_number: int) -> Path:
        return self.book_root() / self.config.chapter_dir_name(chapter_number)

    def global_working_memory_path(self) -> Path:
        return self.book_system_root() / self.config.naming.global_working_memory

    def book_index_path(self) -> Path:
        return self.book_system_root() / self.config.naming.book_index

    def chapter_summary_path(self, chapter_number: int) -> Path:
        return self.chapter_dir(chapter_number) / self.config.naming.chapter_summary

    def section_note_path(self, chapter_number: int, section_number: int) -> Path:
        return self.chapter_dir(chapter_number) / self.config.section_note_name(section_number)

    def managed_paths(self, chapter_number: int, section_number: int) -> ManagedPaths:
        return ManagedPaths(
            global_working_memory=self.global_working_memory_path(),
            book_index=self.book_index_path(),
            chapter_dir=self.chapter_dir(chapter_number),
            chapter_summary=self.chapter_summary_path(chapter_number),
            section_note=self.section_note_path(chapter_number, section_number),
            concept_dir=self.concept_root(),
        )

    def _write_if_missing(self, path: Path, content: str) -> Path | None:
        if path.exists():
            return None
        return self.guard.write_text(path, content)

    def _resolve_repo_path(self, path: str | Path) -> Path:
        candidate = Path(path).expanduser()
        if candidate.is_absolute():
            return candidate.resolve()
        return (self.config.repo_root / candidate).resolve()

    def _extract_frontmatter_value(self, frontmatter: dict[str, str], *keys: str) -> str | None:
        for key in keys:
            if key in frontmatter and frontmatter[key].strip():
                return frontmatter[key].strip()
        return None

    def _infer_metadata_from_export(self, export_path: Path, export_text: str) -> dict[str, str]:
        normalized = normalize_markdown(export_text)
        frontmatter, body = parse_frontmatter(normalized)
        visible_metadata = extract_metadata_lines(body)
        file_stem = export_path.stem

        chapter_number_match = FILENAME_CHAPTER_RE.search(file_stem)
        section_number_match = FILENAME_SECTION_RE.search(file_stem)
        chapter_heading_match = CHAPTER_TITLE_RE.search(body)
        section_heading_match = SECTION_TITLE_RE.search(body)

        first_heading = None
        for line in body.splitlines():
            if line.startswith("#"):
                first_heading = line.lstrip("# ").strip()
                break

        inferred: dict[str, str] = {}
        inferred["book_title"] = (
            self._extract_frontmatter_value(frontmatter, "book_title", "book")
            or visible_metadata.get("book")
            or self.config.book.title
        )
        inferred["book_author"] = (
            self._extract_frontmatter_value(frontmatter, "book_author", "author")
            or visible_metadata.get("author")
            or self.config.book.author
        )
        inferred["chapter_number"] = (
            self._extract_frontmatter_value(frontmatter, "chapter_number")
            or visible_metadata.get("chapter number")
            or (chapter_heading_match.group(1) if chapter_heading_match else None)
            or (chapter_number_match.group(1) if chapter_number_match else None)
            or ""
        )
        inferred["chapter_title"] = (
            self._extract_frontmatter_value(frontmatter, "chapter_title")
            or visible_metadata.get("chapter title")
            or (chapter_heading_match.group(2).strip() if chapter_heading_match and chapter_heading_match.group(2) else None)
            or ""
        )
        inferred["section_number"] = (
            self._extract_frontmatter_value(frontmatter, "section_number")
            or visible_metadata.get("section number")
            or (section_number_match.group(1) if section_number_match else None)
            or (section_heading_match.group(1).split(".")[-1] if section_heading_match else None)
            or ""
        )
        inferred["section_title"] = (
            self._extract_frontmatter_value(frontmatter, "section_title")
            or visible_metadata.get("section title")
            or (section_heading_match.group(2).strip() if section_heading_match and section_heading_match.group(2) else None)
            or first_heading
            or ""
        )
        inferred["date_studied"] = (
            self._extract_frontmatter_value(frontmatter, "date_studied")
            or visible_metadata.get("date studied")
            or date.today().isoformat()
        )
        return inferred

    def _resolve_section_metadata(
        self,
        export_path: Path,
        export_text: str,
        chapter_number: int | None,
        chapter_title: str | None,
        section_number: int | None,
        section_title: str | None,
        date_studied: str | None,
    ) -> SectionMetadata:
        inferred = self._infer_metadata_from_export(export_path, export_text)

        resolved_chapter_number = chapter_number or int(inferred["chapter_number"] or 0)
        resolved_section_number = section_number or int(inferred["section_number"] or 0)
        resolved_chapter_title = chapter_title or inferred["chapter_title"]
        resolved_section_title = section_title or inferred["section_title"]
        resolved_date_studied = date_studied or inferred["date_studied"]

        missing: list[str] = []
        if not resolved_chapter_number:
            missing.append("chapter number")
        if not resolved_chapter_title:
            missing.append("chapter title")
        if not resolved_section_number:
            missing.append("section number")
        if not resolved_section_title:
            missing.append("section title")
        if missing:
            raise MetadataError(
                "Unable to resolve required metadata from the export. Missing: "
                + ", ".join(missing)
                + ". Provide the missing values through CLI flags."
            )

        return SectionMetadata(
            book_slug=self.config.book.slug,
            book_title=inferred["book_title"],
            book_author=inferred["book_author"],
            chapter_number=resolved_chapter_number,
            chapter_title=resolved_chapter_title,
            section_number=resolved_section_number,
            section_title=resolved_section_title,
            date_studied=resolved_date_studied,
            source_export_path=str(export_path),
        )

    def _load_section_digests(self, chapter_number: int | None = None) -> list[SectionDigest]:
        root = self.book_root()
        if not root.exists():
            return []

        digests: list[SectionDigest] = []
        chapter_dirs = [self.chapter_dir(chapter_number)] if chapter_number is not None else sorted(root.glob("chapter_*"))
        for chapter_dir in chapter_dirs:
            if not chapter_dir.exists():
                continue
            for note_path in sorted(chapter_dir.glob("section_*_note.md")):
                note_text = self.guard.read_text(note_path)
                digests.append(parse_section_note(note_text, path=note_path))
        return digests

    def list_book_state(self) -> BookState:
        return BookState(sections=self._load_section_digests())

    def init_book(self, chapter_count: int = 0) -> list[Path]:
        """Create the managed target structure without leaving allowed roots."""

        changed: list[Path] = []
        for directory in (self.book_root(), self.book_system_root(), self.concept_root()):
            changed.append(self.guard.mkdir(directory))

        global_memory = self._write_if_missing(
            self.global_working_memory_path(),
            render_global_working_memory(
                book_title=self.config.book.title,
                book_author=self.config.book.author,
                digests=[],
                word_hard_max=self.config.behavior.global_word_hard_max,
            ),
        )
        if global_memory is not None:
            changed.append(global_memory)

        book_index = self._write_if_missing(
            self.book_index_path(),
            render_book_index(
                book_slug=self.config.book.slug,
                book_title=self.config.book.title,
                book_author=self.config.book.author,
                digests=[],
            ),
        )
        if book_index is not None:
            changed.append(book_index)

        for chapter_number in range(1, chapter_count + 1):
            chapter_dir = self.guard.mkdir(self.chapter_dir(chapter_number))
            changed.append(chapter_dir)
            chapter_summary = self._write_if_missing(
                self.chapter_summary_path(chapter_number),
                render_chapter_summary(
                    book_title=self.config.book.title,
                    book_author=self.config.book.author,
                    chapter_number=chapter_number,
                    chapter_title=f"Chapter {chapter_number}",
                    digests=[],
                ),
            )
            if chapter_summary is not None:
                changed.append(chapter_summary)

        return _dedupe_paths(changed)

    def ingest_section(
        self,
        export_path: str | Path,
        chapter_number: int | None = None,
        chapter_title: str | None = None,
        section_number: int | None = None,
        section_title: str | None = None,
        date_studied: str | None = None,
    ) -> list[Path]:
        """Ingest an exported markdown section note and rebuild derived notes."""

        resolved_export_path = self._resolve_repo_path(export_path)
        export_text = resolved_export_path.read_text(encoding="utf-8")
        metadata = self._resolve_section_metadata(
            export_path=resolved_export_path,
            export_text=export_text,
            chapter_number=chapter_number,
            chapter_title=chapter_title,
            section_number=section_number,
            section_title=section_title,
            date_studied=date_studied,
        )

        paths = self.managed_paths(metadata.chapter_number, metadata.section_number)
        self.guard.mkdir(paths.chapter_dir)
        self.guard.mkdir(paths.chapter_dir.parent)
        digest = build_section_digest_from_export(metadata, export_text)
        section_note_path = self.guard.write_text(paths.section_note, render_section_note(digest))

        changed = [section_note_path]
        changed.extend(self.rebuild_chapter(metadata.chapter_number, chapter_title=metadata.chapter_title))
        changed.extend(self.rebuild_global())
        return _dedupe_paths(changed)

    def rebuild_chapter(self, chapter_number: int, chapter_title: str | None = None) -> list[Path]:
        """Recompute a chapter summary from its section notes."""

        digests = self._load_section_digests(chapter_number=chapter_number)
        if chapter_title is None:
            chapter_title = digests[0].metadata.chapter_title if digests else f"Chapter {chapter_number}"
        summary_path = self.chapter_summary_path(chapter_number)
        self.guard.mkdir(summary_path.parent)
        written = self.guard.write_text(
            summary_path,
            render_chapter_summary(
                book_title=self.config.book.title,
                book_author=self.config.book.author,
                chapter_number=chapter_number,
                chapter_title=chapter_title,
                digests=digests,
            ),
        )
        changed = [written]
        changed.extend(self._refresh_book_index())
        return _dedupe_paths(changed)

    def rebuild_global(self) -> list[Path]:
        """Recompute global working memory from all ingested section notes."""

        digests = self._load_section_digests()
        global_path = self.guard.write_text(
            self.global_working_memory_path(),
            render_global_working_memory(
                book_title=self.config.book.title,
                book_author=self.config.book.author,
                digests=digests,
                word_hard_max=self.config.behavior.global_word_hard_max,
            ),
        )
        changed = [global_path]
        changed.extend(self._refresh_book_index(digests=digests))
        return _dedupe_paths(changed)

    def _refresh_book_index(self, digests: list[SectionDigest] | None = None) -> list[Path]:
        digests = digests if digests is not None else self._load_section_digests()
        return [
            self.guard.write_text(
                self.book_index_path(),
                render_book_index(
                    book_slug=self.config.book.slug,
                    book_title=self.config.book.title,
                    book_author=self.config.book.author,
                    digests=digests,
                ),
            )
        ]

    def validate_vault(self) -> ValidationReport:
        """Validate the managed vault area."""

        report = ValidationReport()

        for required_dir in (self.book_root(), self.book_system_root(), self.concept_root()):
            if not required_dir.exists():
                report.errors.append(f"Missing managed directory: {required_dir}")
            else:
                report.checked_paths.append(required_dir)

        required_files = [self.global_working_memory_path(), self.book_index_path()]
        for path in required_files:
            if not path.exists():
                report.errors.append(f"Missing required managed file: {path}")
            else:
                report.checked_paths.append(path)

        book_root = self.book_root()
        all_managed_files: list[Path] = []
        if book_root.exists():
            for path in sorted(book_root.rglob("*.md")):
                all_managed_files.append(path)
        concept_root = self.concept_root()
        if concept_root.exists():
            for path in sorted(concept_root.rglob("*.md")):
                all_managed_files.append(path)
        if self.global_working_memory_path().exists():
            all_managed_files.append(self.global_working_memory_path())

        known_stems = {path.stem for path in all_managed_files}
        chapter_dir_re = re.compile(r"^chapter_\d+$")
        section_note_re = re.compile(r"^section_\d+_note\.md$")
        book_system_root = self.book_system_root()

        for path in all_managed_files:
            report.checked_paths.append(path)
            self.guard.ensure_allowed(path)
            if (
                path.parent != book_root
                and path.parent.parent == book_root
                and path.parent != book_system_root
                and not chapter_dir_re.match(path.parent.name)
            ):
                report.errors.append(f"Unexpected chapter directory name: {path.parent.name}")
            if path.name.endswith("_note.md") and not section_note_re.match(path.name):
                report.errors.append(f"Unexpected section note filename: {path}")
            if path.name == self.config.naming.chapter_summary and not chapter_dir_re.match(path.parent.name):
                report.errors.append(f"Chapter summary is not inside a chapter directory: {path}")
            if path.name in {self.config.naming.book_index, self.config.naming.global_working_memory} and path.parent != book_system_root:
                report.errors.append(f"Book system file is not inside the per-book _system directory: {path}")

            text = path.read_text(encoding="utf-8")
            links = extract_wikilinks(text)
            for raw_link in links:
                target = raw_link.split("|", 1)[0].split("#", 1)[0].strip()
                if not target:
                    continue
                if target in {"chapter_summary", "global_working_memory"} and target not in known_stems:
                    report.errors.append(f"Required link target is missing: [[{target}]] referenced from {path}")
                    continue
                if target.startswith("section_") and target not in known_stems:
                    report.errors.append(f"Section note link target is missing: [[{target}]] referenced from {path}")
                    continue
                if target not in known_stems:
                    report.warnings.append(f"Unresolved optional link: [[{target}]] referenced from {path}")

        chapter_dirs = sorted(book_root.glob("chapter_*")) if book_root.exists() else []
        for chapter_dir in chapter_dirs:
            if not chapter_dir_re.match(chapter_dir.name):
                report.errors.append(f"Unexpected chapter directory name: {chapter_dir}")
                continue
            summary_path = chapter_dir / self.config.naming.chapter_summary
            if list(chapter_dir.glob("section_*_note.md")) and not summary_path.exists():
                report.errors.append(f"Chapter summary missing for populated chapter directory: {chapter_dir}")

        return report

    def inspect_pdf_structure(self, pdf_path: str | Path, book_title: str | None = None, author: str | None = None):
        resolved_pdf_path = self._resolve_repo_path(pdf_path)
        return inspect_pdf_structure(
            pdf_path=resolved_pdf_path,
            config=self.config,
            book_title=book_title or self.config.book.title,
            author=author or self.config.book.author,
        )

    def prepare_sections(
        self,
        pdf_path: str | Path,
        book_title: str | None = None,
        author: str | None = None,
        output_dir: str | Path | None = None,
    ) -> list[PreparedChunk]:
        resolved_pdf_path = self._resolve_repo_path(pdf_path)
        resolved_output_dir = (
            self._resolve_repo_path(output_dir)
            if output_dir is not None
            else self.config.workspace.processed_dir
        )
        return prepare_sections_from_pdf(
            pdf_path=resolved_pdf_path,
            output_dir=resolved_output_dir,
            config=self.config,
            book_title=book_title or self.config.book.title,
            author=author or self.config.book.author,
        )


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    deduped: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        deduped.append(path)
    return deduped
