"""Rendering and parsing for managed markdown notes."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
import re

from .markdown_tools import (
    CLARIFICATION_KEYWORDS,
    EXAMPLE_KEYWORDS,
    LATER_KEYWORDS,
    MENTAL_MODEL_KEYWORDS,
    NUANCE_KEYWORDS,
    PRACTICAL_KEYWORDS,
    PRIOR_KEYWORDS,
    SUMMARY_KEYWORDS,
    best_candidate_terms,
    collect_sentences,
    dump_frontmatter,
    extract_markdown_signals,
    extract_wikilinks,
    fill_template,
    first_matching_sentence,
    format_bullets,
    format_definitions,
    format_examples,
    format_misunderstandings,
    format_workflows,
    limited,
    normalize_markdown,
    parse_bullet_values,
    parse_definitions,
    parse_frontmatter,
    sentence_split,
    split_into_parts,
    split_markdown_sections,
    split_subsections,
    truncate_words,
    unique_preserve,
    word_count,
)
from .models import ExampleItem, Misunderstanding, SectionDigest, SectionMetadata, Workflow


def _join_sentences(sentences: list[str], max_words: int, fallback: str) -> str:
    if not sentences:
        return fallback
    return truncate_words(" ".join(sentences), max_words)


def _supporting_sentence(sentences: list[str], term: str) -> str:
    for sentence in sentences:
        if term.casefold() in sentence.casefold():
            return sentence
    return f"{term} is a recurring concept in this section and should stay stable across later notes."


def _fallback_definitions(signals) -> list[tuple[str, str]]:
    terms = best_candidate_terms(signals.candidate_concepts, 5)
    return [(term, _supporting_sentence(signals.sentences, term)) for term in terms[:5]]


def _build_misunderstandings(signals) -> list[Misunderstanding]:
    distinctions = [
        sentence
        for sentence in signals.sentences
        if " vs " in sentence.casefold()
        or "rather than" in sentence.casefold()
        or "difference" in sentence.casefold()
        or "not " in sentence.casefold()
    ]
    items: list[Misunderstanding] = []
    for sentence in limited(distinctions, 3):
        items.append(
            Misunderstanding(
                misunderstanding=truncate_words(sentence, 18),
                correction=sentence,
            )
        )
    if items:
        return items
    if signals.sentences:
        return [
            Misunderstanding(
                misunderstanding="Treating the section as disconnected facts.",
                correction="Read the core ideas and sequential walkthrough together so dependencies stay visible.",
            )
        ]
    return []


def _build_examples(signals) -> list[ExampleItem]:
    candidates = [
        sentence for sentence in signals.sentences if any(keyword in sentence.casefold() for keyword in EXAMPLE_KEYWORDS)
    ]
    if not candidates:
        candidates = limited(signals.bullets, 2)
    items: list[ExampleItem] = []
    for index, candidate in enumerate(limited(candidates, 3), start=1):
        items.append(
            ExampleItem(
                title=f"Example {index}",
                scenario=truncate_words(candidate, 24),
                explanation=candidate,
                why_it_helps="It grounds the abstract discussion in a concrete case from the studied material.",
            )
        )
    return items


def _core_ideas_from_signals(signals, metadata: SectionMetadata) -> list[dict[str, str]]:
    candidates = signals.headings or signals.sentences or signals.bullets
    nuance_candidates = collect_sentences(signals.sentences, NUANCE_KEYWORDS, 3)
    dependency_candidates = collect_sentences(signals.sentences, PRIOR_KEYWORDS, 3)
    explanation_sentences = limited(signals.sentences, 6)
    ideas: list[dict[str, str]] = []
    for index in range(3):
        explanation = (
            candidates[index]
            if index < len(candidates)
            else f"Section {metadata.section_number} develops the chapter through source-derived detail preserved below."
        )
        why = (
            explanation_sentences[index]
            if index < len(explanation_sentences)
            else f"This idea matters because it supports the chapter's argument about {metadata.chapter_title}."
        )
        dependencies = (
            dependency_candidates[index]
            if index < len(dependency_candidates)
            else "Depends on earlier definitions and assumptions introduced in the chapter."
        )
        nuance = (
            nuance_candidates[index]
            if index < len(nuance_candidates)
            else "The source includes important caveats and distinctions captured later in this note."
        )
        ideas.append(
            {
                "explanation": truncate_words(explanation, 36),
                "why": truncate_words(why, 40),
                "dependencies": truncate_words(dependencies, 24),
                "nuance": truncate_words(nuance, 28),
            }
        )
    return ideas


def build_section_digest_from_export(metadata: SectionMetadata, export_text: str) -> SectionDigest:
    """Build a high-fidelity section digest from an exported markdown study note."""

    _, body = parse_frontmatter(normalize_markdown(export_text))
    source_text = body.strip() or normalize_markdown(export_text).strip()
    signals = extract_markdown_signals(source_text)

    big_picture = _join_sentences(
        limited(signals.sentences, 3),
        90,
        f"This section covers {metadata.section_title} within Chapter {metadata.chapter_number}: {metadata.chapter_title}.",
    )
    why_it_matters = first_matching_sentence(
        signals.sentences,
        SUMMARY_KEYWORDS + PRACTICAL_KEYWORDS,
        f"This section matters because it advances the book's treatment of {metadata.section_title}.",
    )
    first_principles = _join_sentences(
        limited(signals.sentences, 5),
        150,
        "The section can be rebuilt from the preserved walkthrough and source-derived core ideas.",
    )

    definitions = signals.definitions or _fallback_definitions(signals)
    workflows = [Workflow(title=f"Workflow {index}", steps=steps) for index, steps in enumerate(signals.numbered_groups[:3], start=1)]
    important_details = collect_sentences(signals.sentences, NUANCE_KEYWORDS, 6) or limited(signals.bullets, 6)
    confusions_resolved = collect_sentences(signals.sentences, CLARIFICATION_KEYWORDS, 4)
    better_explanations = collect_sentences(signals.sentences, MENTAL_MODEL_KEYWORDS, 4)
    distinctions_clearer = limited(
        [
            sentence
            for sentence in signals.sentences
            if " vs " in sentence.casefold() or "rather than" in sentence.casefold() or "difference" in sentence.casefold()
        ],
        4,
    )
    corrections = limited(
        [
            sentence
            for sentence in signals.sentences
            if "instead" in sentence.casefold() or "actually" in sentence.casefold() or "not " in sentence.casefold()
        ],
        4,
    )
    mental_models = collect_sentences(signals.sentences, MENTAL_MODEL_KEYWORDS, 4)
    practical_relevance = collect_sentences(signals.sentences, PRACTICAL_KEYWORDS, 5)
    prior_connections = collect_sentences(signals.sentences, PRIOR_KEYWORDS, 4)
    later_connections = collect_sentences(signals.sentences, LATER_KEYWORDS, 4)
    examples = _build_examples(signals)
    open_questions = signals.questions
    takeaways = limited(signals.bullets + signals.sentences, 8)
    reusable_terms = best_candidate_terms([term for term, _ in definitions] + signals.candidate_concepts, 6)
    reusable_notes = [(term, truncate_words(_supporting_sentence(signals.sentences, term), 26)) for term in reusable_terms]

    return SectionDigest(
        metadata=metadata,
        source_context=(
            f"This section sits in Chapter {metadata.chapter_number}: {metadata.chapter_title} "
            f"of {metadata.book_title}, and the ingested note preserves the source export as the detailed record."
        ),
        big_picture=big_picture,
        why_it_matters=truncate_words(why_it_matters, 50),
        core_ideas=_core_ideas_from_signals(signals, metadata),
        first_principles=first_principles,
        sequential_parts=split_into_parts(source_text, max_parts=3),
        key_definitions=definitions[:8],
        mechanisms=workflows,
        important_details=important_details,
        confusions_resolved=confusions_resolved,
        better_explanations=better_explanations,
        distinctions_clearer=distinctions_clearer,
        corrections=corrections,
        mental_models=mental_models,
        practical_relevance=practical_relevance,
        common_misunderstandings=_build_misunderstandings(signals),
        prior_connections=prior_connections,
        later_connections=later_connections,
        examples=examples,
        open_questions=open_questions,
        key_takeaways=takeaways,
        reusable_notes=reusable_notes,
        related_concepts=limited([term for term, _ in reusable_notes], 5),
        source_excerpt=truncate_words(source_text, 250),
    )


def render_section_note(digest: SectionDigest) -> str:
    """Render the final section note markdown."""

    metadata = digest.metadata
    frontmatter = dump_frontmatter(
        {
            "note_type": "section_note",
            "book_slug": metadata.book_slug,
            "book_title": metadata.book_title,
            "book_author": metadata.book_author,
            "chapter_number": metadata.chapter_number,
            "chapter_title": metadata.chapter_title,
            "section_number": metadata.section_number,
            "section_title": metadata.section_title,
            "date_studied": metadata.date_studied,
            "source_export_path": metadata.source_export_path or "",
        }
    )

    workflows = [workflow.steps for workflow in digest.mechanisms]
    sequential_walkthrough = "\n\n".join(
        f"### {title}\n\n{content.strip()}" for title, content in digest.sequential_parts
    )
    examples = [(item.scenario, item.explanation, item.why_it_helps) for item in digest.examples]
    misunderstandings = [(item.misunderstanding, item.correction) for item in digest.common_misunderstandings]
    reusable_notes = "\n".join(
        f"- {term}: {description}" for term, description in digest.reusable_notes
    ) or "- No reusable concept has been isolated yet."
    related_concepts = ""

    content = fill_template(
        "section_note.md",
        {
            "book_title": metadata.book_title,
            "book_author": metadata.book_author,
            "chapter_number": str(metadata.chapter_number),
            "chapter_title": metadata.chapter_title,
            "section_number": str(metadata.section_number),
            "section_title": metadata.section_title,
            "date_studied": metadata.date_studied,
            "source_context": digest.source_context,
            "big_picture": digest.big_picture,
            "why_it_matters": digest.why_it_matters,
            "core_idea_1_explanation": digest.core_ideas[0]["explanation"],
            "core_idea_1_why": digest.core_ideas[0]["why"],
            "core_idea_1_dependencies": digest.core_ideas[0]["dependencies"],
            "core_idea_1_nuance": digest.core_ideas[0]["nuance"],
            "core_idea_2_explanation": digest.core_ideas[1]["explanation"],
            "core_idea_2_why": digest.core_ideas[1]["why"],
            "core_idea_2_dependencies": digest.core_ideas[1]["dependencies"],
            "core_idea_2_nuance": digest.core_ideas[1]["nuance"],
            "core_idea_3_explanation": digest.core_ideas[2]["explanation"],
            "core_idea_3_why": digest.core_ideas[2]["why"],
            "core_idea_3_dependencies": digest.core_ideas[2]["dependencies"],
            "core_idea_3_nuance": digest.core_ideas[2]["nuance"],
            "first_principles": digest.first_principles,
            "sequential_walkthrough": sequential_walkthrough,
            "key_definitions": format_definitions(digest.key_definitions),
            "mechanisms": format_workflows(workflows),
            "important_details": format_bullets(digest.important_details, fallback="The source export did not mark special caveats explicitly."),
            "confusions_resolved": format_bullets(digest.confusions_resolved, fallback="No explicit confusion/resolution markers were found in the export."),
            "better_explanations": format_bullets(digest.better_explanations, fallback="The source mostly relied on direct explanation rather than alternate framing."),
            "distinctions_clearer": format_bullets(digest.distinctions_clearer, fallback="No clear distinction markers were isolated beyond the preserved walkthrough."),
            "corrections": format_bullets(digest.corrections, fallback="No explicit correction to earlier understanding was detected."),
            "mental_models": format_bullets(digest.mental_models, fallback="No explicit analogy or mental model was isolated from the export."),
            "practical_relevance": format_bullets(digest.practical_relevance, fallback="Practical relevance should be inferred from the detailed walkthrough."),
            "common_misunderstandings": format_misunderstandings(misunderstandings),
            "prior_connections": format_bullets(digest.prior_connections, fallback="This section still depends on chapter context and earlier definitions."),
            "later_connections": format_bullets(digest.later_connections, fallback="No explicit later-section connection was inferred from the export."),
            "examples": format_examples(examples),
            "open_questions": format_bullets(digest.open_questions, fallback="No unresolved question was explicitly captured in the export."),
            "key_takeaways": format_bullets(digest.key_takeaways, fallback="See the core ideas and sequential walkthrough."),
            "reusable_notes": reusable_notes,
            "chapter_tag": metadata.chapter_tag,
            "section_tag": metadata.section_tag,
            "book_slug": metadata.book_slug,
            "related_concepts": related_concepts,
        },
    )
    return frontmatter + content


def _parse_workflows_from_section(text: str) -> list[Workflow]:
    workflows: list[Workflow] = []
    for title, content in split_subsections(text).items():
        steps = [line.split(". ", 1)[1].strip() for line in content.splitlines() if re.match(r"^\d+\.\s+", line.strip())]
        if steps:
            workflows.append(Workflow(title=title, steps=steps))
    return workflows


def _parse_misunderstandings(text: str) -> list[Misunderstanding]:
    misunderstandings: list[Misunderstanding] = []
    current: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("- Misunderstanding:"):
            if current.get("misunderstanding") and current.get("correction"):
                misunderstandings.append(
                    Misunderstanding(
                        misunderstanding=current["misunderstanding"],
                        correction=current["correction"],
                    )
                )
            current = {"misunderstanding": stripped.split(":", 1)[1].strip()}
        elif stripped.startswith("- Correction:") or stripped.startswith("  - Correction:"):
            current["correction"] = stripped.split(":", 1)[1].strip()
    if current.get("misunderstanding") and current.get("correction"):
        misunderstandings.append(
            Misunderstanding(
                misunderstanding=current["misunderstanding"],
                correction=current["correction"],
            )
        )
    return misunderstandings


def _parse_examples_from_section(text: str) -> list[ExampleItem]:
    examples: list[ExampleItem] = []
    for title, content in split_subsections(text).items():
        scenario = ""
        explanation = ""
        why_it_helps = ""
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("- Scenario:"):
                scenario = stripped.split(":", 1)[1].strip()
            elif stripped.startswith("- Explanation:"):
                explanation = stripped.split(":", 1)[1].strip()
            elif stripped.startswith("- Why it helps:"):
                why_it_helps = stripped.split(":", 1)[1].strip()
        if scenario or explanation:
            examples.append(
                ExampleItem(
                    title=title,
                    scenario=scenario,
                    explanation=explanation,
                    why_it_helps=why_it_helps,
                )
            )
    return examples


def parse_section_note(text: str, path: Path | None = None) -> SectionDigest:
    """Parse a generated section note back into a digest."""

    frontmatter, body = parse_frontmatter(text)
    sections = split_markdown_sections(text)
    clarifications = split_subsections(sections.get("Clarifications Gained From Discussion", ""))
    metadata = SectionMetadata(
        book_slug=frontmatter.get("book_slug", ""),
        book_title=frontmatter.get("book_title", ""),
        book_author=frontmatter.get("book_author", ""),
        chapter_number=int(frontmatter.get("chapter_number", "0") or 0),
        chapter_title=frontmatter.get("chapter_title", ""),
        section_number=int(frontmatter.get("section_number", "0") or 0),
        section_title=frontmatter.get("section_title", ""),
        date_studied=frontmatter.get("date_studied", ""),
        source_export_path=frontmatter.get("source_export_path") or None,
    )
    core_ideas_section = split_subsections(sections.get("Core Ideas", ""))
    core_ideas: list[dict[str, str]] = []
    for title in ("Core Idea 1", "Core Idea 2", "Core Idea 3"):
        content = core_ideas_section.get(title, "")
        core_ideas.append(
            {
                "explanation": " ".join(parse_bullet_values(content, "Explanation")) or "Not parsed.",
                "why": " ".join(parse_bullet_values(content, "Why it matters")) or "Not parsed.",
                "dependencies": " ".join(parse_bullet_values(content, "Dependencies")) or "Not parsed.",
                "nuance": " ".join(parse_bullet_values(content, "Important nuance")) or "Not parsed.",
            }
        )

    reusable_notes: list[tuple[str, str]] = []
    for line in sections.get("Reusable Notes for Future Linking", "").splitlines():
        wikilink_match = re.match(r"^\s*-\s*\[\[(.+?)\]\]\s*[-—]\s*(.+)$", line)
        plain_match = re.match(r"^\s*-\s*(.+?):\s*(.+)$", line)
        if wikilink_match:
            reusable_notes.append((wikilink_match.group(1).strip(), wikilink_match.group(2).strip()))
        elif plain_match:
            reusable_notes.append((plain_match.group(1).strip(), plain_match.group(2).strip()))

    related_notes_section = sections.get("Related Notes", "")
    digest = SectionDigest(
        metadata=metadata,
        source_context=sections.get("Source Context", "").strip(),
        big_picture=truncate_words(sections.get("Big Picture", "").strip(), 90),
        why_it_matters=truncate_words(sections.get("Why This Section Matters", "").strip(), 60),
        core_ideas=core_ideas,
        first_principles=truncate_words(sections.get("First-Principles Explanation", "").strip(), 150),
        sequential_parts=[(title, content) for title, content in split_subsections(sections.get("Sequential Walkthrough", "")).items()],
        key_definitions=parse_definitions(sections.get("Key Definitions", "")),
        mechanisms=_parse_workflows_from_section(sections.get("Mechanisms / Processes / Algorithms / Workflows", "")),
        important_details=parse_bullet_values(sections.get("Important Details and Nuances", "")),
        confusions_resolved=parse_bullet_values(clarifications.get("Confusions Resolved", "")),
        better_explanations=parse_bullet_values(clarifications.get("Better Explanations Found", "")),
        distinctions_clearer=parse_bullet_values(clarifications.get("Distinctions That Became Clearer", "")),
        corrections=parse_bullet_values(clarifications.get("Corrections to Earlier Understanding", "")),
        mental_models=parse_bullet_values(sections.get("Mental Models and Intuition", "")),
        practical_relevance=parse_bullet_values(sections.get("Practical / Engineering Relevance", "")),
        common_misunderstandings=_parse_misunderstandings(sections.get("Common Misunderstandings", "")),
        prior_connections=parse_bullet_values(sections.get("Connections to Prior Material", "")),
        later_connections=parse_bullet_values(sections.get("Connections to Later Material", "")),
        examples=_parse_examples_from_section(sections.get("Examples", "")),
        open_questions=parse_bullet_values(sections.get("Open Questions / Unresolved Areas", "")),
        key_takeaways=parse_bullet_values(sections.get("Key Takeaways", "")),
        reusable_notes=reusable_notes,
        related_concepts=limited(extract_wikilinks(related_notes_section), 10),
        source_excerpt=truncate_words(body, 250),
        path=path,
    )
    return digest


def _sorted_digests(digests: list[SectionDigest]) -> list[SectionDigest]:
    return sorted(digests, key=lambda item: (item.metadata.chapter_number, item.metadata.section_number))


def _collect_unique_strings(digests: list[SectionDigest], accessor, limit: int) -> list[str]:
    values: list[str] = []
    for digest in _sorted_digests(digests):
        values.extend(accessor(digest))
    return limited(values, limit)


def render_chapter_summary(book_title: str, book_author: str, chapter_number: int, chapter_title: str, digests: list[SectionDigest]) -> str:
    """Render a chapter summary from the current chapter's section digests."""

    ordered = _sorted_digests(digests)
    big_picture_sentences = [digest.big_picture for digest in ordered if digest.big_picture]
    why_it_matters_sentences = [digest.why_it_matters for digest in ordered if digest.why_it_matters]
    chapter_scope = (
        f"This chapter currently includes {len(ordered)} completed section(s), covering "
        f"{', '.join(f'Section {digest.metadata.section_number}: {digest.metadata.section_title}' for digest in ordered)}."
    )
    big_picture = truncate_words(" ".join(big_picture_sentences), 120) if big_picture_sentences else "No section notes have been ingested for this chapter yet."
    why_it_matters = truncate_words(" ".join(why_it_matters_sentences), 100) if why_it_matters_sentences else f"This chapter advances the book's treatment of {chapter_title}."

    idea_candidates = []
    for digest in ordered:
        idea_candidates.extend([idea["explanation"] for idea in digest.core_ideas])
        idea_candidates.extend(digest.key_takeaways)
    idea_candidates = limited(idea_candidates, 9)

    def _idea_field(index: int, fallback: str) -> str:
        return idea_candidates[index] if index < len(idea_candidates) else fallback

    section_breakdown = "\n\n".join(
        [
            "\n".join(
                [
                    f"### Section {digest.metadata.section_number} - {digest.metadata.section_title}",
                    f"- Core idea: {truncate_words(digest.big_picture, 30)}",
                    f"- Important details: {truncate_words(' '.join(digest.important_details) or 'See full section note.', 28)}",
                    f"- Clarifications gained: {truncate_words(' '.join(digest.confusions_resolved + digest.better_explanations) or 'See detailed section note.', 28)}",
                    f"- Link to full section note: [[section_{digest.metadata.section_number:02d}_note]]",
                ]
            )
            for digest in ordered
        ]
    ) or "### Section 1 - Pending\n- Core idea: No section notes have been ingested yet.\n- Important details: Pending.\n- Clarifications gained: Pending.\n- Link to full section note: [[section_note_name]]"

    definitions = []
    glossary = []
    for digest in ordered:
        definitions.extend(digest.key_definitions)
        glossary.extend(digest.key_definitions[:2])

    workflows = [workflow.steps for digest in ordered for workflow in digest.mechanisms]
    misunderstandings = [
        (item.misunderstanding, item.correction)
        for digest in ordered
        for item in digest.common_misunderstandings
    ]
    atomic_concepts = []
    for digest in ordered:
        atomic_concepts.extend(term for term, _ in digest.reusable_notes)

    frontmatter = dump_frontmatter(
        {
            "note_type": "chapter_summary",
            "book_title": book_title,
            "book_author": book_author,
            "chapter_number": chapter_number,
            "chapter_title": chapter_title,
        }
    )
    content = fill_template(
        "chapter_summary.md",
        {
            "book_title": book_title,
            "book_author": book_author,
            "chapter_number": str(chapter_number),
            "chapter_title": chapter_title,
            "chapter_scope": chapter_scope,
            "why_it_matters": why_it_matters,
            "big_picture": big_picture,
            "idea_1_explanation": _idea_field(0, f"{chapter_title} introduces the chapter's primary abstraction."),
            "idea_1_why": _idea_field(1, "This matters because later sections build directly on it."),
            "idea_1_nuance": _idea_field(2, "The chapter distinguishes this idea from nearby but non-equivalent concepts."),
            "idea_2_explanation": _idea_field(3, "The chapter then expands the mechanism or argument behind the idea."),
            "idea_2_why": _idea_field(4, "It matters because it turns isolated facts into a coherent model."),
            "idea_2_nuance": _idea_field(5, "The details matter because the chapter includes constraints and assumptions."),
            "idea_3_explanation": _idea_field(6, "Finally, the chapter connects the idea to practical interpretation and later material."),
            "idea_3_why": _idea_field(7, "It matters because it makes the chapter reusable in future study sessions."),
            "idea_3_nuance": _idea_field(8, "The summary should preserve overlap carefully rather than duplicating section detail."),
            "section_breakdown": section_breakdown,
            "key_definitions": format_definitions(definitions, fallback="No chapter-level definitions have been extracted yet."),
            "mechanisms": format_workflows(workflows, fallback="No numbered mechanism was isolated from the ingested section notes."),
            "technical_nuances": format_bullets(_collect_unique_strings(ordered, lambda item: item.important_details, 8), fallback="See section notes for detailed nuance."),
            "mental_models": format_bullets(_collect_unique_strings(ordered, lambda item: item.mental_models, 6), fallback="No explicit mental models have been isolated yet."),
            "practical_relevance": format_bullets(_collect_unique_strings(ordered, lambda item: item.practical_relevance, 6), fallback="Practical relevance is still emerging across sections."),
            "misunderstandings": format_misunderstandings(misunderstandings, fallback="No stable misunderstanding pattern has been captured yet."),
            "backward_connections": format_bullets(_collect_unique_strings(ordered, lambda item: item.prior_connections, 6), fallback="Earlier dependencies are not explicitly called out yet."),
            "forward_connections": format_bullets(_collect_unique_strings(ordered, lambda item: item.later_connections, 6), fallback="Later connections have not been inferred yet."),
            "questions_resolved": format_bullets(_collect_unique_strings(ordered, lambda item: item.confusions_resolved + item.better_explanations, 6), fallback="No explicit question-resolution bullets were captured yet."),
            "remaining_open_questions": format_bullets(_collect_unique_strings(ordered, lambda item: item.open_questions, 6), fallback="No open questions are currently carried forward from this chapter."),
            "key_takeaways": format_bullets(_collect_unique_strings(ordered, lambda item: item.key_takeaways, 10), fallback="Section notes need to be ingested before chapter takeaways can be synthesized."),
            "atomic_concepts": "\n".join(f"- {concept}" for concept in limited(atomic_concepts, 8)) or "- No atomic concepts isolated yet.",
            "glossary_additions": format_definitions(glossary, fallback="No glossary additions have been isolated yet."),
            "revision_recap": format_bullets(_collect_unique_strings(ordered, lambda item: item.key_takeaways, 7), fallback="No chapter recap is available yet."),
        },
    )
    return frontmatter + content


