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
from book_to_vault.models import PdfPage
from book_to_vault.pdf_pipeline import _chunk_by_headings, _fallback_chunks, _output_path_for_chunk, detect_headings


def build_pdf_test_config(root: Path) -> AppConfig:
    app_root = (root / "app").resolve()
    vault_root = (root / "vault").resolve()
    app_root.mkdir(parents=True, exist_ok=True)
    vault_root.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        book=BookConfig(slug="sample_book", title="Sample Book", author="Sample Author"),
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
            exports_dir=(app_root / "data/exports").resolve(),
            processed_dir=(app_root / "data/processed").resolve(),
        ),
        behavior=BehaviorConfig(
            dry_run=False,
            global_word_hard_max=1200,
        ),
        pdf=PdfConfig(
            min_average_chars_per_page=250,
            fallback_chunk_word_count=50,
            max_heading_words=14,
        ),
        config_path=(app_root / "book_to_vault.toml").resolve(),
        repo_root=app_root.resolve(),
    )


class PdfPipelineHeuristicsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.config = build_pdf_test_config(Path(self.temp_dir.name))

    def test_detect_headings_finds_chapters_and_sections(self) -> None:
        pages = [
            PdfPage(
                page_number=1,
                text="\n".join(
                    [
                        "Chapter 1 Prompting Foundations",
                        "",
                        "1.1 What Inference Engineering Optimizes",
                        "",
                        "Inference engineering is about shaping runtime behavior.",
                    ]
                ),
            )
        ]
        headings = detect_headings(pages, self.config)
        self.assertTrue(any(heading.kind == "chapter" for heading in headings))
        self.assertTrue(any(heading.kind == "section" for heading in headings))

    def test_chunk_by_headings_preserves_chapter_boundaries(self) -> None:
        pages = [
            PdfPage(
                page_number=1,
                text="\n".join(
                    [
                        "Chapter 1 Prompting Foundations",
                        "",
                        "1.1 What Inference Engineering Optimizes",
                        "",
                        "Inference engineering is about shaping runtime behavior over long passages of text so the chunk is substantial enough for the test case.",
                        "",
                        "1.2 Context Windows and Recall",
                        "",
                        "Context windows constrain active memory while retrieval keeps recall targeted over long passages of text for the test case.",
                        "",
                        "Chapter 2 Retrieval",
                        "",
                        "2.1 Retrieval and External Memory",
                        "",
                        "Retrieval lets the system reintroduce only the information needed for the current chapter-level study pass.",
                    ]
                ),
            )
        ]
        report = type("Report", (), {"confidence": "high"})
        chunks = _chunk_by_headings(pages, report, self.config)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].chapter_number, 1)
        self.assertEqual(chunks[1].chapter_number, 2)
        self.assertIsNone(chunks[0].section_number)
        self.assertIn("1.2 Context Windows and Recall", chunks[0].text)

    def test_fallback_chunking_runs_without_headings(self) -> None:
        pages = [
            PdfPage(page_number=1, text=" ".join(["token"] * 60)),
            PdfPage(page_number=2, text=" ".join(["token"] * 60)),
        ]
        chunks = _fallback_chunks(pages, self.config)
        self.assertGreaterEqual(len(chunks), 2)

    def test_output_path_is_flat_chapter_filename(self) -> None:
        chunk = _chunk_by_headings(
            [
                PdfPage(
                    page_number=1,
                    text="\n".join(
                        [
                            "Chapter 1 Prompting Foundations",
                            "",
                            "1.1 What Inference Engineering Optimizes",
                            "",
                            "Inference engineering is about shaping runtime behavior.",
                        ]
                    ),
                )
            ],
            type("Report", (), {"confidence": "high"}),
            self.config,
        )[0]
        output_path = _output_path_for_chunk(self.config.workspace.processed_dir, chunk, 1)
        self.assertEqual(output_path.name, "chapter01.md")
        self.assertEqual(output_path.parent, self.config.workspace.processed_dir)
