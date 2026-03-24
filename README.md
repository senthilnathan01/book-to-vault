# book-to-vault

`book-to-vault` is a local-first Python CLI for turning technical book study sessions into durable Obsidian notes, while enforcing a strict two-repo boundary:

- This repo contains all app code, config, templates, tests, and intermediate processing files.
- A separate vault repo receives the final markdown notes.
- The app refuses to write outside explicitly allowed target directories inside that vault repo.

## What V1 does

V1 supports the full manual study workflow:

1. Prepare chat-ready chapter files from a technical PDF.
2. Study one chapter in ChatGPT or Claude.
3. Save the exported markdown locally.
4. Ingest that export into the target vault repo as:
   - `section_note.md` style section memory
   - `chapter_summary.md`
   - `global_working_memory.md`

The implementation is markdown-first, deterministic, and safe by default. It uses rule-based parsing and synthesis so the repo stays provider-agnostic and works without hidden online dependencies.

## Two-repo architecture

This repository is the app/code repo.

The app is configured per book through a local `book_to_vault.toml` file that you create from the example file. The app is only allowed to write inside the directories you list there, for example:

- `01_books/<book_slug>/`
- `02_concepts/`

Any attempted write outside those directories is blocked by path-safety checks.

## Config

Copy [`book_to_vault.example.toml`](/Users/tsn/Documents/book-to-vault/book_to_vault.example.toml) to `book_to_vault.toml` and fill in:

- book metadata
- vault path
- allowed target directories
- naming conventions
- workspace directories for exports and processed chapter files
- optional dry-run behavior
- PDF chunking thresholds

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp book_to_vault.example.toml book_to_vault.toml
```

## CLI commands

The CLI entrypoint is `book-to-vault`.

### Initialize the target vault book area

```bash
book-to-vault init-book
```

This creates, only inside the allowed vault folders:

- `01_books/<book_slug>/_system/global_working_memory.md`
- `01_books/<book_slug>/_system/book_index.md`
- `01_books/<book_slug>/chapter_XX/`
- `02_concepts/`

### Prepare chat-ready chapter files from a PDF

```bash
book-to-vault inspect-pdf-structure --pdf-path /path/to/book.pdf
book-to-vault prepare-sections --pdf-path /path/to/book.pdf
```

Prepared chapter files are written inside this app repo, not the vault repo:

- `data/processed/`

Each generated file includes:

- book/author metadata
- inferred chapter identifiers
- source page range
- chunk id
- clean extracted chapter text intended to be paired with `global_working_memory.md` during study chats

The output is flat, with one file per chapter when chapter boundaries are detected:

- `data/processed/chapter01.md`
- `data/processed/chapter02.md`

If the PDF is image-based or text extraction is too poor, the command fails clearly and tells you OCR is needed.

### Ingest a studied section export

```bash
book-to-vault ingest-section \
  --export-path data/exports/ch01_sec02_export.md \
  --chapter-number 1 \
  --chapter-title "Chapter Title" \
  --section-number 2 \
  --section-title "Section Title"
```

This command:

1. validates the export path
2. builds a high-fidelity section note
3. updates the chapter summary
4. regenerates global working memory from current book state
5. updates the book index
6. prints the changed target paths

### Rebuild synthesized files

```bash
book-to-vault rebuild-chapter --chapter-number 1 --chapter-title "Chapter Title"
book-to-vault rebuild-global
```

### Validate the managed vault area

```bash
book-to-vault validate-vault
```

This checks:

- required files exist
- managed files stay inside allowed directories
- naming conventions match the configured structure
- key Obsidian links resolve within the managed note set

### Inspect current study state

```bash
book-to-vault list-book-state
```

## Manual chat workflow

The intended loop is:

1. Run `prepare-sections` on a book PDF.
2. Choose one generated chapter file from `data/processed/`.
3. Paste that file together with vault `global_working_memory.md` into ChatGPT or Claude.
4. Do the interactive study session.
5. Save the final exported markdown into `data/exports/`.
6. Run `ingest-section` to update long-term knowledge files in the vault repo.

## Intermediate vs final outputs

Intermediate processed chapter files live in this repo:

- `data/processed/chapter01.md`
- `data/processed/chapter02.md`

Manual export files also live in this repo:

- `data/exports/<book_slug>/...`

Final durable knowledge files live in the target vault repo:

- `01_books/<book_slug>/_system/global_working_memory.md`
- `01_books/<book_slug>/_system/book_index.md`
- `01_books/<book_slug>/chapter_XX/chapter_summary.md`
- `01_books/<book_slug>/chapter_XX/section_YY_note.md`
- reserved concept directory under `02_concepts/`

## Notes on vault constraints

The target vault may already contain unrelated content. This app deliberately does not assume ownership of the whole vault.

## Roadmap

- optional LLM-assisted synthesis providers
- stronger frontmatter and glossary exports
- better PDF heading detection using table-of-contents hints
- richer validation and diff reporting
