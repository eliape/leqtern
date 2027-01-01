"""
The tools the answering model uses to find its way around a topic's PDFs and notes:
search the indexes and the documents' text, look at a document's outline, read pages
(a note's sections), and write the reader's notes when they ask.
"""

import asyncio
import base64
import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from .index import DocIndex, Indexer, page_range, render_outline
from .library import DocInfo, Library, page_name
from .llm import Tool, ToolReply
from .notes import (
    MAX_NOTE_CHARS,
    NoteConflict,
    Notes,
    as_doc,
    join_sections,
    section_title,
    sections,
    title_section,
)

MAX_PAGES_PER_READ = 8
# get_outline gives the full index (section summaries, terms, equations, figures…) for at most
# this many pages at a time; for more it gives the table of contents, which for a long book is
# a small part of the full index.
OUTLINE_DETAIL_PAGES = 40
# Pages read as images during lookups; about half the tokens of a full-size 1568 px page.
READ_IMAGE_SIDE = 1100
SEARCH_RESULTS = 8

STOPWORDS = set(
    "a an and are as at be by for from how in is it of on or that the this to was what when "
    "where which who why with does do did can i me my we our you your about into than then "
    "there these those its their".split()
)


def stem(word: str) -> str:
    """Trim common English endings so "derivatives" matches "derivative"."""
    if len(word) <= 4:
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("es") and word[:-2].endswith(("s", "x", "z", "ch", "sh")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    for suffix in ("ing", "ed"):
        if word.endswith(suffix) and len(word) > len(suffix) + 3:
            return word[: -len(suffix)]
    return word


def terms(text: str) -> list[str]:
    """Lowercased words without stopwords, with plural and verb endings trimmed."""
    words = re.findall(r"[^\W_]+", text.lower())
    out = []
    for w in words:
        if w in STOPWORDS:
            continue
        out.append(stem(w))
    return out


@dataclass
class TopicDoc:
    """A document in the topic being asked about, under a short alias like D1."""

    alias: str
    info: DocInfo
    index: DocIndex | None
    status: dict[str, Any]

    @property
    def note(self) -> bool:
        return self.info.note


class SearchInput(BaseModel):
    query: str = Field(min_length=1)
    docs: list[str] | None = None


class OutlineInput(BaseModel):
    doc: str
    from_page: int | None = None
    to_page: int | None = None


class ReadInput(BaseModel):
    doc: str
    pages: list[int] = Field(min_length=1)
    images: bool = False


class EditNoteInput(BaseModel):
    action: str = Field(pattern="^(create|append|replace_section)$")
    doc: str | None = None
    title: str | None = None
    section: int | None = None
    text: str = ""


TOOLS: list[dict[str, Any]] = [
    {
        "name": "search",
        "description": (
            "Search the topic's documents. Looks through the index (sections, key terms, "
            "definitions, equations, figures, tables) and through the text of every page that "
            "has extractable text. Scanned pages are only found through the index. Returns "
            "matching sections and entries with their pages, and pages whose text matches, "
            "with snippets. Use several short queries with different wordings if the first "
            "finds too little."
        ),
        "eager_input_streaming": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words to look for"},
                "docs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Only these documents, by alias (e.g. D2). Default: all.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_outline",
        "description": (
            "A document's index. For a range of up to "
            f"{OUTLINE_DETAIL_PAGES} PDF pages, or a document that short: its sections with "
            "page ranges and summaries, then its key terms, definitions, equations, figures, "
            "tables and cross-references with pages. For more pages: its table of contents "
            "(chapters and sections with page ranges), from which to ask for the details of "
            "the part you need. For a note: its numbered sections (headings)."
        ),
        "eager_input_streaming": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "doc": {"type": "string", "description": "Document alias, e.g. D1"},
                "from_page": {"type": "integer"},
                "to_page": {"type": "integer"},
            },
            "required": ["doc"],
        },
    },
    {
        "name": "read_pages",
        "description": (
            f"Read up to {MAX_PAGES_PER_READ} pages of a document by PDF page number, or "
            "sections of a note by section number (from get_outline). Pages "
            "with a text layer come back as text; scanned pages come back as images. Set "
            "images to true to see text pages as images instead, which you need for equations, "
            "figures, tables and diagrams, since extracted text garbles them. Answers must be "
            "based on pages you have read, not on the index."
        ),
        "eager_input_streaming": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "doc": {"type": "string", "description": "Document alias, e.g. D1"},
                "pages": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": (
                        "PDF page numbers (not printed page numbers); for a note, section numbers"
                    ),
                },
                "images": {"type": "boolean"},
            },
            "required": ["doc", "pages"],
        },
    },
]


