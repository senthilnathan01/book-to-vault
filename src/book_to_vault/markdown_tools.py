"""Markdown parsing and rendering helpers."""

from __future__ import annotations

from collections import Counter
from importlib import resources
from pathlib import Path
import re

from .models import MarkdownSignals

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
BULLET_RE = re.compile(r"^\s*[-*+]\s+(.+?)\s*$")
NUMBERED_RE = re.compile(r"^\s*(\d+)\.\s+(.+?)\s*$")
DEFINITION_RE = re.compile(r"^\s*(?:[-*+]\s+)?\*\*(.+?)\*\*:\s*(.+?)\s*$")
WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n?", re.DOTALL)
METADATA_LINE_RE = re.compile(r"^\s*-\s*([^:]+):\s*(.+?)\s*$")

SUMMARY_KEYWORDS = ("important", "matters", "because", "therefore", "so that", "lets", "allows")
NUANCE_KEYWORDS = ("however", "but", "unless", "except", "tradeoff", "constraint", "edge case", "nuance")
CLARIFICATION_KEYWORDS = ("clarif", "confus", "misunder", "earlier", "wrong", "resolved")
MENTAL_MODEL_KEYWORDS = ("think of", "imagine", "analogy", "like ", "intuition", "mental model")
PRACTICAL_KEYWORDS = (
    "system",
    "engineering",
    "implementation",
    "production",
    "performance",
    "latency",
    "memory",
    "runtime",
    "design",
)
PRIOR_KEYWORDS = ("earlier", "prior", "previous", "builds on", "depends on")
LATER_KEYWORDS = ("later", "next", "upcoming", "we will see", "eventually")
EXAMPLE_KEYWORDS = ("for example", "e.g.", "consider", "example")


def normalize_markdown(text: str) -> str:
    """Normalize line endings and trim trailing whitespace."""

    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    normalized = "\n".join(lines).strip()
    return normalized + ("\n" if normalized else "")


def word_count(text: str) -> int:
    """Count words in a deterministic way."""

    return len(re.findall(r"\b\S+\b", text))


def slugify(text: str) -> str:
    """Build a filesystem-safe slug."""

    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug or "untitled"


def unique_preserve(items: list[str]) -> list[str]:
    """Deduplicate while preserving order."""

    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        normalized = item.strip()
        if not normalized:
            continue
        key = normalized.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(normalized)
    return result


def limited(items: list[str], limit: int) -> list[str]:
    """Return up to ``limit`` non-empty unique items."""

    return unique_preserve(items)[:limit]