def render_global_working_memory(book_title: str, book_author: str, digests: list[SectionDigest], word_hard_max: int = 1200) -> str:
    """Render a compact global working memory note from all section digests."""

    ordered = _sorted_digests(digests)
    if ordered:
        last_digest = ordered[-1]
        current_chapter = f"Chapter {last_digest.metadata.chapter_number} - {last_digest.metadata.chapter_title}"
        current_section = f"Section {last_digest.metadata.section_number} - {last_digest.metadata.section_title}"
        last_completed = current_section
        next_section = f"Section {last_digest.metadata.section_number + 1} (next expected section number)"
    else:
        current_chapter = "Not started"
        current_section = "Not started"
        last_completed = "None"
        next_section = "Section 1"

    concept_counter = Counter()
    definitions: list[tuple[str, str]] = []
    for digest in ordered:
        definitions.extend(digest.key_definitions)
        for term, _ in digest.reusable_notes:
            concept_counter[term] += 1
        for concept in digest.related_concepts:
            concept_counter[concept] += 1

    core_concepts = [term for term, _ in concept_counter.most_common(8)]
    stable_definitions = []
    seen_terms: set[str] = set()
    for term, meaning in definitions:
        if term.casefold() in seen_terms:
            continue
        seen_terms.add(term.casefold())
        stable_definitions.append((term, meaning))
        if len(stable_definitions) == 5:
            break

    recent = ordered[-2:] if len(ordered) >= 2 else ordered
    ongoing_themes = _collect_unique_strings(ordered, lambda item: [item.big_picture] + item.key_takeaways[:2], 6)
    recent_clarifications = _collect_unique_strings(recent, lambda item: item.confusions_resolved + item.better_explanations + item.distinctions_clearer, 6)
    reinforcement_points = _collect_unique_strings(ordered, lambda item: item.open_questions or item.important_details[:2], 5)
    assumptions = _collect_unique_strings(ordered, lambda item: item.key_takeaways[:2], 6)
    relationships = _collect_unique_strings(ordered, lambda item: item.prior_connections + item.later_connections, 5)
    carry_forward = _collect_unique_strings(recent, lambda item: item.key_takeaways + [item.big_picture], 10)
    open_questions = _collect_unique_strings(ordered, lambda item: item.open_questions, 5)

    frontmatter = dump_frontmatter(
        {
            "note_type": "global_working_memory",
            "book_title": book_title,
            "book_author": book_author,
        }
    )
    content = fill_template(
        "global_working_memory.md",
        {
            "book_title": book_title,
            "book_author": book_author,
            "current_chapter": current_chapter,
            "current_section": current_section,
            "last_completed_section": last_completed,
            "next_section": next_section,
            "core_concepts": format_bullets(core_concepts, fallback="No concepts have been extracted yet."),
            "stable_definitions": format_definitions(stable_definitions, fallback="No stable definitions have been promoted yet."),
            "ongoing_themes": format_bullets(ongoing_themes, fallback="Themes will appear as sections are ingested."),
            "important_relationships": format_bullets(relationships, fallback="Explicit concept-to-concept relationships have not been captured yet."),
            "established_assumptions": format_bullets(assumptions, fallback="No assumptions are stable enough to carry forward yet."),
            "reinforcement_points": format_bullets(reinforcement_points, fallback="No reinforcement points are currently flagged."),
            "open_questions": format_bullets(open_questions, fallback="There are no open questions currently carried forward."),
            "recent_clarifications": format_bullets(recent_clarifications, fallback="No recent clarification bullets have been captured yet."),
            "carry_forward_summary": format_bullets(carry_forward, fallback="Study more sections to build the carry-forward summary."),
        },
    )
    rendered = frontmatter + content
    if word_count(rendered) <= word_hard_max:
        return rendered

    compact_content = fill_template(
        "global_working_memory.md",
        {
            "book_title": book_title,
            "book_author": book_author,
            "current_chapter": current_chapter,
            "current_section": current_section,
            "last_completed_section": last_completed,
            "next_section": next_section,
            "core_concepts": format_bullets(core_concepts[:5], fallback="No concepts have been extracted yet."),
            "stable_definitions": format_definitions(stable_definitions[:3], fallback="No stable definitions have been promoted yet."),
            "ongoing_themes": format_bullets(ongoing_themes[:4], fallback="Themes will appear as sections are ingested."),
            "important_relationships": format_bullets(relationships[:3], fallback="Explicit concept-to-concept relationships have not been captured yet."),
            "established_assumptions": format_bullets(assumptions[:4], fallback="No assumptions are stable enough to carry forward yet."),
            "reinforcement_points": format_bullets(reinforcement_points[:3], fallback="No reinforcement points are currently flagged."),
            "open_questions": format_bullets(open_questions[:3], fallback="There are no open questions currently carried forward."),
            "recent_clarifications": format_bullets(recent_clarifications[:4], fallback="No recent clarification bullets have been captured yet."),
            "carry_forward_summary": format_bullets(carry_forward[:7], fallback="Study more sections to build the carry-forward summary."),
        },
    )
    return frontmatter + compact_content


