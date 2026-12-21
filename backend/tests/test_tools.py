import json

import pytest
from fakes import FakeAnswerClient, text, thinking, tool_use
from pdfs import filler, make_pdf

from leqtern.ask import AskRequest, Turn, build_messages, stream_answer
from leqtern.hints import Hints, OpenCard
from leqtern.index import ChunkRecord, DocIndex, Entry, Section
from leqtern.library import DocInfo, Library, PageInfo
from leqtern.quiz import QuizRecord
from leqtern.tools import Toolbox, ToolError, TopicDoc, catalogue, overview, terms
from leqtern.usage import UsageLog


@pytest.fixture
async def topic(tmp_path):
    library = Library(tmp_path)
    slides = await library.add(
        make_pdf(
            [filler("lecture outline"), ["Slide: the chain rule", "f(g(x))' = f'(g(x)) g'(x)"]]
        ),
        "slides.pdf",
    )
    book_pages = [filler(f"chapter material {n}") for n in range(1, 6)]
    book_pages[3] = filler("the chain rule for composite functions and its proof")
    book_pages[4] = []  # scanned
    book = await library.add(make_pdf(book_pages), "book.pdf")
    book_index = DocIndex(
        doc_id=book.id,
        title="Calculus",
        summary="An introductory calculus book.",
        page_count=5,
        labels=[None] * 5,
        scanned_pages=[5],
        chunks=[ChunkRecord(start_page=1, end_page=5, summary="All of it.")],
        sections=[
            Section(title="1 Limits", level=1, start_page=1, end_page=3, summary="Limits."),
            Section(title="2 Derivatives", level=1, start_page=4, end_page=5, summary="Rates."),
            Section(title="2.1 Chain rule", level=2, start_page=4, end_page=4, summary="Proof."),
        ],
        entries=[
            Entry(
                kind="definition", name="derivative", description="limit of quotients", pages=[4]
            ),
            Entry(kind="figure", name="Figure 2.1", description="tangent line", pages=[5]),
        ],
        complete=True,
    )
    docs = [
        TopicDoc("D1", slides, None, {"status": "indexing", "pages_done": 0}),
        TopicDoc("D2", book, book_index, {"status": "ready"}),
    ]
    return Toolbox(library, docs)


def test_terms_drops_stopwords_and_endings() -> None:
    assert terms("What are the derivatives of composed functions?") == [
        "derivative",
        "compos",
        "function",
    ]
    assert terms("processes boxes analysis studies") == [
        "process",
        "box",
        "analysis",
        "study",
    ]


async def test_search_finds_index_entries_and_page_text(topic) -> None:
    result = await topic.run("search", {"query": "chain rule"})
    assert "[D2] Section “2.1 Chain rule”, p. 4: Proof." in result
    assert "[D2] p. 4:" in result
    assert "[D1] p. 2:" in result  # unindexed documents are still searched by text
    assert "Not fully indexed yet: D1" in result


async def test_search_can_be_limited_to_documents(topic) -> None:
    result = await topic.run("search", {"query": "chain rule", "docs": ["d1"]})
    assert "[D2]" not in result


async def test_outline_shows_sections_and_entries(topic) -> None:
    result = await topic.run("get_outline", {"doc": "D2"})
    assert "Calculus. An introductory calculus book." in result
    assert "  - 2.1 Chain rule [p. 4]" in result
    assert "- Figure 2.1 (pp. 5): tangent line" in result
    unindexed = await topic.run("get_outline", {"doc": "D1"})
    assert "not been indexed yet" in unindexed


async def test_a_long_documents_outline_is_its_table_of_contents(topic, monkeypatch) -> None:
    import leqtern.tools

    monkeypatch.setattr(leqtern.tools, "OUTLINE_DETAIL_PAGES", 2)
    contents = await topic.run("get_outline", {"doc": "D2"})
    assert "  - 2.1 Chain rule [p. 4]" in contents
    assert "Figure 2.1" not in contents and "Rates." not in contents
    assert "ask again with from_page and to_page, at most 2 pages apart" in contents
    detail = await topic.run("get_outline", {"doc": "D2", "from_page": 4, "to_page": 5})
    assert "- Figure 2.1 (pp. 5): tangent line" in detail