EDIT_NOTE_TOOL: dict[str, Any] = {
    "name": "edit_note",
    # Streamed, so the chat can say what is being written while the note's text arrives.
    "eager_input_streaming": True,
    "description": (
        "Write the reader's notes, only when they ask you to (make a study guide, add this to "
        "my formula sheet, start a plan…). create makes a new note in the topic, with title "
        "and text. append adds text at the end of a note. replace_section replaces one section "
        "(by its number from get_outline or read_pages) with text that includes its heading "
        "line; empty text deletes the section. Write Markdown with #, ## and ### headings and "
        "LaTeX maths ($...$, $$...$$); to-do items as task lines (- [ ] ...), which the reader "
        "can tick. The reader sees each edit in the chat and can undo it."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["create", "append", "replace_section"]},
            "doc": {"type": "string", "description": "The note's alias, e.g. D3 (not for create)"},
            "title": {"type": "string", "description": "A new note's name (create only)"},
            "section": {"type": "integer", "description": "Section number (replace_section)"},
            "text": {"type": "string", "description": "Markdown to write"},
        },
        "required": ["action", "text"],
    },
}


class ToolError(Exception):
    """A problem the model should be told about so it can try again differently."""


class Toolbox:
    """Runs the tools for one question, over the documents of one topic."""

    def __init__(self, library: Library, docs: list[TopicDoc], notes: Notes | None = None) -> None:
        self.library = library
        self.docs = {d.alias: d for d in docs}
        self.notes = notes
        self.pages_read: list[tuple[str, int]] = []

    def doc(self, alias: str) -> TopicDoc:
        found = self.docs.get(alias.strip().upper())
        if not found:
            known = ", ".join(f"{a} ({d.info.name})" for a, d in self.docs.items())
            raise ToolError(f"There is no document {alias!r}. The documents are: {known}.")
        return found

    async def run(self, name: str, raw: Any) -> list[dict[str, Any]] | str:
        """Run a tool. Returns tool-result content: text, or text and image blocks."""
        try:
            if name == "search":
                # Off the event loop: a big topic's text takes a moment to score, and answers
                # streaming meanwhile shouldn't wait for it.
                return await asyncio.to_thread(self.search, SearchInput.model_validate(raw))
            if name == "get_outline":
                return self.outline(OutlineInput.model_validate(raw))
            if name == "read_pages":
                return await self.read(ReadInput.model_validate(raw))
        except ValidationError as error:
            raise ToolError(f"Invalid input for {name}: {error.errors()[0]['msg']}") from error
        raise ToolError(f"There is no tool called {name}.")

    def describe(self, name: str, raw: Any) -> str:
        """What a tool call is doing, in words for the chat."""
        try:
            if name == "search":
                return f"Searched for “{raw.get('query', '')}”"
            if name == "get_outline":
                return f"Looked at the outline of {self.doc(raw['doc']).info.name}"
            if name == "read_pages" and self.doc(raw["doc"]).note:
                return read_note_step(self.doc(raw["doc"]).info, raw["pages"])
            if name == "read_pages":
                doc = self.doc(raw["doc"]).info
                pages = sorted(set(raw["pages"]))
                if len(pages) == 1:
                    where = f"p. {pages[0]}"
                elif pages == list(range(pages[0], pages[-1] + 1)):
                    where = f"pp. {pages[0]}–{pages[-1]}"
                else:
                    where = "pp. " + ", ".join(map(str, pages))
                return f"Read {doc.name}, {where}"
        except (KeyError, TypeError, AttributeError, ToolError):
            pass
        return f"Used {name}"

    def search(self, args: SearchInput) -> str:
        docs = [self.doc(a) for a in args.docs] if args.docs else list(self.docs.values())
        query = terms(args.query)
        if not query:
            raise ToolError("The query has no searchable words.")
        phrase = " ".join(args.query.lower().split())

        index_hits: list[tuple[float, str]] = []
        for d in docs:
            if not d.index:
                continue
            for s in d.index.sections:
                score = match(query, phrase, s.title, s.summary)
                if score:
                    where = page_range(d.info, s.start_page, s.end_page)
                    index_hits.append(
                        (score, f"[{d.alias}] Section “{s.title}”, {where}: {s.summary}")
                    )
            for e in d.index.entries:
                score = match(query, phrase, e.name, e.description)
                if score:
                    pages = ", ".join(map(str, e.pages[:8]))
                    index_hits.append(
                        (score, f"[{d.alias}] {e.kind} “{e.name}” (pp. {pages}): {e.description}")
                    )

        text_hits = search_pages(docs, query, phrase)

        lines = [f"Search for “{args.query}”:"]
        lines.append("\nIn the index:")
        best = sorted(index_hits, key=lambda h: -h[0])[:SEARCH_RESULTS]
        lines.extend(f"- {text}" for _, text in best)
        if not best:
            lines.append("- nothing")
        unindexed = [d.alias for d in docs if not d.note and not (d.index and d.index.complete)]
        if unindexed:
            lines.append(f"(Not fully indexed yet: {', '.join(unindexed)}.)")
        lines.append("\nIn the pages' text:")
        lines.extend(f"- {text}" for text in text_hits)
        if not text_hits:
            lines.append("- nothing")
        return "\n".join(lines)

    def outline(self, args: OutlineInput) -> str:
        d = self.doc(args.doc)
        if d.note:
            return note_outline(d)
        if not d.index or not d.index.chunks:
            return (
                f"{d.info.name} has not been indexed yet. Use search, which also looks through "
                "the pages' text, or read_pages."
            )
        lo = max(1, args.from_page or 1)
        hi = min(d.info.page_count, args.to_page or d.info.page_count)
        head = f"{d.alias}: {d.info.name}, {d.info.page_count} pages."
        if d.index.title:
            head += f" {d.index.title}. {d.index.summary}"
        if not d.index.complete:
            done = sum(c.end_page - c.start_page + 1 for c in d.index.chunks)
            head += f" (Index in progress: {done} of {d.info.page_count} pages so far.)"
        if hi - lo + 1 > OUTLINE_DETAIL_PAGES:
            # The full index of a long book runs to tens of thousands of tokens.
            contents = render_outline(
                d.info, d.index, with_entries=False, max_level=2, pages=(lo, hi), summaries=False
            )
            return (
                f"{head}\n\n{contents}\n\nFor section summaries, terms, definitions, equations, "
                f"figures and tables, ask again with from_page and to_page, at most "
                f"{OUTLINE_DETAIL_PAGES} pages apart."
            )
        return f"{head}\n\n{render_outline(d.info, d.index, pages=(lo, hi))}"

    async def read(self, args: ReadInput) -> list[dict[str, Any]]:
        d = self.doc(args.doc)
        pages = sorted(set(args.pages))
        if len(pages) > MAX_PAGES_PER_READ:
            raise ToolError(f"At most {MAX_PAGES_PER_READ} pages at a time.")
        if d.note:
            return self.read_note(d, pages)
        outside = [p for p in pages if not 1 <= p <= d.info.page_count]
        if outside:
            raise ToolError(f"{d.info.name} has PDF pages 1–{d.info.page_count}; not {outside}.")
        as_text = [n for n in pages if not (d.info.pages[n - 1].scanned or args.images)]
        drawn = await self.library.drawings(d.info.id, as_text) if as_text else set()
        blocks: list[dict[str, Any]] = []
        for n in pages:
            page = d.info.pages[n - 1]
            self.pages_read.append((d.alias, n))
            header = f"{d.info.name}, {page_name(d.info, n)}:"
            if page.scanned or args.images:
                image = await self.library.render(d.info.id, n, READ_IMAGE_SIDE)
                blocks.append({"type": "text", "text": header})
                blocks.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": base64.b64encode(image).decode(),
                        },
                    }
                )
            else:
                text = f"{header}\n{page.text}"
                missing = left_out(d.index, n, n in drawn)
                if missing:
                    text += f"\n\n[{missing}]"
                blocks.append({"type": "text", "text": text})
        return blocks

    def read_note(self, d: TopicDoc, numbers: list[int]) -> list[dict[str, Any]]:
        if not d.info.pages:
            return [{"type": "text", "text": f"{d.info.name} is empty."}]
        outside = [n for n in numbers if not 1 <= n <= d.info.page_count]
        if outside:
            raise ToolError(f"{d.info.name} has sections 1–{d.info.page_count}; not {outside}.")
        blocks = []
        for n in numbers:
            self.pages_read.append((d.alias, n))
            text = d.info.pages[n - 1].text
            blocks.append(
                {"type": "text", "text": f"{d.info.name}, {page_name(d.info, n)}:\n{text}"}
            )
        return blocks

    def edit_note(self, raw: Any) -> tuple[str, dict[str, Any]]:
        """
        Make one of the model's edits to the reader's notes. Returns what to tell the model and
        what to show the reader: the note, the section edited, its text before and after, and
        the revision to undo.
        """
        if self.notes is None:
            raise ToolError("Notes can't be edited here.")
        try:
            args = EditNoteInput.model_validate(raw)
        except ValidationError as error:
            raise ToolError(f"Invalid input for edit_note: {error.errors()[0]['msg']}") from error
        if args.action == "create":
            title = (args.title or "").strip()
            if not title:
                raise ToolError("A new note needs a title.")
            text = join_sections([args.text])
            check_size(text)
            note = self.notes.create(text)
            alias = f"D{len(self.docs) + 1}"
            self.docs[alias] = TopicDoc(alias, as_doc(note.id, title, text), None, {})
            event = edit_event(
                note.id, title, "create", title, "", text, note.revision, created=True
            )
            return f"Created the note {alias}: {title}.", event
        if not args.doc:
            raise ToolError("Say which note to edit, by its alias.")
        d = self.doc(args.doc)
        if not d.note:
            raise ToolError(f"{d.alias} is a PDF. Only notes can be edited.")
        note = self.notes.get(d.info.id)
        if note is None:
            raise ToolError(f"{d.info.name} is no longer there.")
        parts = [s.text for s in sections(note.text)]
        if args.action == "append":
            before, after, where = "", args.text.strip("\n"), "end"
            parts.append(after)
        else:
            n = args.section or 0
            if not 1 <= n <= len(parts):
                raise ToolError(f"{d.info.name} has sections 1–{len(parts)}; not {n}.")
            current = sections(note.text)[n - 1]
            where = "" if title_section(parts) == n else section_title(current)
            before, after = parts[n - 1], args.text.strip("\n")
            parts[n - 1] = after
        text = join_sections(parts)
        check_size(text)
        try:
            saved = self.notes.save(note.id, text, base=note.revision, keep=True)
        except NoteConflict as error:
            raise ToolError(f"{d.info.name} changed meanwhile: read it again.") from error
        self.docs[d.alias] = replace(d, info=as_doc(note.id, d.info.name, text))
        if args.action == "append":
            added = sections(after)
            where = section_title(added[0]) if added and added[0].title else "end"
        event = edit_event(note.id, d.info.name, args.action, where, before, after, saved.revision)
        return f"Edited {d.info.name}. It now has sections:\n{section_list(text)}", event