def fill_template(template_name: str, replacements: dict[str, str]) -> str:
    """Fill a package template using ``{{ key }}`` tokens."""

    template = resources.files("book_to_vault").joinpath("templates", template_name).read_text(encoding="utf-8")
    rendered = template
    for key, value in replacements.items():
        rendered = rendered.replace(f"{{{{ {key} }}}}", value)
    return rendered.strip() + "\n"


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Parse simple YAML-like frontmatter with scalar values only."""

    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    frontmatter_text = match.group(1).strip()
    body = text[match.end() :]
    frontmatter: dict[str, str] = {}
    for line in frontmatter_text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        frontmatter[key.strip()] = value.strip().strip('"').strip("'")
    return frontmatter, body.lstrip("\n")


def dump_frontmatter(values: dict[str, object]) -> str:
    """Render scalar frontmatter for deterministic machine parsing."""

    lines = ["---"]
    for key, value in values.items():
        rendered = str(value).replace("\n", " ").strip()
        lines.append(f"{key}: {rendered}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def split_blocks(text: str) -> list[str]:
    """Split markdown into ordered blocks while preserving fenced code blocks."""

    blocks: list[str] = []
    current: list[str] = []
    in_code_block = False
    for line in text.splitlines():
        if line.startswith("```"):
            in_code_block = not in_code_block
            current.append(line)
            continue
        if not in_code_block and not line.strip():
            if current:
                blocks.append("\n".join(current).strip())
                current = []
            continue
        current.append(line)
    if current:
        blocks.append("\n".join(current).strip())
    return [block for block in blocks if block]


def extract_metadata_lines(text: str) -> dict[str, str]:
    """Extract visible ``- Key: Value`` metadata lines from markdown."""

    metadata: dict[str, str] = {}
    for line in text.splitlines():
        match = METADATA_LINE_RE.match(line)
        if not match:
            continue
        key = slugify(match.group(1)).replace("_", " ")
        metadata[key] = match.group(2).strip()
    return metadata


def sentence_split(text: str) -> list[str]:
    """Split text into candidate sentences."""

    normalized = re.sub(r"\s+", " ", text).strip()
    if not normalized:
        return []
    parts = re.split(r"(?<=[.!?])\s+", normalized)
    return [part.strip() for part in parts if len(part.strip()) >= 30]


def first_matching_sentence(sentences: list[str], keywords: tuple[str, ...], fallback: str) -> str:
    """Return the first sentence containing one of the keywords."""

    lowered_keywords = tuple(keyword.casefold() for keyword in keywords)
    for sentence in sentences:
        lowered = sentence.casefold()
        if any(keyword in lowered for keyword in lowered_keywords):
            return sentence
    return fallback


def collect_sentences(sentences: list[str], keywords: tuple[str, ...], limit: int) -> list[str]:
    """Collect keyword-matching sentences with fallback to leading sentences."""

    lowered_keywords = tuple(keyword.casefold() for keyword in keywords)
    matches = [
        sentence
        for sentence in sentences
        if any(keyword in sentence.casefold() for keyword in lowered_keywords)
    ]
    if matches:
        return limited(matches, limit)
    return limited(sentences, limit)


def extract_markdown_signals(text: str) -> MarkdownSignals:
    """Pull deterministic structural signals from markdown."""

    normalized = normalize_markdown(text)
    headings: list[str] = []
    bullets: list[str] = []
    numbered_groups: list[list[str]] = []
    current_numbered_group: list[str] = []
    paragraphs: list[str] = []
    sentences: list[str] = []
    definitions: list[tuple[str, str]] = []
    candidate_concepts: list[str] = []
    ordered_blocks = split_blocks(normalized)

    for block in ordered_blocks:
        block_lines = block.splitlines()
        is_numbered_group = all(NUMBERED_RE.match(line) for line in block_lines if line.strip())
        if is_numbered_group:
            numbered_groups.append([NUMBERED_RE.match(line).group(2).strip() for line in block_lines if NUMBERED_RE.match(line)])
        elif block_lines and not HEADING_RE.match(block_lines[0]):
            paragraphs.append(block)

        for line in block_lines:
            heading_match = HEADING_RE.match(line)
            if heading_match:
                headings.append(heading_match.group(2).strip())
                continue
            bullet_match = BULLET_RE.match(line)
            if bullet_match:
                bullets.append(bullet_match.group(1).strip())
            numbered_match = NUMBERED_RE.match(line)
            if numbered_match:
                current_numbered_group.append(numbered_match.group(2).strip())
            else:
                if current_numbered_group:
                    numbered_groups.append(current_numbered_group)
                    current_numbered_group = []
            definition_match = DEFINITION_RE.match(line)
            if definition_match:
                term = definition_match.group(1).strip()
                meaning = definition_match.group(2).strip()
                definitions.append((term, meaning))
                candidate_concepts.append(term)

    if current_numbered_group:
        numbered_groups.append(current_numbered_group)

    for paragraph in paragraphs:
        sentences.extend(sentence_split(paragraph))
        candidate_concepts.extend(re.findall(r"\*\*(.+?)\*\*", paragraph))

    questions = [sentence for sentence in sentences if sentence.endswith("?")]
    candidate_concepts.extend(headings)

    return MarkdownSignals(
        headings=limited(headings, 50),
        bullets=limited(bullets, 100),
        numbered_groups=numbered_groups[:10],
        paragraphs=limited(paragraphs, 50),
        sentences=limited(sentences, 150),
        definitions=definitions[:20],
        questions=limited(questions, 20),
        candidate_concepts=limited(candidate_concepts, 50),
        ordered_blocks=ordered_blocks,
    )


def split_into_parts(text: str, max_parts: int = 3) -> list[tuple[str, str]]:
    """Split source text into up to ``max_parts`` ordered chunks."""

    blocks = split_blocks(normalize_markdown(text))
    if not blocks:
        return [("Part 1", "No source content was found in the export.")]

    heading_blocks = [block for block in blocks if HEADING_RE.match(block.splitlines()[0])]
    if heading_blocks:
        parts = [(block.splitlines()[0].lstrip("# ").strip(), block) for block in heading_blocks[:max_parts]]
        if parts:
            return [(f"Part {index} - {title}", content) for index, (title, content) in enumerate(parts, start=1)]

    bucket_size = max(1, len(blocks) // max_parts + (1 if len(blocks) % max_parts else 0))
    parts: list[tuple[str, str]] = []
    for start in range(0, len(blocks), bucket_size):
        chunk = blocks[start : start + bucket_size]
        if not chunk:
            continue
        part_number = len(parts) + 1
        parts.append((f"Part {part_number}", "\n\n".join(chunk).strip()))
        if len(parts) == max_parts:
            break
    return parts


def format_bullets(items: list[str], fallback: str = "None captured yet.") -> str:
    """Render a markdown bullet list."""

    values = limited(items, 20)
    if not values:
        return f"- {fallback}"
    return "\n".join(f"- {item}" for item in values)


def format_definitions(items: list[tuple[str, str]], fallback: str = "No explicit definitions were marked in the source export.") -> str:
    """Render markdown definitions."""

    unique_items: list[tuple[str, str]] = []
    seen: set[str] = set()
    for term, meaning in items:
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique_items.append((term.strip(), meaning.strip()))
    if not unique_items:
        return f"- {fallback}"
    return "\n".join(f"- **{term}**: {meaning}" for term, meaning in unique_items[:12])


def format_workflows(items: list[list[str]], fallback: str = "No explicit step-by-step workflow was detected in the source export.") -> str:
    """Render numbered mechanisms/workflows."""

    if not items:
        return f"### Workflow 1\n1. {fallback}"
    rendered: list[str] = []
    for index, steps in enumerate(items[:3], start=1):
        rendered.append(f"### Workflow {index}")
        for step_number, step in enumerate(steps[:8], start=1):
            rendered.append(f"{step_number}. {step}")
        rendered.append("")
    return "\n".join(rendered).strip()


def format_misunderstandings(items: list[tuple[str, str]], fallback: str = "No explicit misunderstanding/correction pairs were detected.") -> str:
    """Render misunderstanding blocks."""

    if not items:
        return f"- Misunderstanding: {fallback}\n  - Correction: See the walkthrough and key takeaways above."
    rendered: list[str] = []
    for misunderstanding, correction in items[:4]:
        rendered.append(f"- Misunderstanding: {misunderstanding}")
        rendered.append(f"  - Correction: {correction}")
        rendered.append("")
    return "\n".join(rendered).strip()


def format_examples(items: list[tuple[str, str, str]], fallback: str = "No explicit worked example was isolated from the export.") -> str:
    """Render example blocks."""

    if not items:
        return (
            "### Example 1\n"
            f"- Scenario: {fallback}\n"
            "- Explanation: Use the sequential walkthrough content as the detailed example source.\n"
            "- Why it helps: It preserves the original ordering and detail."
        )
    rendered: list[str] = []
    for index, (scenario, explanation, why_it_helps) in enumerate(items[:3], start=1):
        rendered.append(f"### Example {index}")
        rendered.append(f"- Scenario: {scenario}")
        rendered.append(f"- Explanation: {explanation}")
        rendered.append(f"- Why it helps: {why_it_helps}")
        rendered.append("")
    return "\n".join(rendered).strip()


def extract_wikilinks(text: str) -> list[str]:
    """Extract wikilink targets."""

    return limited(WIKILINK_RE.findall(text), 100)


def split_markdown_sections(text: str, target_level: int = 2) -> dict[str, str]:
    """Split markdown content by heading level."""

    _, body = parse_frontmatter(text)
    sections: dict[str, list[str]] = {}
    current_title: str | None = None
    current_lines: list[str] = []

    for line in body.splitlines():
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) == target_level:
            if current_title is not None:
                sections[current_title] = current_lines
            current_title = match.group(2).strip()
            current_lines = []
            continue
        if current_title is not None:
            current_lines.append(line)

    if current_title is not None:
        sections[current_title] = current_lines

    return {title: "\n".join(lines).strip() for title, lines in sections.items()}


def split_subsections(text: str, target_level: int = 3) -> dict[str, str]:
    """Split a markdown fragment by subheading level."""

    sections: dict[str, list[str]] = {}
    current_title: str | None = None
    current_lines: list[str] = []

    for line in text.splitlines():
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) == target_level:
            if current_title is not None:
                sections[current_title] = current_lines
            current_title = match.group(2).strip()
            current_lines = []
            continue
        if current_title is not None:
            current_lines.append(line)

    if current_title is not None:
        sections[current_title] = current_lines

    return {title: "\n".join(lines).strip() for title, lines in sections.items()}


def parse_bullet_values(text: str, label: str | None = None) -> list[str]:
    """Parse bullet values, optionally filtering by a ``- Label:`` prefix."""

    values: list[str] = []
    for line in text.splitlines():
        bullet_match = BULLET_RE.match(line)
        if not bullet_match:
            continue
        value = bullet_match.group(1).strip()
        if label is None:
            values.append(value)
            continue
        prefix = f"{label}:"
        if value.startswith(prefix):
            values.append(value[len(prefix) :].strip())
    return limited(values, 50)


def parse_definitions(text: str) -> list[tuple[str, str]]:
    """Parse markdown definition bullets."""

    items: list[tuple[str, str]] = []
    for line in text.splitlines():
        match = DEFINITION_RE.match(line)
        if match:
            items.append((match.group(1).strip(), match.group(2).strip()))
    return items


def best_candidate_terms(items: list[str], limit: int) -> list[str]:
    """Prefer repeated concise concept candidates."""

    counts = Counter(item.strip() for item in items if 2 <= len(item.strip()) <= 80)
    ranked = [item for item, _ in counts.most_common(limit * 3)]
    return limited(ranked, limit)


def truncate_words(text: str, max_words: int) -> str:
    """Trim text to a maximum word count."""

    words = re.findall(r"\S+", text)
    if len(words) <= max_words:
        return text.strip()
    return " ".join(words[:max_words]).strip() + " ..."
