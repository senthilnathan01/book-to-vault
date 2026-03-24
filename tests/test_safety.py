from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from book_to_vault.errors import VaultSafetyError
from book_to_vault.safety import VaultPathGuard


class VaultPathGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.vault_root = Path(self.temp_dir.name) / "vault"
        self.vault_root.mkdir(parents=True, exist_ok=True)
        self.guard = VaultPathGuard(
            vault_root=self.vault_root,
            allowed_dirs=(
                "01_books/sample_book/",
                "02_concepts/",
            ),
        )

    def test_write_inside_allowed_root_succeeds(self) -> None:
        target = self.guard.write_text(
            self.vault_root / "01_books/sample_book/chapter_01/section_01_note.md",
            "content",
        )
        self.assertTrue(target.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "content")

    def test_write_outside_allowed_root_is_blocked(self) -> None:
        with self.assertRaises(VaultSafetyError):
            self.guard.write_text(self.vault_root / "projects/forbidden.md", "content")

    def test_directory_escape_is_blocked(self) -> None:
        with self.assertRaises(VaultSafetyError):
            self.guard.ensure_allowed(self.vault_root / "01_books/sample_book/../../README.md")
