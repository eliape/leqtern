"""
The reader's notes: Markdown files they and the model write, kept on disk, one folder per note.
A note is a source of its topic like a PDF. Its sections, split at its #, ## and ### headings,
take the place of a PDF's pages: the model searches, outlines and reads a note by section, and
the outline always follows the note's current text, so a note never needs indexing.
"""

import json
import os
import re
import secrets
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .library import DocInfo, PageInfo

# Versions kept from before the model's edits, so one can be undone.
KEPT_VERSIONS = 5
# A note's text is at most this long (about a 300-page book of plain text).
MAX_NOTE_CHARS = 1_000_000

HEADING = re.compile(r"^(#{1,3})[ \t]+(.+?)[ \t]*#*[ \t]*$")
FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass
class Section:
    """
    A part of a note: a heading (level 1 to 3) and what follows it up to the next one. Text
    before the first heading is a section of its own with no heading (level 0).
    """

    number: int
    level: int
    title: str
    text: str


def sections(text: str) -> list[Section]:
    """A note split at its #, ## and ### headings, ignoring lines in code and display maths."""
    found: list[tuple[int, str, list[str]]] = [(0, "", [])]
    fence = None
    maths = False
    for line in text.split("\n"):
        stripped = line.strip()
        if fence is None and not maths:
            heading = HEADING.match(line)
            if heading:
                found.append((len(heading.group(1)), heading.group(2).strip(), [line]))
                continue
        found[-1][2].append(line)
        opened = FENCE.match(line)
        if fence is not None:
            if opened and opened.group(1) == fence:
                fence = None
        elif opened and not maths:
            fence = opened.group(1)
        elif stripped.count("$$") % 2 == 1:
            maths = not maths
    if not "\n".join(found[0][2]).strip():
        found.pop(0)
    return [
        Section(number=i + 1, level=level, title=title, text="\n".join(lines).strip("\n"))
        for i, (level, title, lines) in enumerate(found)
    ]


def section_title(section: Section) -> str:
    return section.title or "(start)"


def title_section(texts: list[str]) -> int | None:
    """
    The number of the section that is the note's title: its first heading, when that is a #
    heading. The chat leaves it out where it names a section, as it repeats the note's name.
    """
    for i, text in enumerate(texts):
        heading = HEADING.match(text.split("\n", 1)[0])
        if heading:
            return i + 1 if len(heading.group(1)) == 1 else None
        if text.strip():
            return None
    return None


def join_sections(parts: list[str]) -> str:
    """Sections back into a note, a blank line between each."""
    kept = [p.strip("\n") for p in parts if p.strip()]
    return "\n\n".join(kept) + ("\n" if kept else "")


def as_doc(note_id: str, name: str, text: str) -> DocInfo:
    """A note as a document whose pages are its sections, labelled with their headings."""
    pages = [PageInfo(page=s.number, label=section_title(s), text=s.text) for s in sections(text)]
    return DocInfo(id=note_id, name=name, page_count=len(pages), pages=pages, note=True)


def is_note_id(doc_id: str) -> bool:
    """Note ids are "n" and 15 hex digits; PDFs' are 16 hex digits, which never hold an "n"."""
    return len(doc_id) == 16 and doc_id.startswith("n") and doc_id[1:].isalnum()


class NoteConflict(Exception):
    """The note changed since the revision the change was based on."""


@dataclass
class Note:
    id: str
    text: str
    revision: int


def _write(path: Path, text: str) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


class Notes:
    """Notes under `root`: <id>/note.md, its revision in meta.json, earlier versions in history/."""

    def __init__(self, root: Path) -> None:
        self.root = root
        # When each note was made in this run, so one just made isn't deleted before it is saved.
        self.added_at: dict[str, float] = {}
        # Held while a note is changed: the reader's saves and the chat's edits run on different
        # threads, and each checks the revision before it writes.
        self._lock = threading.RLock()

    def folder(self, note_id: str) -> Path:
        return self.root / note_id

    def create(self, text: str = "") -> Note:
        note_id = "n" + secrets.token_hex(8)[:15]
        folder = self.folder(note_id)
        (folder / "history").mkdir(parents=True, exist_ok=True)
        _write(folder / "note.md", text)
        self._set_revision(note_id, 1)
        self.added_at[note_id] = time.time()
        return Note(note_id, text, 1)

    def get(self, note_id: str) -> Note | None:
        if not is_note_id(note_id):
            return None
        path = self.folder(note_id) / "note.md"
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        return Note(note_id, text, self._revision(note_id))

    def save(self, note_id: str, text: str, base: int | None = None, keep: bool = False) -> Note:
        """
        Replace a note's text. With `base`, only if the note is still at that revision. With
        `keep`, the text it replaces is kept as a version, to undo the change with.
        """
        with self._lock:
            note = self.get(note_id)
            if note is None:
                raise KeyError(note_id)
            if base is not None and base != note.revision:
                raise NoteConflict(note_id)
            if keep:
                self._keep(note)
            revision = note.revision + 1
            _write(self.folder(note_id) / "note.md", text)
            self._set_revision(note_id, revision)
            return Note(note_id, text, revision)

    def undo(self, note_id: str, revision: int) -> Note:
        """
        Put a note back as it was before the change that made `revision`, if nothing changed
        it since.
        """
        with self._lock:
            note = self.get(note_id)
            if note is None:
                raise KeyError(note_id)
            before = self.folder(note_id) / "history" / f"{revision - 1}.md"
            if note.revision != revision or not before.is_file():
                raise NoteConflict(note_id)
            return self.save(note_id, before.read_text(encoding="utf-8"), base=revision)

    def remove(self, note_id: str) -> bool:
        if not is_note_id(note_id) or not self.folder(note_id).is_dir():
            return False
        shutil.rmtree(self.folder(note_id))
        return True

    def _keep(self, note: Note) -> None:
        history = self.folder(note.id) / "history"
        history.mkdir(parents=True, exist_ok=True)
        _write(history / f"{note.revision}.md", note.text)
        kept = sorted(history.glob("*.md"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0)
        for old in kept[:-KEPT_VERSIONS]:
            old.unlink(missing_ok=True)

    def _revision(self, note_id: str) -> int:
        try:
            meta = json.loads((self.folder(note_id) / "meta.json").read_text())
            return int(meta["revision"])
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            return 1

    def _set_revision(self, note_id: str, revision: int) -> None:
        _write(self.folder(note_id) / "meta.json", json.dumps({"revision": revision}))