def writing_step(toolbox: "Toolbox", raw: dict[str, Any]) -> str:
    """What the chat shows while an edit_note call is written: "Creating Study plan"."""
    action = raw.get("action")
    if action == "create":
        title = str(raw.get("title") or "").strip()
        return f"Creating {title}" if title else "Writing a note"
    try:
        d = toolbox.doc(str(raw.get("doc", "")))
    except ToolError:
        return "Writing a note"
    if action == "append":
        return f"Adding to {d.info.name}"
    number = raw.get("section")
    if isinstance(number, int) and 1 <= number <= d.info.page_count:
        if number == title_section([p.text for p in d.info.pages]):
            return f"Editing {d.info.name}"
        return f"Editing {d.info.name} › {d.info.pages[number - 1].label}"
    return f"Editing {d.info.name}"


def read_note_step(doc: DocInfo, numbers: list[int]) -> str:
    """'Read <note>, § <first heading> and N more sections', leaving out a title heading."""
    wanted = sorted({n for n in numbers if 1 <= n <= doc.page_count})
    title = title_section([p.text for p in doc.pages])
    named = [n for n in wanted if n != title]
    if not named:
        return f"Read {doc.name}"
    more = len(named) - 1
    tail = f" and {more} more section{'s' if more > 1 else ''}" if more else ""
    return f"Read {doc.name}, § {doc.pages[named[0] - 1].label}{tail}"