async def test_reads_text_pages_as_text_and_scanned_pages_as_images(topic) -> None:
    blocks = await topic.run("read_pages", {"doc": "D2", "pages": [4, 5]})
    assert [b["type"] for b in blocks] == ["text", "text", "image"]
    assert "composite functions" in blocks[0]["text"]
    with_images = await topic.run("read_pages", {"doc": "D2", "pages": [4], "images": True})
    # The image only: the extracted text of a page asked for as an image is left out.
    assert [b["type"] for b in with_images] == ["text", "image"]
    assert topic.pages_read == [("D2", 4), ("D2", 5), ("D2", 4)]


async def test_says_when_a_text_page_leaves_out_figures_or_drawings(tmp_path) -> None:
    library = Library(tmp_path)
    pages = [filler(f"circuits {n}") for n in range(1, 4)]
    doc = await library.add(make_pdf(pages, drawn={2}), "circuits.pdf")
    index = DocIndex(
        doc_id=doc.id,
        page_count=3,
        labels=[None] * 3,
        complete=True,
        entries=[
            Entry(kind="figure", name="Figure 1.3", description="an RC circuit", pages=[3]),
            Entry(kind="term", name="capacitor", description="stores charge", pages=[1, 3]),
        ],
    )
    toolbox = Toolbox(library, [TopicDoc("D1", doc, index, {"status": "ready"})])
    first, drawn, named = await toolbox.run("read_pages", {"doc": "D1", "pages": [1, 2, 3]})
    assert "[" not in first["text"]
    assert drawn["text"].endswith(
        "[This page has pictures or drawings, which the text above leaves out or garbles. If "
        "they matter, read it again with images.]"
    )
    assert "[This page has Figure 1.3, which" in named["text"]
    # Pages read as images need no note.
    images = await toolbox.run("read_pages", {"doc": "D1", "pages": [2], "images": True})
    assert all("leaves out" not in b.get("text", "") for b in images)


async def test_tells_the_model_what_went_wrong(topic) -> None:
    with pytest.raises(ToolError, match="no document 'D9'.*D1 \\(slides.pdf\\)"):
        await topic.run("read_pages", {"doc": "D9", "pages": [1]})
    with pytest.raises(ToolError, match="pages 1–5; not \\[9\\]"):
        await topic.run("read_pages", {"doc": "D2", "pages": [9]})
    with pytest.raises(ToolError, match="Invalid input"):
        await topic.run("read_pages", {"doc": "D2"})


async def test_describes_lookups_for_the_chat(topic) -> None:
    assert topic.describe("search", {"query": "chain rule"}) == "Searched for “chain rule”"
    assert topic.describe("read_pages", {"doc": "D2", "pages": [5, 4]}) == "Read book.pdf, pp. 4–5"


async def test_overview_is_compact(topic) -> None:
    docs = list(topic.docs.values())
    docs[1].index.kind = "textbook"
    # What rarely changes, for the cached system prompt: indexed documents with kind and summary.
    listed = catalogue(docs)
    assert "D2: book.pdf (5 pages, textbook, 1 pages scanned or without text)" in listed
    assert "  Calculus. An introductory calculus book." in listed
    assert "slides.pdf" not in listed  # still indexing
    assert "Limits" not in listed and "open" not in listed
    # What goes with the question: the open document's chapters and indexing progress.
    text = overview(docs, current="D2")
    assert text.startswith("Open now: D2 (book.pdf)\n  - 1 Limits [pp. 1–3]")
    assert "  - 2 Derivatives" in text
    assert "D1: slides.pdf (2 pages, 1 pages scanned or without text), indexing: 0 of 2" in text
    assert "2.1 Chain rule" not in text  # sections are behind get_outline
    assert "derivative" not in text  # entries stay behind the tools
    # Documents not open show no contents at all.
    assert "Derivatives" not in overview(docs, current="D1")


