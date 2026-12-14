import pytest
from fakes import FakeAnswerClient, text, tool_use
from fastapi.testclient import TestClient

from leqtern import main
from leqtern.ask import AskRequest, Context, Turn, build_messages, stream_answer
from leqtern.index import Indexer
from leqtern.library import Library
from leqtern.notes import (
    KEPT_VERSIONS,
    NoteConflict,
    Notes,
    as_doc,
    is_note_id,
    sections,
    title_section,
)
from leqtern.tools import Toolbox, ToolError, overview, read_note_step, topic_docs
from leqtern.usage import UsageLog

SHEET = """Intro line.

# Fourier series
$$
# not a heading
$$
Coefficients $a_n$.

## Examples
```python
# not a heading either
```

### Square wave
Odd harmonics.
"""


def test_a_note_splits_at_its_headings_but_not_in_code_or_maths() -> None:
    found = sections(SHEET)
    assert [(s.number, s.level, s.title) for s in found] == [
        (1, 0, ""),
        (2, 1, "Fourier series"),
        (3, 2, "Examples"),
        (4, 3, "Square wave"),
    ]
    assert "# not a heading" in found[1].text
    assert "# not a heading either" in found[2].text


def test_no_start_section_without_text_before_the_first_heading() -> None:
    assert [s.title for s in sections("\n# A\nx\n#### deep stays inside\n")] == ["A"]


def test_note_ids_never_look_like_pdf_ids(tmp_path) -> None:
    note = Notes(tmp_path).create()
    assert is_note_id(note.id)
    assert not is_note_id("0123456789abcdef")


def test_saving_checks_the_revision_and_keeps_versions_for_undo(tmp_path) -> None:
    notes = Notes(tmp_path)
    note = notes.create("one")
    saved = notes.save(note.id, "two", base=1)
    assert saved.revision == 2
    with pytest.raises(NoteConflict):
        notes.save(note.id, "three", base=1)

    edited = notes.save(note.id, "by the model", base=2, keep=True)
    undone = notes.undo(note.id, edited.revision)
    assert undone.text == "two"
    # The note changed after that edit, so it can't be undone again.
    with pytest.raises(NoteConflict):
        notes.undo(note.id, edited.revision)


def test_only_the_last_versions_are_kept(tmp_path) -> None:
    notes = Notes(tmp_path)
    note = notes.create("0")
    for n in range(1, 10):
        notes.save(note.id, str(n), keep=True)
    assert len(list((notes.folder(note.id) / "history").glob("*.md"))) == KEPT_VERSIONS


@pytest.fixture
def toolbox(tmp_path):
    library = Library(tmp_path)
    notes = Notes(tmp_path / "notes")
    sheet = notes.create(SHEET)
    indexer = Indexer(library, UsageLog(tmp_path / "u.jsonl"), lambda: None)
    docs = topic_docs(library, indexer, [sheet.id], {sheet.id: "Formula sheet"}, notes)
    return Toolbox(library, docs, notes)


async def test_notes_are_outlined_read_and_searched_by_section(toolbox) -> None:
    outline = await toolbox.run("get_outline", {"doc": "D1"})
    assert "3. Examples" in outline
    [block] = await toolbox.run("read_pages", {"doc": "D1", "pages": [4]})
    assert block["text"].startswith("Formula sheet, § Square wave (section 4):")
    assert "Odd harmonics" in block["text"]
    found = await toolbox.run("search", {"query": "odd harmonics"})
    assert "§ Square wave" in found
    assert toolbox.describe("read_pages", {"doc": "D1", "pages": [2]}) == (
        "Read Formula sheet, § Fourier series"
    )

    assert toolbox.describe("read_pages", {"doc": "D1", "pages": [2, 3, 4]}) == (
        "Read Formula sheet, § Fourier series and 2 more sections"
    )


def test_a_title_heading_is_not_repeated_in_steps() -> None:
    assert title_section(["# Plan\nIntro", "## Week 1"]) == 1
    assert title_section(["Intro", "## Week 1"]) is None
    assert title_section(["## Week 1"]) is None
    doc = as_doc("n0", "Plan", "# Plan\nIntro\n## Week 1\nA")
    assert read_note_step(doc, [1]) == "Read Plan"
    assert read_note_step(doc, [1, 2]) == "Read Plan, § Week 1"
    assert read_note_step(doc, [2]) == "Read Plan, § Week 1"


def test_the_map_lists_notes_with_their_headings(toolbox) -> None:
    text = overview(list(toolbox.docs.values()), None)
    assert "D1: Formula sheet (the reader's note, 4 sections): (start); Fourier series" in text
    assert "not indexed" not in text


def test_the_model_replaces_one_section(toolbox) -> None:
    said, event = toolbox.edit_note(
        {"action": "replace_section", "doc": "D1", "section": 4, "text": "### Square wave\nNew."}
    )
    edit = event["edit"]
    assert edit["section"] == "Square wave"
    assert edit["before"] == "### Square wave\nOdd harmonics."
    assert edit["after"] == "### Square wave\nNew."
    note = toolbox.notes.get(edit["doc"])
    assert note.text.endswith("### Square wave\nNew.\n")
    assert note.revision == edit["revision"] == 2
    assert "4. Square wave" in said
    # And it reads the new text from then on.
    [block] = await_read(toolbox, 4)
    assert "New." in block["text"]


def await_read(toolbox, section):
    import asyncio

    return asyncio.run(toolbox.run("read_pages", {"doc": "D1", "pages": [section]}))