def check_size(text: str) -> None:
    if len(text) > MAX_NOTE_CHARS:
        raise ToolError("That would make the note too long.")


def edit_event(
    note_id: str,
    name: str,
    action: str,
    section: str,
    before: str,
    after: str,
    revision: int,
    created: bool = False,
) -> dict[str, Any]:
    """What the chat shows of an edit to a note, with what it needs to undo it."""
    return {
        "type": "note",
        "edit": {
            "doc": note_id,
            "name": name,
            "action": action,
            "section": section,
            "before": before,
            "after": after,
            "revision": revision,
            **({"created": True} if created else {}),
        },
    }


def section_list(text: str, limit: int = 40) -> str:
    """'1. Fourier series', '  2. Examples', … indented by heading level."""
    found = sections(text)
    lines = [f"{'  ' * max(0, s.level - 1)}{s.number}. {section_title(s)}" for s in found[:limit]]
    if len(found) > limit:
        lines.append(f"… {len(found) - limit} more")
    return "\n".join(lines) or "(empty)"


def note_outline(d: TopicDoc) -> str:
    """A note's sections, numbered for read_pages and edit_note, with their sizes."""
    lines = [f"{d.alias}: {d.info.name}, the reader's note, {d.info.page_count} sections:"]
    for p in d.info.pages:
        lines.append(f"{p.page}. {p.label} ({len(p.text.split())} words)")
    return "\n".join(lines)