async def test_a_stopped_answer_still_logs_what_it_cost(topic, tmp_path) -> None:
    client = FakeAnswerClient([([text("First part. "), text("Second part.")], "end_turn")])
    usage = UsageLog(tmp_path / "u.jsonl")
    request = AskRequest(topic="Calc", docs=[], messages=[Turn(role="user", text="Explain")])
    answer = stream_answer(client, request, topic, usage)

    assert await anext(answer) == {"type": "text", "text": "First part. "}
    # The server closes the answer when the reader stops it.
    await answer.aclose()

    [call] = usage.calls
    assert call.kind == "answer"
    assert call.stopped
    assert call.input == 100


async def test_answers_after_looking_things_up(topic, tmp_path) -> None:
    client = FakeAnswerClient(
        [
            ([tool_use("t1", "search", {"query": "chain rule"})], "tool_use"),
            ([tool_use("t2", "read_pages", {"doc": "D2", "pages": [4]})], "tool_use"),
            ([text("It is proved on p. 4 (book.pdf, p. 4).")], "end_turn"),
        ]
    )
    usage = UsageLog(tmp_path / "u.jsonl")
    request = AskRequest(
        topic="Calc", docs=[], messages=[Turn(role="user", text="Where is the proof?")]
    )
    events = [e async for e in stream_answer(client, request, topic, usage)]

    assert [e["type"] for e in events] == ["step", "step", "text", "done"]
    assert events[0]["text"] == "Searched for “chain rule”"
    assert events[1]["text"] == "Read book.pdf, p. 4"
    assert events[-1]["pages_read"] == ["D2 p. 4"]
    # Each round sends the tool results back after the model's turn.
    last = client.requests[-1]["messages"]
    assert [m["role"] for m in last] == ["user", "assistant", "user", "assistant", "user"]
    assert last[-1]["content"][0]["type"] == "tool_result"
    # Indexed documents are listed in the cached system prompt; indexing progress comes with
    # the question, after the cached history.
    first_question = client.requests[0]["messages"][0]["content"]
    assert "D1: slides.pdf" in first_question[0]["text"]
    assert "D2: book.pdf" not in first_question[0]["text"]
    system = client.requests[0]["system"]
    assert "D2: book.pdf (5 pages" in system[-1]["text"] and "cache_control" in system[-1]
    assert usage.summary()["answer"]["calls"] == 3
    # The conversation is cached only once a lookup has started.
    assert "cache_control" not in client.requests[0]
    assert all(r["cache_control"] == {"type": "ephemeral"} for r in client.requests[1:])
    # Each round is logged with the question it belongs to and what it looked up.
    calls = usage.calls
    assert len({c.question for c in calls}) == 1 and calls[0].question
    assert [c.round_no for c in calls] == [0, 1, 2]
    assert [c.tools for c in calls] == [["search"], ["read_pages"], []]
    assert [c.stop_reason for c in calls] == ["tool_use", "tool_use", "end_turn"]
    assert {(c.effort, c.mode, c.attached, c.turns) for c in calls} == {
        ("medium", "normal", "none", 1)
    }
    assert [c.first_text is not None for c in calls] == [False, False, True]


async def test_answers_stream_the_thinking_summary_at_the_chosen_effort(topic) -> None:
    client = FakeAnswerClient(
        [
            ([thinking("Look up the rule."), tool_use("t1", "search", {"query": "x"})], "tool_use"),
            ([thinking("Found it."), text("Here.")], "end_turn"),
        ]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="?")], effort="high")
    events = [e async for e in stream_answer(client, request, topic)]

    assert [(e["type"], e.get("text")) for e in events[:-1]] == [
        ("thinking", "Look up the rule."),
        ("step", "Searched for “x”"),
        ("thinking", "Found it."),
        ("text", "Here."),
    ]
    assert all(r["output_config"] == {"effort": "high"} for r in client.requests)
    assert all(
        r["thinking"] == {"type": "adaptive", "display": "summarized"} for r in client.requests
    )
    # Within an answer the thinking goes back with the model's turn, as the API expects.
    assert client.requests[1]["messages"][1]["content"][0].type == "thinking"


async def test_effort_defaults_to_medium() -> None:
    assert AskRequest(topic="Calc", messages=[]).effort == "medium"