def render_book_index(book_slug: str, book_title: str, book_author: str, digests: list[SectionDigest]) -> str:
    """Render the managed book index note."""

    ordered = _sorted_digests(digests)
    grouped: dict[tuple[int, str], list[SectionDigest]] = defaultdict(list)
    for digest in ordered:
        grouped[(digest.metadata.chapter_number, digest.metadata.chapter_title)].append(digest)

    lines = [
        dump_frontmatter(
            {
                "note_type": "book_index",
                "book_slug": book_slug,
                "book_title": book_title,
                "book_author": book_author,
            }
        ).rstrip(),
        "# Book Index",
        "",
        "## Book Metadata",
        f"- Book: {book_title}",
        f"- Author: {book_author}",
        f"- Slug: {book_slug}",
        "",
        "## Progress",
        f"- Completed chapters: {len(grouped)}",
        f"- Completed sections: {len(ordered)}",
        f"- Last completed section: {ordered[-1].metadata.chapter_number}.{ordered[-1].metadata.section_number} - {ordered[-1].metadata.section_title}" if ordered else "- Last completed section: None",
        "",
        "## Managed Notes",
        "- [[global_working_memory]]",
        "",
        "## Chapters",
    ]

    if not ordered:
        lines.extend(
            [
                "",
                "### Chapter 01 - Pending",
                "- Summary: [[chapter_summary]]",
                "- Sections: none yet",
            ]
        )
        return "\n".join(lines).strip() + "\n"

    for (chapter_number, chapter_title), chapter_digests in sorted(grouped.items()):
        lines.extend(
            [
                "",
                f"### Chapter {chapter_number:02d} - {chapter_title}",
                "- Summary: [[chapter_summary]]",
                "- Sections:",
            ]
        )
        for digest in _sorted_digests(chapter_digests):
            lines.append(f"  - [[section_{digest.metadata.section_number:02d}_note]] - {digest.metadata.section_title}")

    return "\n".join(lines).strip() + "\n"