# Index entries whose content a page's extracted text garbles or leaves out.
VISUAL_KINDS = ("figure", "table", "equation")
# At most this many of them are named in a page's note.
MAX_VISUAL_NAMES = 4


def left_out(index: DocIndex | None, page: int, drawings: bool) -> str:
    """
    A note for a page read as text that has figures, tables, numbered equations or drawings,
    which its text leaves out or garbles, so the model knows to look at it as an image.
    """
    names = [
        e.name
        for e in (index.entries if index else [])
        if e.kind in VISUAL_KINDS and page in e.pages
    ]
    names = list(dict.fromkeys(names))
    if not names and not drawings:
        return ""
    if names:
        shown = ", ".join(names[:MAX_VISUAL_NAMES])
        if len(names) > MAX_VISUAL_NAMES:
            shown += f" and {len(names) - MAX_VISUAL_NAMES} more"
        what = f"has {shown}"
        if drawings:
            what += " and drawings"
    else:
        what = "has pictures or drawings"
    return (
        f"This page {what}, which the text above leaves out or garbles. If they matter, "
        "read it again with images."
    )


async def lookup(toolbox: Toolbox, block: Any) -> dict[str, Any]:
    """
    Run one of the model's lookup calls (a tool_use block) and give its tool_result: what was
    found, or the problem with the call, for the model to try again differently.
    """
    try:
        content = await toolbox.run(block.name, block.input)
    except ToolError as error:
        message = str(error)
        return {
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": message,
            "is_error": True,
        }
    return {"type": "tool_result", "tool_use_id": block.id, "content": content}