def test_the_model_appends_and_creates_notes(toolbox) -> None:
    _, appended = toolbox.edit_note({"action": "append", "doc": "D1", "text": "## Laplace\nL."})
    assert appended["edit"]["section"] == "Laplace"
    assert toolbox.notes.get(appended["edit"]["doc"]).text.endswith("## Laplace\nL.\n")

    said, created = toolbox.edit_note(
        {"action": "create", "title": "Study plan", "text": "# Study plan\n- Week 1"}
    )
    assert created["edit"]["created"] is True
    assert said.startswith("Created the note D2")
    assert toolbox.doc("D2").info.name == "Study plan"


def test_the_model_cannot_edit_pdfs_or_missing_sections(toolbox) -> None:
    with pytest.raises(ToolError):
        toolbox.edit_note({"action": "replace_section", "doc": "D1", "section": 9, "text": "x"})
    with pytest.raises(ToolError):
        toolbox.edit_note({"action": "create", "text": "no title"})


async def test_an_edit_reaches_the_chat_and_the_model_hears_back(toolbox, tmp_path) -> None:
    client = FakeAnswerClient(
        [
            (
                [tool_use("t1", "edit_note", {"action": "append", "doc": "D1", "text": "## Z"})],
                "tool_use",
            ),
            ([text("Added a Z section.")], "end_turn"),
        ]
    )
    request = AskRequest(topic="Signals", messages=[Turn(role="user", text="Add Z to my sheet")])
    events = [e async for e in stream_answer(client, request, toolbox)]
    assert [e["type"] for e in events] == ["step", "note", "text", "done"]
    assert events[0]["text"] == "Adding to Formula sheet"
    assert any(t["name"] == "edit_note" for t in client.requests[0]["tools"])
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["content"].startswith("Edited Formula sheet")


async def test_a_later_round_stays_within_the_four_cache_points(toolbox) -> None:
    client = FakeAnswerClient(
        [
            (
                [tool_use("t1", "edit_note", {"action": "append", "doc": "D1", "text": "## Z"})],
                "tool_use",
            ),
            ([text("Added a Z section.")], "end_turn"),
        ]
    )
    request = AskRequest(
        topic="Signals",
        messages=[
            Turn(role="user", text="What is Z?"),
            Turn(role="assistant", text="A transform."),
            Turn(role="user", text="Add Z to my sheet"),
        ],
    )
    [e async for e in stream_answer(client, request, toolbox)]

    def points(sent: dict) -> int:
        blocks = [*sent["system"], *(b for m in sent["messages"] for b in m["content"])]
        marked = sum(1 for b in blocks if isinstance(b, dict) and "cache_control" in b)
        return marked + ("cache_control" in sent)

    # The shared instructions, the topic and the history; later rounds also cache the round.
    assert [points(r) for r in client.requests] == [3, 4]


def test_a_question_in_a_note_names_its_section() -> None:
    context = Context(
        doc_id="n123",
        doc_name="Formula sheet",
        page=2,
        page_label="Fourier series",
        selection="Coefficients",
        kind="note",
    )
    request = AskRequest(topic="T", messages=[Turn(role="user", text="Why?", context=context)])
    [message] = build_messages(request, {"n123": "D1"})
    first = message["content"][0]["text"]
    assert first.startswith("They selected this text in section 2, “Fourier series”, of their note")


def test_notes_api_saves_checks_and_undoes() -> None:
    client = TestClient(main.app)
    made = client.post("/api/notes", json={"text": "# A"}).json()
    note_id = made["id"]
    assert client.get(f"/api/notes/{note_id}").json()["text"] == "# A"
    saved = client.put(f"/api/notes/{note_id}?base=1", json={"text": "# B"}).json()
    assert saved["revision"] == 2
    assert client.put(f"/api/notes/{note_id}?base=1", json={"text": "# C"}).status_code == 409
    assert client.post(f"/api/notes/{note_id}/undo?revision=2").status_code == 409
    assert client.get("/api/notes/nothere").status_code == 404


def test_a_note_taken_out_of_every_topic_is_deleted() -> None:
    client = TestClient(main.app)
    note_id = client.post("/api/notes", json={}).json()["id"]
    services = main.get_services()
    services.notes.added_at[note_id] = 0
    saved = client.put(
        f"/api/workspace?release={note_id}", json={"version": 1, "topics": []}
    ).json()
    assert saved["deleted"] == [note_id]
    assert services.notes.get(note_id) is None


def test_the_chat_is_told_what_a_note_edit_writes(toolbox) -> None:
    from leqtern.tools import writing_step

    assert writing_step(toolbox, {"action": "create", "title": "Exam schedule"}) == (
        "Creating Exam schedule"
    )
    assert writing_step(toolbox, {"action": "replace_section", "doc": "D1", "section": 3}) == (
        "Editing Formula sheet › Examples"
    )
    assert writing_step(toolbox, {"action": "create"}) == "Writing a note"


async def test_a_failed_note_edit_says_so(toolbox) -> None:
    client = FakeAnswerClient(
        [
            ([tool_use("t1", "edit_note", {"action": "create", "text": "x"})], "tool_use"),
            ([text("Sorry.")], "end_turn"),
        ]
    )
    request = AskRequest(topic="Signals", messages=[Turn(role="user", text="Make a note")])
    events = [e async for e in stream_answer(client, request, toolbox)]
    assert [e.get("text") for e in events if e["type"] == "step"] == [
        "Writing a note",
        "Could not write the note",
    ]