async def test_bad_tool_calls_come_back_as_errors(topic) -> None:
    client = FakeAnswerClient(
        [
            ([tool_use("t1", "read_pages", {"doc": "D7", "pages": [1]})], "tool_use"),
            ([text("Sorry.")], "end_turn"),
        ]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="?")])
    _ = [e async for e in stream_answer(client, request, topic)]
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True
    assert "no document 'D7'" in result["content"]


async def test_must_answer_after_the_last_round(topic, monkeypatch) -> None:
    monkeypatch.setattr("leqtern.ask.MAX_ROUNDS", 2)
    client = FakeAnswerClient(
        [
            ([tool_use("t1", "search", {"query": "x"})], "tool_use"),
            ([text("Done.")], "end_turn"),
        ]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="?")])
    _ = [e async for e in stream_answer(client, request, topic)]
    assert client.requests[-1]["tool_choice"] == {"type": "none"}


async def test_topic_docs_use_the_name_the_topic_gives_each_pdf(tmp_path) -> None:
    from leqtern.index import Indexer
    from leqtern.tools import topic_docs

    library = Library(tmp_path)
    doc = await library.add(make_pdf([filler("some page")]), "first.pdf")
    # The same bytes added by another topic under another name reuse the stored copy.
    again = await library.add(make_pdf([filler("some page")]), "second.pdf")
    assert again.id == doc.id
    indexer = Indexer.__new__(Indexer)
    indexer.get = lambda _id: None  # type: ignore[method-assign]
    indexer.doc_status = lambda _id: {}  # type: ignore[method-assign]
    named = topic_docs(library, indexer, [doc.id], {doc.id: "Lecture notes.pdf"})
    assert named[0].info.name == "Lecture notes.pdf"
    assert library.get(doc.id).name != "Lecture notes.pdf"
    assert topic_docs(library, indexer, [doc.id])[0].info.name == library.get(doc.id).name


async def test_hints_end_the_answer_and_come_back_with_how_many_were_seen(topic) -> None:
    client = FakeAnswerClient(
        [
            (
                [text("Try these."), tool_use("h1", "show_hints", {"hints": ["Nudge", "More"]})],
                "tool_use",
            ),
        ]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="Hint for ex. 3?")])
    events = [e async for e in stream_answer(client, request, topic)]

    assert [e["type"] for e in events] == ["text", "hints", "done"]
    assert events[1]["hints"] == ["Nudge", "More"]
    # Hints alone need no further round.
    assert len(client.requests) == 1
    assert any(t["name"] == "show_hints" for t in client.requests[0]["tools"])

    later = AskRequest(
        topic="Calc",
        messages=[
            Turn(role="user", text="Hint for ex. 3?"),
            Turn(
                role="assistant",
                text="Try these.",
                hints=Hints(items=["Nudge", "More"], revealed=1),
            ),
            Turn(role="user", text="Still stuck"),
        ],
    )
    sent = build_messages(later)[1]["content"][0]["text"]
    assert "turned over 1 of 2" in sent and "2. More" in sent


async def test_hints_are_offered_without_documents_and_invalid_ones_go_back(tmp_path) -> None:
    client = FakeAnswerClient(
        [
            ([tool_use("h1", "show_hints", {"hints": []})], "tool_use"),
            ([tool_use("h2", "show_hints", {"hints": ["A"]})], "tool_use"),
        ]
    )
    empty = Toolbox(Library(tmp_path), [])
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="Hints?")])
    events = [e async for e in stream_answer(client, request, empty)]

    assert [t["name"] for t in client.requests[0]["tools"]] == [
        "show_hints",
        "make_quiz",
        "code_execution",
    ]
    assert client.requests[1]["messages"][-1]["content"][0]["is_error"]
    assert [e["type"] for e in events] == ["hints", "done"]


