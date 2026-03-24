"""Configuration loading and path conventions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib

from .errors import ConfigError


@dataclass(frozen=True)
class BookConfig:
    slug: str
    title: str
    author: str


@dataclass(frozen=True)
class VaultConfig:
    path: Path
    allowed_dirs: tuple[str, ...]


@dataclass(frozen=True)
class NamingConfig:
    book_index: str
    global_working_memory: str
    chapter_summary: str
    chapter_dir_format: str
    section_note_format: str


@dataclass(frozen=True)
class WorkspaceConfig:
    exports_dir: Path
    processed_dir: Path


@dataclass(frozen=True)
class BehaviorConfig:
    dry_run: bool
    global_word_hard_max: int


@dataclass(frozen=True)
class PdfConfig:
    min_average_chars_per_page: int
    fallback_chunk_word_count: int
    max_heading_words: int


@dataclass(frozen=True)
class AppConfig:
    book: BookConfig
    vault: VaultConfig
    naming: NamingConfig
    workspace: WorkspaceConfig
    behavior: BehaviorConfig
    pdf: PdfConfig
    config_path: Path
    repo_root: Path

    @property
    def book_root_relative(self) -> Path:
        return Path("01_books") / self.book.slug

    @property
    def concept_root_relative(self) -> Path:
        return Path("02_concepts")

    @property
    def book_system_relative(self) -> Path:
        return self.book_root_relative / "_system"

    def chapter_dir_name(self, chapter_number: int) -> str:
        return self.naming.chapter_dir_format.format(chapter_number=chapter_number)

    def section_note_name(self, section_number: int) -> str:
        return self.naming.section_note_format.format(section_number=section_number)

def _expect_section(data: dict, key: str) -> dict:
    value = data.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"Missing [{key}] section in config.")
    return value


def _resolve_workspace_path(repo_root: Path, raw_path: str) -> Path:
    path = Path(raw_path).expanduser()
    if path.is_absolute():
        return path
    return (repo_root / path).resolve()


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load TOML config from the provided path or repo root."""

    resolved_config_path = Path(config_path or "book_to_vault.toml").expanduser().resolve()
    if not resolved_config_path.exists():
        raise ConfigError(
            f"Config file not found: {resolved_config_path}. "
            "Copy book_to_vault.example.toml to book_to_vault.toml and fill in your book/vault values."
        )

    with resolved_config_path.open("rb") as handle:
        data = tomllib.load(handle)

    repo_root = resolved_config_path.parent.resolve()

    book_data = _expect_section(data, "book")
    vault_data = _expect_section(data, "vault")
    naming_data = _expect_section(data, "naming")
    workspace_data = _expect_section(data, "workspace")
    behavior_data = _expect_section(data, "behavior")
    pdf_data = _expect_section(data, "pdf")

    try:
        allowed_dirs = tuple(str(item) for item in vault_data["allowed_dirs"])
    except KeyError as exc:
        raise ConfigError("Config is missing vault.allowed_dirs.") from exc

    if not allowed_dirs:
        raise ConfigError("vault.allowed_dirs must contain at least one directory.")

    vault_path = Path(vault_data["path"]).expanduser()

    return AppConfig(
        book=BookConfig(
            slug=str(book_data["slug"]),
            title=str(book_data["title"]),
            author=str(book_data["author"]),
        ),
        vault=VaultConfig(
            path=vault_path,
            allowed_dirs=allowed_dirs,
        ),
        naming=NamingConfig(
            book_index=str(naming_data["book_index"]),
            global_working_memory=str(naming_data["global_working_memory"]),
            chapter_summary=str(naming_data["chapter_summary"]),
            chapter_dir_format=str(naming_data["chapter_dir_format"]),
            section_note_format=str(naming_data["section_note_format"]),
        ),
        workspace=WorkspaceConfig(
            exports_dir=_resolve_workspace_path(repo_root, str(workspace_data["exports_dir"])),
            processed_dir=_resolve_workspace_path(repo_root, str(workspace_data["processed_dir"])),
        ),
        behavior=BehaviorConfig(
            dry_run=bool(behavior_data["dry_run"]),
            global_word_hard_max=int(behavior_data["global_word_hard_max"]),
        ),
        pdf=PdfConfig(
            min_average_chars_per_page=int(pdf_data["min_average_chars_per_page"]),
            fallback_chunk_word_count=int(pdf_data["fallback_chunk_word_count"]),
            max_heading_words=int(pdf_data["max_heading_words"]),
        ),
        config_path=resolved_config_path,
        repo_root=repo_root,
    )