def lookup_tools(toolbox: Toolbox, specs: list[dict[str, Any]]) -> list[Tool]:
    """The lookup tools in `specs` as tools a model can call: each says what it looks up in
    the chat, then gives what was found or the problem with the call."""

    def runner(name: str):
        async def run(raw: dict[str, Any]):
            yield {"type": "step", "text": toolbox.describe(name, raw)}
            try:
                yield ToolReply(await toolbox.run(name, raw))
            except ToolError as error:
                yield ToolReply(str(error), is_error=True)

        return run

    return [Tool(spec, runner(spec["name"])) for spec in specs]


def match(query: list[str], phrase: str, name: str, description: str) -> float:
    """How well an index item matches: words in its name count most, the whole phrase more."""
    name_terms = set(terms(name))
    desc_terms = set(terms(description))
    score = sum(3.0 if t in name_terms else 1.0 if t in desc_terms else 0.0 for t in query)
    if score and phrase in f"{name} {description}".lower():
        score += 4.0
    # Most of the query should match, not one common word.
    covered = sum(t in name_terms or t in desc_terms for t in query)
    return score if covered >= max(1, math.ceil(len(set(query)) / 2)) else 0.0


# Each document's pages as counted words, by document id. Ids are hashes of the PDF's bytes, so a
# document's pages never change under its id. Kept for the most recently searched documents.
_PAGE_TERMS: dict[str, list[Counter[str]]] = {}
PAGE_TERMS_KEPT = 32


def page_terms(doc: DocInfo) -> list[Counter[str]]:
    """The counted words of each of a document's pages, worked out once per document."""
    if doc.note:
        # A note changes under its id; it is short, so it is counted afresh.
        return [Counter(terms(p.text)) for p in doc.pages]
    counted = _PAGE_TERMS.pop(doc.id, None)
    if counted is None or len(counted) != len(doc.pages):
        counted = [Counter(terms(p.text)) for p in doc.pages]
    _PAGE_TERMS[doc.id] = counted
    while len(_PAGE_TERMS) > PAGE_TERMS_KEPT:
        _PAGE_TERMS.pop(next(iter(_PAGE_TERMS)))
    return counted


def search_pages(docs: list[TopicDoc], query: list[str], phrase: str) -> list[str]:
    """Pages whose text matches, ranked like BM25, with a snippet around the first match."""
    pages: list[tuple[TopicDoc, Any]] = []
    counted: list[Counter[str]] = []
    for d in docs:
        for p, counts in zip(d.info.pages, page_terms(d.info), strict=True):
            if p.text.strip():
                pages.append((d, p))
                counted.append(counts)
    if not pages:
        return []
    avg_len = sum(sum(c.values()) for c in counted) / len(counted) or 1
    unique = set(query)
    df = {t: sum(1 for c in counted if t in c) for t in unique}
    scored = []
    for (d, p), counts in zip(pages, counted, strict=True):
        length = sum(counts.values()) or 1
        score = 0.0
        for t in unique:
            tf = counts.get(t, 0)
            if tf:
                idf = math.log(1 + (len(pages) - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / avg_len))
        if score and phrase in " ".join(p.text.lower().split()):
            score *= 1.5
        if score:
            scored.append((score, d, p))
    scored.sort(key=lambda s: -s[0])
    return [
        f"[{d.alias}] {page_name(d.info, p.page)}: “{snippet(p.text, query)}”"
        for _, d, p in scored[:SEARCH_RESULTS]
    ]