async def test_hints_end_in_the_solution_and_ones_giving_the_answer_away_go_back_once(
    topic,
) -> None:
    leaky = {"hints": ["Use Bayes.", "So $p = 3/8$."], "solution": "Full", "answer": "$p=3/8$"}
    fixed = {"hints": ["Use Bayes.", "Normalise."], "solution": "Full", "answer": "$p=3/8$"}
    client = FakeAnswerClient(
        [
            ([tool_use("h1", "show_hints", leaky)], "tool_use"),
            ([tool_use("h2", "show_hints", fixed)], "tool_use"),
        ]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="Compute it")])
    events = [e async for e in stream_answer(client, request, topic)]

    error = client.requests[1]["messages"][-1]["content"][0]
    assert error["is_error"] and "hint 2" in error["content"]
    [shown] = [e for e in events if e["type"] == "hints"]
    assert shown["hints"] == ["Use Bayes.", "Normalise.", "Full"] and shown["solution"]
    sent = build_messages(
        AskRequest(
            topic="Calc",
            messages=[
                Turn(role="user", text="Compute it"),
                Turn(role="assistant", text="", hints=Hints(items=shown["hints"], solution=True)),
                Turn(role="user", text="Why?"),
            ],
        )
    )[1]["content"][0]["text"]
    assert "the last is the full solution" in sent


async def test_a_second_leaky_set_of_hints_is_shown_rather_than_sent_back_again(topic) -> None:
    leaky = {"hints": ["It is 420."], "solution": "420", "answer": "x = 420"}
    client = FakeAnswerClient(
        [
            ([tool_use("h1", "show_hints", leaky)], "tool_use"),
            ([tool_use("h2", "show_hints", leaky)], "tool_use"),
        ]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="Compute it")])
    events = [e async for e in stream_answer(client, request, topic)]
    assert [e["type"] for e in events] == ["hints", "done"]
    assert len(client.requests) == 2


def test_a_question_carries_the_quiz_question_or_hint_on_show() -> None:
    request = AskRequest(
        topic="Calc",
        messages=[
            Turn(role="user", text="Hints?"),
            Turn(role="assistant", text="", hints=Hints(items=["A", "B"], revealed=2)),
            Turn(
                role="user",
                text="Why is x not y?",
                open=OpenCard(kind="hint", number=2, of=2, text="B"),
            ),
        ],
    )
    content = build_messages(request)[-1]["content"]
    assert content[0]["text"] == "[Open in the chat: hint 2 of 2 of your hints: B]"
    assert content[1]["text"] == "Why is x not y?"


def written_quiz_input() -> dict:
    return {
        "title": "Derivatives",
        "questions": [
            {
                "level": "application",
                "question": "What is the derivative of x^2?",
                "answer": "2x",
                "distractors": [
                    {"misconception_rationale": "Keeps the power.", "text": "x^2"},
                    {"misconception_rationale": "Drops the factor.", "text": "x"},
                ],
                "explanation": "Power rule.",
            }
        ],
    }


async def test_a_quiz_asked_for_in_the_chat_is_shown_and_ends_the_answer(topic) -> None:
    client = FakeAnswerClient(
        [([text("Here goes."), tool_use("q1", "make_quiz", written_quiz_input())], "tool_use")]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="Quiz me on this")])
    events = [e async for e in stream_answer(client, request, topic)]

    assert [e["type"] for e in events] == ["text", "step", "pending", "pending", "quiz", "done"]
    # A placeholder card shows while the quiz is written, titled once its title is.
    assert events[2:4] == [
        {"type": "pending", "card": "quiz"},
        {"type": "pending", "card": "quiz", "title": "Derivatives"},
    ]
    events = [e for e in events if e["type"] != "pending"]
    assert events[1]["text"] == "Writing a quiz"
    [question] = events[2]["quiz"]["questions"]
    assert question["choices"][question["answer"]] == "2x"
    assert len(client.requests) == 1

    later = AskRequest(
        topic="Calc",
        messages=[
            Turn(role="user", text="Quiz me on this"),
            Turn(
                role="assistant",
                text="Here goes.",
                quiz=QuizRecord(**events[2]["quiz"], picked=[question["answer"]]),
            ),
            Turn(role="user", text="Thanks"),
        ],
    )
    sent = build_messages(later)
    assert sent[1]["content"][0]["text"].startswith("Here goes.\n\n[Quiz] Derivatives")
    assert sent[2]["content"][0]["text"].startswith("[Quiz results]")


