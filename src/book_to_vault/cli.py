"""Typer CLI entrypoint."""

from __future__ import annotations

from pathlib import Path

import typer

from .errors import BookToVaultError
from .service import StudyPipeline

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Local-first study-to-Obsidian pipeline with vault-safe writes.",
)


def _pipeline(config_path: Path) -> StudyPipeline:
    return StudyPipeline.from_config_path(config_path)


def _echo_paths(title: str, paths: list[Path]) -> None:
    typer.echo(title)
    if not paths:
        typer.echo("- No file changes were required.")
        return
    for path in paths:
        typer.echo(f"- {path}")


def _handle_error(exc: BookToVaultError) -> None:
    typer.secho(str(exc), fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


@app.command("init-book")
def init_book(
    config: Path = typer.Option(Path("book_to_vault.toml"), dir_okay=False, readable=True),
    chapter_count: int = typer.Option(0, min=0, help="Optionally pre-create chapter directories 1..N."),
) -> None:
    """Create the managed target structure inside the allowed vault folders."""

    try:
        changed = _pipeline(config).init_book(chapter_count=chapter_count)
    except BookToVaultError as exc:
        _handle_error(exc)
    _echo_paths("Initialized managed book structure:", changed)


@app.command("ingest-section")
def ingest_section(
    export_path: Path = typer.Option(..., exists=True, dir_okay=False, readable=True, help="Exported markdown file to ingest."),
    config: Path = typer.Option(Path("book_to_vault.toml"), dir_okay=False, readable=True),
    chapter_number: int | None = typer.Option(None, help="Override or supply the chapter number."),
    chapter_title: str | None = typer.Option(None, help="Override or supply the chapter title."),
    section_number: int | None = typer.Option(None, help="Override or supply the section number."),
    section_title: str | None = typer.Option(None, help="Override or supply the section title."),
    date_studied: str | None = typer.Option(None, help="Optional ISO date for the study session."),
) -> None:
    """Ingest one exported section markdown file into the managed vault area."""

    try:
        changed = _pipeline(config).ingest_section(
            export_path=export_path,
            chapter_number=chapter_number,
            chapter_title=chapter_title,
            section_number=section_number,
            section_title=section_title,
            date_studied=date_studied,
        )
    except BookToVaultError as exc:
        _handle_error(exc)
    _echo_paths("Updated managed files:", changed)


@app.command("rebuild-chapter")
def rebuild_chapter(
    chapter_number: int = typer.Option(..., min=1, help="Chapter number to rebuild."),
    config: Path = typer.Option(Path("book_to_vault.toml"), dir_okay=False, readable=True),
    chapter_title: str | None = typer.Option(None, help="Optional override for chapter title."),
) -> None:
    """Recompute one chapter summary from existing section notes."""

    try:
        changed = _pipeline(config).rebuild_chapter(chapter_number=chapter_number, chapter_title=chapter_title)
    except BookToVaultError as exc:
        _handle_error(exc)
    _echo_paths("Rebuilt chapter outputs:", changed)


@app.command("rebuild-global")
def rebuild_global(
    config: Path = typer.Option(Path("book_to_vault.toml"), dir_okay=False, readable=True),
) -> None:
    """Recompute global working memory from all ingested section notes."""

    try:
        changed = _pipeline(config).rebuild_global()
    except BookToVaultError as exc:
        _handle_error(exc)
    _echo_paths("Rebuilt global outputs:", changed)


@app.command("validate-vault")
def validate_vault(
    config: Path = typer.Option(Path("book_to_vault.toml"), dir_okay=False, readable=True),
) -> None:
    """Validate the managed vault area and report any errors or warnings."""

    try:
        report = _pipeline(config).validate_vault()
    except BookToVaultError as exc:
        _handle_error(exc)

    typer.echo("Validation summary:")
    typer.echo(f"- Checked paths: {len(report.checked_paths)}")
    typer.echo(f"- Errors: {len(report.errors)}")
    typer.echo(f"- Warnings: {len(report.warnings)}")

    if report.errors:
        typer.secho("\nErrors:", fg=typer.colors.RED)
        for item in report.errors:
            typer.echo(f"- {item}")
    if report.warnings:
        typer.secho("\nWarnings:", fg=typer.colors.YELLOW)
        for item in report.warnings:
            typer.echo(f"- {item}")

    if report.errors:
        raise typer.Exit(code=1)


@app.command("list-book-state")
def list_book_state(
    config: Path = typer.Option(Path("book_to_vault.toml"), dir_okay=False, readable=True),
) -> None:
    """List the currently ingested chapters and sections."""

    try:
        state = _pipeline(config).list_book_state()
    except BookToVaultError as exc:
        _handle_error(exc)

    typer.echo(f"Book: {state.sections[0].metadata.book_title if state.sections else 'No sections ingested yet'}")
    typer.echo(f"Sections ingested: {len(state.sections)}")
    if not state.sections:
        return
    for chapter_number, digests in state.chapters.items():
        chapter_title = digests[0].metadata.chapter_title
        typer.echo(f"\nChapter {chapter_number:02d} - {chapter_title}")
        for digest in digests:
            typer.echo(f"- Section {digest.metadata.section_number:02d}: {digest.metadata.section_title}")


@app.command("inspect-pdf-structure")
def inspect_pdf_structure_command(
    pdf_path: Path = typer.Option(..., exists=True, dir_okay=False, readable=True, help="Technical book PDF to inspect."),
    config: Path = typer.Option(Path("book_to_vault.toml"), dir_okay=False, readable=True),
    book_title: str | None = typer.Option(None, help="Optional book title override."),
    author: str | None = typer.Option(None, help="Optional author override."),
) -> None:
    """Analyze a PDF and report heading patterns and section-splitting confidence."""

    try:
        report = _pipeline(config).inspect_pdf_structure(pdf_path=pdf_path, book_title=book_title, author=author)
    except BookToVaultError as exc:
        _handle_error(exc)

    typer.echo("PDF structure report:")
    typer.echo(f"- Confidence: {report.confidence}")
    typer.echo(f"- Average chars/page: {report.average_chars_per_page:.1f}")
    typer.echo(f"- Chapter headings detected: {report.chapter_heading_count}")
    typer.echo(f"- Section headings detected: {report.section_heading_count}")
    typer.echo("- Likely heading patterns:")
    for pattern in report.heading_patterns:
        typer.echo(f"  - {pattern}")
    if report.sample_headings:
        typer.echo("- Sample headings:")
        for heading in report.sample_headings[:8]:
            typer.echo(
                f"  - page {heading.page_number}, line {heading.line_number + 1}: "
                f"[{heading.kind}] {heading.text}"
            )


@app.command("prepare-sections")
def prepare_sections(
    pdf_path: Path = typer.Option(..., exists=True, dir_okay=False, readable=True, help="Technical book PDF to split into study-ready chapter files."),
    config: Path = typer.Option(Path("book_to_vault.toml"), dir_okay=False, readable=True),
    book_title: str | None = typer.Option(None, help="Optional book title override."),
    author: str | None = typer.Option(None, help="Optional author override."),
    output_dir: Path | None = typer.Option(None, file_okay=False, help="Optional output directory inside this app repo."),
) -> None:
    """Prepare chat-ready chapter files from a PDF inside this app repo."""

    try:
        chunks = _pipeline(config).prepare_sections(
            pdf_path=pdf_path,
            book_title=book_title,
            author=author,
            output_dir=output_dir,
        )
    except BookToVaultError as exc:
        _handle_error(exc)

    typer.echo(f"Prepared {len(chunks)} chapter file(s):")
    for chunk in chunks:
        typer.echo(
            f"- {chunk.output_path} "
            f"(pages {chunk.page_start}-{chunk.page_end}, confidence={chunk.heading_confidence}, id={chunk.chunk_id})"
        )


if __name__ == "__main__":
    app()