def snippet(text: str, query: list[str], width: int = 220) -> str:
    flat = " ".join(text.split())
    lower = flat.lower()
    at = min((i for t in query if (i := lower.find(t)) >= 0), default=0)
    start = max(0, at - width // 3)
    piece = flat[start : start + width]
    return ("…" if start else "") + piece + ("…" if start + width < len(flat) else "")


# Chapters of the open document shown in the map.
CHAPTERS = 25
# Headings of each note shown in the map.
NOTE_HEADINGS = 20


def indexed(d: TopicDoc) -> bool:
    return bool(d.index and d.index.complete)


def doc_line(d: TopicDoc) -> str:
    """'D2: book.pdf (412 pages, textbook, 3 pages scanned or without text)'."""
    if d.note:
        return f"{d.alias}: {d.info.name} (the reader's note, {d.info.page_count} sections)"
    parts = [f"{d.info.page_count} pages"]
    if d.index and d.index.kind:
        parts.append(d.index.kind)
    scanned = len(d.index.scanned_pages) if d.index else sum(p.scanned for p in d.info.pages)
    if scanned:
        parts.append(f"{scanned} pages scanned or without text")
    return f"{d.alias}: {d.info.name} ({', '.join(parts)})"


def catalogue(docs: list[TopicDoc]) -> str:
    """
    The part of the topic's map that rarely changes, for the cached system prompt: each indexed
    document with its kind and summary. It changes only when a document is added, renamed,
    moved or finishes indexing; which one is open goes with the question (see `overview`).
    """
    lines = []
    for d in docs:
        if d.index and d.index.complete:
            lines.append(doc_line(d))
            lines.append(f"  {d.index.title}. {d.index.summary}")
    if not lines:
        return ""
    return "\n".join(
        [
            "The topic's documents:",
            *lines,
            "Each document's table of contents is available with get_outline.",
        ]
    )


def overview(docs: list[TopicDoc], current: str | None) -> str:
    """
    The part of the topic's map that goes with the newest question: which document is open,
    with its chapters, and the documents still being indexed, which the catalogue leaves out.
    """
    lines = []
    for d in docs:
        if d.alias == current:
            lines.append(f"Open now: {d.alias} ({d.info.name})")
            if d.index and d.index.sections:
                chapters = [
                    f"  - {s.title} [{page_range(d.info, s.start_page, s.end_page)}]"
                    for s in d.index.sections
                    if s.level == 1
                ]
                lines.extend(chapters[:CHAPTERS])
                if len(chapters) > CHAPTERS:
                    lines.append(f"  … {len(chapters) - CHAPTERS} more")
    notes = [d for d in docs if d.note]
    if notes:
        lines.append(
            "The reader's notes (Markdown they and you write; read by section number, edit "
            "with edit_note only when they ask):"
        )
    for d in notes:
        titles = [p.label for p in d.info.pages if p.label]
        shown = "; ".join(titles[:NOTE_HEADINGS])
        if len(titles) > NOTE_HEADINGS:
            shown += f"; … {len(titles) - NOTE_HEADINGS} more"
        lines.append(f"{doc_line(d)}: {shown}" if shown else f"{doc_line(d)}, empty")
    pending = [d for d in docs if not indexed(d) and not d.note]
    if pending:
        lines.append("Documents not indexed yet (only text search and reading work):")
    for d in pending:
        status = d.status.get("status")
        if status == "error":
            state = "indexing failed"
        else:
            state = f"indexing: {d.status.get('pages_done', 0)} of {d.info.page_count} pages done"
        lines.append(f"{doc_line(d)}, {state}")
    return "\n".join(lines)


def topic_docs(
    library: Library,
    indexer: Indexer,
    ids: list[str],
    names: dict[str, str] | None = None,
    notes: Notes | None = None,
) -> list[TopicDoc]:
    """
    The topic's documents that the backend has, under aliases D1, D2, … in the given order.
    The backend keeps one copy of a PDF however many topics hold it, so `names` gives the name
    each has in this topic, which is what citations use. Notes (with `notes`) come as documents
    whose pages are their sections.
    """
    docs = []
    for doc_id in ids:
        note = notes.get(doc_id) if notes else None
        if note:
            name = (names or {}).get(doc_id, "").strip() or "Note"
            alias = f"D{len(docs) + 1}"
            docs.append(TopicDoc(alias, as_doc(note.id, name, note.text), None, {}))
            continue
        info = library.get(doc_id)
        if info:
            name = (names or {}).get(doc_id, "").strip()
            if name and name != info.name:
                info = replace(info, name=name)
            alias = f"D{len(docs) + 1}"
            docs.append(TopicDoc(alias, info, indexer.get(doc_id), indexer.doc_status(doc_id)))
    return docs
