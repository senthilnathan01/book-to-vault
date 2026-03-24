from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from book_to_vault.config import (
    AppConfig,
    BehaviorConfig,
    BookConfig,
    NamingConfig,
    PdfConfig,
    VaultConfig,
    WorkspaceConfig,
)
from book_to_vault.service import StudyPipeline


def build_test_config(root: Path) -> AppConfig:
    app_root = (root / "app").resolve()
    vault_root = (root / "vault").resolve()
    exports_dir = app_root / "data/exports"
    processed_dir = app_root / "data/processed"
    exports_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)
    vault_root.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        book=BookConfig(
            slug="sample_book",
            title="Sample Book",
            author="Sample Author",
        ),
        vault=VaultConfig(
            path=vault_root,
            allowed_dirs=(
                "01_books/sample_book/",
                "02_concepts/",
            ),
        ),
        naming=NamingConfig(
            book_index="book_index.md",
            global_working_memory="global_working_memory.md",
            chapter_summary="chapter_summary.md",
            chapter_dir_format="chapter_{chapter_number:02d}",
            section_note_format="section_{section_number:02d}_note.md",
        ),
        workspace=WorkspaceConfig(
            exports_dir=exports_dir,
            processed_dir=processed_dir,
        ),
        behavior=BehaviorConfig(
            dry_run=False,
            global_word_hard_max=1200,
        ),
        pdf=PdfConfig(
            min_average_chars_per_page=250,
            fallback_chunk_word_count=1800,
            max_heading_words=14,
        ),
        config_path=(app_root / "book_to_vault.toml").resolve(),
        repo_root=app_root.resolve(),
    )


class StudyPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.config = build_test_config(self.root)
        self.pipeline = StudyPipeline(self.config)

    def _write_export(self, relative_name: str, content: str) -> Path:
        export_path = self.config.workspace.exports_dir / relative_name
        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_text(content, encoding="utf-8")
        return export_path

    def test_managed_paths_route_to_expected_targets(self) -> None:
        paths = self.pipeline.managed_paths(chapter_number=1, section_number=2)
        self.assertEqual(paths.global_working_memory, self.config.vault.path / "01_books/sample_book/_system/global_working_memory.md")
        self.assertEqual(paths.book_index, self.config.vault.path / "01_books/sample_book/_system/book_index.md")
        self.assertEqual(paths.chapter_dir, self.config.vault.path / "01_books/sample_book/chapter_01")
        self.assertEqual(paths.section_note, self.config.vault.path / "01_books/sample_book/chapter_01/section_02_note.md")

    def test_ingest_section_writes_expected_outputs(self) -> None:
        self.pipeline.init_book()
        export_path = self._write_export(
            "ch01_sec02_export.md",
            """
# Context Windows and Recall

- Book: Sample Book
- Author: Sample Author
- Chapter number: 1
- Chapter title: Prompting Foundations
- Section number: 2
- Section title: Context Windows and Recall

Context windows shape how much prior state a model can actively use.

## Why it matters

This affects implementation choices because longer context is not the same thing as stable memory.

## Key ideas

- Retrieval can compensate for finite active context.
- The user must distinguish working memory from long-term note storage.
""".strip(),
        )

        changed = self.pipeline.ingest_section(
            export_path=export_path,
            chapter_number=1,
            chapter_title="Prompting Foundations",
            section_number=2,
            section_title="Context Windows and Recall",
            date_studied="2026-03-25",
        )

        section_note = self.config.vault.path / "01_books/sample_book/chapter_01/section_02_note.md"
        chapter_summary = self.config.vault.path / "01_books/sample_book/chapter_01/chapter_summary.md"
        global_memory = self.config.vault.path / "01_books/sample_book/_system/global_working_memory.md"
        book_index = self.config.vault.path / "01_books/sample_book/_system/book_index.md"

        self.assertIn(section_note, changed)
        self.assertIn(chapter_summary, changed)
        self.assertIn(global_memory, changed)
        self.assertIn(book_index, changed)
        self.assertTrue(section_note.exists())
        self.assertIn("Context Windows and Recall", section_note.read_text(encoding="utf-8"))
        self.assertIn("Prompting Foundations", chapter_summary.read_text(encoding="utf-8"))
        self.assertIn("Current section: Section 2 - Context Windows and Recall", global_memory.read_text(encoding="utf-8"))

    def test_rebuild_chapter_integrates_multiple_sections(self) -> None:
        self.pipeline.init_book()
        first_export = self._write_export(
            "ch01_sec01_export.md",
            """
# What Inference Engineering Optimizes

Inference engineering is about shaping model behavior at inference time.

- The runtime layer matters.
- Prompt structure can change output quality.
""".strip(),
        )
        second_export = self._write_export(
            "ch01_sec02_export.md",
            """
# Context Windows and Recall

Working memory should stay compact.

- Long context is expensive.
- Retrieval keeps recall targeted.
""".strip(),
        )

        self.pipeline.ingest_section(
            export_path=first_export,
            chapter_number=1,
            chapter_title="Prompting Foundations",
            section_number=1,
            section_title="What Inference Engineering Optimizes",
        )
        self.pipeline.ingest_section(
            export_path=second_export,
            chapter_number=1,
            chapter_title="Prompting Foundations",
            section_number=2,
            section_title="Context Windows and Recall",
        )

        chapter_summary_path = self.config.vault.path / "01_books/sample_book/chapter_01/chapter_summary.md"
        chapter_summary = chapter_summary_path.read_text(encoding="utf-8")
        self.assertIn("Section 1 - What Inference Engineering Optimizes", chapter_summary)
        self.assertIn("Section 2 - Context Windows and Recall", chapter_summary)
        self.assertIn("[[section_01_note]]", chapter_summary)
        self.assertIn("[[section_02_note]]", chapter_summary)

    def test_rebuild_global_tracks_latest_section(self) -> None:
        self.pipeline.init_book()
        export_one = self._write_export(
            "ch01_sec01_export.md",
            """
# What Inference Engineering Optimizes

Inference engineering connects prompting to runtime behavior.
""".strip(),
        )
        export_two = self._write_export(
            "ch02_sec01_export.md",
            """
# Retrieval and External Memory

Retrieval lets a system recover detail without keeping every fact in active context.
""".strip(),
        )

        self.pipeline.ingest_section(
            export_path=export_one,
            chapter_number=1,
            chapter_title="Prompting Foundations",
            section_number=1,
            section_title="What Inference Engineering Optimizes",
        )
        self.pipeline.ingest_section(
            export_path=export_two,
            chapter_number=2,
            chapter_title="Retrieval",
            section_number=1,
            section_title="Retrieval and External Memory",
        )

        global_memory = (self.config.vault.path / "01_books/sample_book/_system/global_working_memory.md").read_text(encoding="utf-8")
        self.assertIn("Current chapter: Chapter 2 - Retrieval", global_memory)
        self.assertIn("Current section: Section 1 - Retrieval and External Memory", global_memory)
        self.assertLessEqual(len(global_memory.split()), 1200)

    def test_validate_vault_passes_for_managed_files(self) -> None:
        self.pipeline.init_book(chapter_count=1)
        export_path = self._write_export(
            "ch01_sec01_export.md",
            """
# What Inference Engineering Optimizes

Inference engineering is about shaping model behavior during runtime.
""".strip(),
        )
        self.pipeline.ingest_section(
            export_path=export_path,
            chapter_number=1,
            chapter_title="Prompting Foundations",
            section_number=1,
            section_title="What Inference Engineering Optimizes",
        )

        report = self.pipeline.validate_vault()
        self.assertEqual(report.errors, [])