async def test_a_quiz_whose_right_answer_is_clearly_longest_goes_back_once(topic) -> None:
    long = written_quiz_input()
    long["questions"][0]["answer"] = "2x, by the power rule applied to the square"
    client = FakeAnswerClient(
        [
            ([tool_use("q1", "make_quiz", long)], "tool_use"),
            ([tool_use("q2", "make_quiz", written_quiz_input())], "tool_use"),
        ]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="Quiz me")])
    events = [e async for e in stream_answer(client, request, topic)]

    error = client.requests[1]["messages"][-1]["content"][0]
    assert error["is_error"] and "question 1" in error["content"]
    # Written twice, but shown as one quiz being written.
    assert [e["text"] for e in events if e["type"] == "step"] == ["Writing a quiz"]
    [quiz] = [e for e in events if e["type"] == "quiz"]
    [question] = quiz["quiz"]["questions"]
    assert question["choices"][question["answer"]] == "2x"


async def test_a_quiz_sent_as_a_json_string_is_shown_and_a_broken_one_says_why(topic) -> None:
    as_string = written_quiz_input()
    as_string["questions"] = json.dumps(as_string["questions"])
    broken = {"title": "Derivatives"}
    client = FakeAnswerClient(
        [
            ([tool_use("q1", "make_quiz", broken)], "tool_use"),
            ([tool_use("q2", "make_quiz", as_string)], "tool_use"),
        ]
    )
    request = AskRequest(topic="Calc", messages=[Turn(role="user", text="Quiz me")])
    events = [e async for e in stream_answer(client, request, topic)]

    error = client.requests[1]["messages"][-1]["content"][0]
    assert error["is_error"] and "questions" in error["content"]
    assert len(client.requests) == 2
    assert [e["type"] for e in events if e["type"] != "pending"] == ["step", "quiz", "done"]


async def test_no_quiz_in_a_socratic_session(topic) -> None:
    client = FakeAnswerClient(
        [
            ([tool_use("q1", "make_quiz", written_quiz_input())], "tool_use"),
            ([text("What do you think?")], "end_turn"),
        ]
    )
    request = AskRequest(
        topic="Calc", messages=[Turn(role="user", text="Quiz me", mode="socratic")]
    )
    events = [e async for e in stream_answer(client, request, topic)]

    assert [e["type"] for e in events if e["type"] != "pending"] == ["step", "text", "done"]
    assert client.requests[1]["messages"][-1]["content"][0]["is_error"]


def test_search_counts_each_documents_words_once(monkeypatch):
    from leqtern import tools

    tools._PAGE_TERMS.clear()
    calls = []
    real = tools.terms
    monkeypatch.setattr(tools, "terms", lambda text: calls.append(text) or real(text))
    info = DocInfo(
        id="cachedoc",
        name="a.pdf",
        page_count=2,
        pages=[PageInfo(1, None, "derivatives of functions"), PageInfo(2, None, "integrals")],
    )
    doc = TopicDoc("D1", info, None, {})
    first = tools.search_pages([doc], ["derivative"], "derivative")
    counted = len(calls)
    second = tools.search_pages([doc], ["derivative"], "derivative")
    assert first == second and first
    assert len(calls) == counted  # the pages were not split into words again


def test_longest_right_ignores_latex_dressing_and_small_gaps():
    from leqtern.quiz import WrittenQuiz, longest_right

    quiz = written_quiz_input()
    quiz["questions"][0]["answer"] = "$\\frac{\\hbar}{2}$"
    assert longest_right(WrittenQuiz.model_validate(quiz)) == []
    quiz["questions"][0]["answer"] = "2x, since the power rule brings the 2 down"
    assert longest_right(WrittenQuiz.model_validate(quiz)) == [1]


def test_giveaways_match_the_result_however_it_is_spaced():
    from leqtern.hints import HintsInput, giveaways

    hints = HintsInput(
        hints=["Think of Bayes.", "The peak is at \\left( 3/8 \\right)", "p= 3 / 8"],
        answer="$p = 3/8$",
    )
    assert giveaways(hints) == [2, 3]
    assert giveaways(HintsInput(hints=["Any"], answer="")) == []
