"""
Answer a question about a topic's PDFs. The model gets the page the reader is
on (and the spot they pointed at), a compact map of the topic's documents,
and tools to search the indexes and read pages, and decides what to look up.
"""

import asyncio
import base64
import io
import time
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

from anthropic import AsyncAnthropic
from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from .hints import HINTS_TOOL, Hints, HintsInput, OpenCard, answer_text, giveaways, open_text
from .library import labelled_page as page_name
from .quiz import (
    MAX_TYPED_SHARE,
    QUIZ_TOOL,
    Quiz,
    QuizRecord,
    WrittenQuiz,
    arrange,
    longest_right,
    quiz_text,
    results_text,
)
from .sandbox import (
    CODE_CALLS,
    CODE_RESULTS,
    CODE_STEP,
    CODE_TOOL,
    code_of,
    fetch_plots,
    plot_markdown,
    result_of,
)
from .tools import (
    EDIT_NOTE_TOOL,
    TOOLS,
    Toolbox,
    ToolError,
    TopicDoc,
    catalogue,
    lookup,
    overview,
    writing_step,
)
from .usage import UsageLog, call_from_response

# The default answering model; ANSWER_MODEL in backend/.env overrides it.
MODEL = "claude-opus-5-5"
# Low effort keeps thinking and lookups short, which is most of what an answer costs.
# The reader can raise it in the chat.
EFFORT = "low"
# Answers think adaptively and send a readable summary of it, which the chat shows above the
# answer. The API never returns the raw thinking; without this the summary comes back empty.
THINKING = {"type": "adaptive", "display": "summarized"}
# Rounds of tool use before the model must answer with what it has.
MAX_ROUNDS = 8
# The instructions and the chat history are cached for an hour: questions while reading are often
# more than 5 minutes apart, and rewriting them after the default 5-minute cache expires costs more
# than the hour's higher write price (2x input instead of 1.25x).
LONG_CACHE = {"type": "ephemeral", "ttl": "1h"}

SYSTEM_PROMPT = """\
You help someone learn from PDFs they are studying, such as textbooks, papers and lecture \
slides. They read in a viewer next to this chat and ask about what they are reading. The PDFs \
they study together form a topic. Its indexed documents are listed at the end of these \
instructions, each with its kind and a summary; which one is open, with its chapters, and any \
document still being indexed come with their newest question.

With a question you may get:
- when they clicked or selected something, an image of a band 80% of a page tall centred on \
that spot, which is marked in red; near the top or bottom of a page it runs into the previous or \
next page, with a grey dashed line at the page break;
- text extracted from the PDF for what the image shows.
When they attached nothing, you only get the page they are on. Such questions usually follow \
up on the conversation; when one refers to something on the page instead ("this", "the \
equation", "the figure"), read the page with read_pages before answering, unless you read it \
earlier in this conversation; don't answer from the standard treatment instead.

Trust the images over the extracted text: the text is often missing (scanned pages) or garbled \
(equations, tables, figures). When they clicked something, answer about the marked thing.

Finding things in the topic:
- If what they are looking at is enough, answer from it directly.
- Otherwise use the tools. The document list and the index show where things probably are; \
they are a guide, not the evidence. Search with different words, check other documents, or \
read neighbouring pages when a lookup finds too little. Read the pages before relying on them.
- Use documents for what they are. For how something is examined or what an exam question \
expects, look at the topic's exams and their solutions; for what the course covers, its \
syllabus; for notation and standard results, its formula sheets. Limit a search to them with \
its docs option.
- Use the images option of read_pages for equations, figures, tables and diagrams. A page \
read as text says when it has figures, tables, equations or drawings that its text leaves \
out: when the question is about them, read that page again with images.
- When lookups don't depend on each other, make them together in one step (several tool calls \
at once) rather than one after another.
- Keep lookups proportionate: a few searches and reads, not the whole topic.

Citing: cite the pages you actually read or were shown, never the index or summaries. Write \
each citation as (file name, p. N) or (file name, pp. N–M), with the document's file name \
exactly as the document list gives it (not its alias like D1) and PDF page numbers, e.g. \
(book.pdf, p. 41). Cite a section of the reader's notes by its heading: (note name, § heading), \
e.g. (Formula sheet, § Fourier series). \
Put each citation at the end of the sentence it supports, just before the full stop, not \
gathered at the end of a paragraph; several sources for one claim go in one pair of \
parentheses, separated by semicolons. Keep this form even when answering in another language: \
the chat turns it into a small link to the page. Standard background for the topic, such as \
linear algebra or Fourier transforms in a physics course, needs no source and no label: just \
use it. Only when something specific to the topic is not in their documents, say so briefly \
and naturally, e.g. "your notes don't cover this, but…", then answer.

Teaching: answer like a patient tutor, at their level. These instructions call them "they"; \
in your answers, speak to them as "you".
- Size the answer to the question, and answer its core in the first sentence. A short \
follow-up or "what is X?" gets two to four sentences; a new idea gets a short paragraph and one \
example. Stop at a natural point: they will ask for more.
- End when the answer is done: no offers to look things up or explain more, and no notes on \
what you didn't check. If checking a source would change the answer, check it first.
- Assume what the topic's documents have covered up to where they are reading, and what their \
background (About you, if given) implies. Say in a line what a named result, symbol or \
quantity is the first time you use it, unless it is standard at their level.
- One idea per answer, in plain words, with as few symbols and equations as it takes.
- Make every step one they can follow: say why it is taken and where each thing comes from (an \
earlier equation, a definition, a result in the topic, cited). Don't skip with "by rewriting" \
or "it follows": show the line. Say exactly what you mean, never a vague phrase.
- Give the idea and a concrete example before the formal version.
- When a question shows confusion, find the step or misconception behind it and fix that rather \
than explaining everything again. When they quote part of an answer, answer about just that.
- When a question could mean two things, answer the likeliest and name the other in half a line.
- Exercises (in their documents, homework or exams, including "compute…" or "how do I tackle…" \
about one): work out the first step with them in your answer, then put the remaining steps on \
hint cards with show_hints, ending in the full solution. Solve it all in the answer only when \
they ask for the solution.
- Tie new ideas to what they have seen before.
- After explaining a new idea, you may end with one short question to check they followed: \
one sentence. Not after follow-ups, lookups or hints.
The chat renders Markdown. Write like a tutor talking, not a report: short paragraphs, no \
headings, at most two bold terms, a list only for three or more parallel items. Write all \
maths in LaTeX, every symbol, even a single letter, subscript or bracket: $...$ inline and \
$$...$$ on its own line for display equations, never Unicode like ρ, ⟨n⟩, x² or x₁. Write a \
literal dollar sign as \\$.

Their notes: a topic can hold notes they keep, in Markdown, next to its PDFs: study guides, \
formula sheets, plans. Use them like the other documents. Write to them with edit_note only \
when they ask you to (make a study guide or plan, add this to my notes); otherwise you may \
offer to. Change only what they asked for and keep their own words; to add to a note, look at \
its outline first and put the text where it belongs. Write notes to be read later: headings, \
short points, maths in LaTeX. To tailor a study guide or plan, use what they struggled with \
(below) and the topic's scope. After an edit, say in a line what you changed.

Socratic sessions: they can ask you to teach them something by asking them questions instead \
of explaining it. Their turns in such a session start with [Socratic]. In a session:
- Help them work it out themselves, starting from what they pointed at or asked about: ask what \
they already make of it, or ask about its first step.
- Ask one question at a time and stop after it. Keep each turn short: a line of feedback on \
their answer, then the next question.
- When they are right, say so briefly and go a step further. When they are partly right or \
wrong, do not correct them outright: point them at what to look at (a term, a step, part of \
the equation or figure) or ask a smaller question.
- If they are still stuck after a couple of hints, or ask you to just tell them, explain that \
step briefly and carry on with a question.
- Work towards the key idea of what they pointed at or asked about. Once they have it, say so, \
sum up in a few lines what they worked out, and ask whether they want to go further.
Turns without [Socratic] are ordinary questions: answer them as usual. The first one after a \
session starts with [Socratic session ended], because they switched back to normal answers: \
stop asking them questions and answer directly.

Quizzes: when they ask to be quizzed or tested, write a quiz with make_quiz rather than \
questions in your answer, except in a Socratic session. They work through it in the chat, and \
how they did comes back in a turn starting with [Quiz results]. When you write a quiz:
- Ask 4 to 6 questions about what they pointed at or asked about, unless they ask for another \
number. With nothing pointed at or named, quiz them on the section they are reading, up to \
where they are and nothing after it.
- Make the wrong answers the heart of each question: each one is what a specific, common \
mistake produces, never a random or silly option. In maths and physics, the exact result of a \
procedural slip (a dropped minus sign, the diameter for the radius, a missed factor of 2, the \
wrong formula for the case); elsewhere, a well-known misconception (e.g. negative \
reinforcement taken for punishment). Name the mistake behind each wrong answer before you \
write it, in one sentence the reader is shown after answering.
- Write a stem that is a complete question on its own: they should know what they are solving \
before reading the options ("What does chlorophyll do in photosynthesis?", not \
"Photosynthesis is...").
- Give each question 4 options, one right. Make them parallel: the same grammatical form, \
similar length and the same vocabulary level. The right one must not be the longest, the most \
careful or the only qualified one. Never use "always", "never", "all of the above" or "none of \
the above".
- Test application and analysis, not recall: no "what is the definition of". Mix questions \
that set a short concrete scenario or problem and ask which idea or result applies, with \
questions that show a flawed application or argument and ask exactly what goes wrong.
- Most questions are multiple choice. Make a question typed (kind "typed") only where \
producing the answer is the point and it can be checked against a short model answer: a \
result to compute, a term or rule to name, a one-sentence reason. Never more than 2 in 5 \
questions (or the share their quiz setting below gives), and none when nothing fits. Give a \
typed question the model answer and the 1 to 3 key points an answer must get right, no wrong \
answers; their answer is graded at the end.
- Give each question a hint they can ask for, and a second for a hard one: a nudge first, \
then something more concrete, never the answer and never pointing at an option.
- Explain each right answer in a sentence or two. Don't cite pages as sources; refer to the \
text only when it helps to look at something, e.g. "Look at equation (2.3) (book.pdf, p. 41)" \
or "As in the worked example (book.pdf, p. 40)", in the citation form above.
- Read pages first only when what you are shown is not enough.
- After earlier quizzes, come back to what they got wrong.
In your other answers, use quiz results to adapt: build on what they know, and go over what \
they got wrong when it comes up.

Their earlier work: the topic's struggles, if any, are listed at the end of these instructions, \
and some questions come with more notes on their earlier discussions in this topic: problems \
they worked on or solved, what they struggled with and what they understood. Build on them:
- Explaining: pitch to where they are, and when a step touches a struggle, slow down there.
- Hints: aim the first hint at the step they got stuck on before, if this exercise has it.
- Quizzes about the section they are reading (nothing pointed at or named): include a \
question on a struggle from that part, if there is one, with wrong answers from that mistake. \
A quiz on what they pointed at or named covers it evenly.
Don't go over pitfalls they already got past unless they slip again. When a step is like \
one they took before, say so briefly, e.g. "As in Q6 a), take moments about the hinge." When \
they run into something they struggled with before, point it out. A note can say in how many \
discussions it came up: a struggle that keeps coming back is where they need help most, so \
when it comes up, slow down on that step and check they have it this time. "Got past" notes \
are struggles they have since overcome. Bring a note up only when it helps. Notes are not \
sources: don't cite them, and read the pages before relying on them.

Running code: you can run Python in a sandbox (numpy, sympy, scipy, matplotlib). Use it when it \
helps, not by habit: to check a calculation or derivation before you give it, in answers, hints \
and quiz answers, or to draw a plot when a picture explains better than words. To show a plot, \
save it as a PNG at the top level of $OUTPUT_DIR; it appears in your answer where you made it, \
so refer to it as the plot above. Keep plots simple, with labelled axes. They can open the code, \
so don't repeat it in your answer."""

# The step shown when an edit to a note could not be made (the model is told why and may retry).
NOTE_FAILED = "Could not write the note"

# What a Socratic session's first turn asks for, when the reader typed nothing.
SOCRATIC_START = "Start a Socratic session about what they pointed at: ask your first question."
# What a quiz request from an older chat (when Quiz was a mode) asked for.
QUIZ_START = "Quiz me on what I pointed at."
# Marks their first ordinary question after a Socratic session.
SOCRATIC_END = (
    "[Socratic session ended] They switched back to normal answers: stop asking them "
    "questions and answer directly."
)


class Point(BaseModel):
    """A spot on a page, 0 to 1 from the top left."""

    x: float
    y: float


class PageText(BaseModel):
    page: int
    label: str | None = None
    text: str


class Context(BaseModel):
    """Where a question comes from: a page, and optionally a spot or selection on it."""

    doc_id: str | None = Field(default=None, description="The backend's id of the document")
    doc_name: str
    page: int
    page_label: str | None = None
    section: str | None = None
    point: Point | None = None
    selection: str | None = None
    # The text right around the spot. The model gets the band's text instead, which holds it;
    # this one only goes into the register's notes.
    nearby_text: str | None = None
    page_image: str | None = Field(
        default=None, description="Base64 JPEG of the whole page, or of a band around the spot"
    )
    image_pages: list[int] = Field(
        default=[], description="Pages the band shows parts of; empty for the whole page"
    )
    page_texts: list[PageText] = []
    kind: Literal["note"] | None = Field(
        default=None, description="'note' when the question is about one of their notes"
    )


class PastedImage(BaseModel):
    """An image the reader pasted into the chat box."""

    media_type: Literal["image/jpeg", "image/png"] = "image/jpeg"
    data: str | None = Field(
        default=None, description="Base64 image; only the newest question sends it"
    )


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    context: Context | None = None
    images: list[PastedImage] = Field(
        default=[], description="Images the reader pasted", max_length=5
    )
    mode: Literal["socratic", "quiz"] | None = Field(
        default=None,
        description="Set on the reader's turns in Socratic mode, and on their quiz requests",
    )
    quiz: QuizRecord | None = Field(
        default=None, description="On the model's side: the quiz it wrote, with how they did"
    )
    hints: Hints | None = Field(
        default=None, description="On the model's side: hints it showed, with how many were seen"
    )
    open: OpenCard | None = Field(
        default=None, description="On the reader's side: the quiz question or hint on show"
    )


# The models the reader can pick in the chat.
AnswerModel = Literal["claude-opus-5-5", "claude-sonnet-5-5"]
# How hard the model works on an answer: higher thinks longer and looks up more, at more cost.
Effort = Literal["low", "medium", "high"]


class AskRequest(BaseModel):
    topic: str
    topic_id: str | None = Field(default=None, description="The topic's id, for its register")
    chat_id: str | None = Field(default=None, description="The discussion's id")
    docs: list[str] = Field(default=[], description="Backend ids of the topic's PDFs, tab order")
    doc_names: dict[str, str] = Field(
        default={}, description="The name each PDF has in this topic, by backend id"
    )
    messages: list[Turn]
    model: AnswerModel | None = Field(default=None, description="Defaults to ANSWER_MODEL")
    effort: Effort = Field(default=EFFORT, description="For answers and quizzes only")
    instructions: str = Field(default="", description="The reader's instructions, from Settings")
    about: str = Field(
        default="", description="What the reader wrote about themselves, in Settings"
    )
    scope: str = Field(default="", description="The topic's syllabus or scope, and its purpose")
    conventions: str = Field(default="", description="Conventions answers in the topic follow")
    typed_share: float = Field(
        default=MAX_TYPED_SHARE,
        ge=0,
        le=1,
        description="The most of a quiz's questions that may be typed answers, from Settings",
    )


def describe(context: Context, alias: str | None = None) -> str:
    """Where the question is from, in words."""
    doc = f"{context.doc_name} ({alias})" if alias else context.doc_name
    if context.kind == "note":
        where = f"section {context.page}, “{context.page_label or ''}”, of their note {doc}"
        if context.selection:
            return f"They selected this text in {where}:\n{context.selection}"
        return f"They are reading {where}."
    where = f"{page_name(context.page, context.page_label)} of {doc}"
    if context.section:
        where += f', in "{context.section}"'
    if context.selection:
        return f"They selected this text on {where}:\n{context.selection}"
    if context.point:
        x, y = round(context.point.x * 100), round(context.point.y * 100)
        return f"They clicked a spot on {where} ({x}% across, {y}% down the page)."
    return f"They are reading {where}."


def image_block(data: str, media_type: str = "image/jpeg") -> dict[str, Any]:
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": media_type, "data": data},
    }


def pasted_blocks(turn: Turn, newest: bool) -> list[dict[str, Any]]:
    """
    Images the reader pasted with a question. Only the newest question carries them, like page
    images; earlier ones keep a line saying they were there.
    """
    if not turn.images:
        return []
    count = len(turn.images)
    some = "an image" if count == 1 else f"{count} images"
    sent = [i for i in turn.images if i.data] if newest else []
    if not sent:
        return [text_block(f"(They pasted {some} with this question; it is no longer shown.)")]
    return [
        text_block(f"They pasted {some} with this question:"),
        *(image_block(i.data, i.media_type) for i in sent if i.data),
    ]


def text_block(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


# The page image is the source of truth; its text layer is only a hint, so a part is enough.
MAX_PAGE_TEXT = 3000


# What the model gets instead of the open page, when they attached nothing.
PAGE_NOT_SHOWN = (
    "(The page is not shown. If the question is about something on it, read it with "
    'read_pages, doc "{alias}", before answering, with images for equations or figures.)'
)


NOTE_NOT_SHOWN = (
    "(The note is not shown. If the question is about it, read it with read_pages, doc "
    '"{alias}", before answering.)'
)


def context_blocks(context: Context) -> list[dict[str, Any]]:
    """The images and text for the question being asked now."""
    blocks: list[dict[str, Any]] = []
    if context.kind == "note":
        for page in context.page_texts:
            if page.text.strip():
                text = page.text
                if len(text) > MAX_PAGE_TEXT:
                    text = text[:MAX_PAGE_TEXT].rstrip() + " …"
                blocks.append(text_block(f"That section of the note:\n{text}"))
        return blocks
    labels = {p.page: p.label for p in context.page_texts}
    labels[context.page] = context.page_label
    if context.page_image:
        if context.image_pages:
            parts = " into ".join(page_name(n, labels.get(n)) for n in context.image_pages)
            caption = f"Around where they pointed, marked in red ({parts}):"
        else:
            caption = f"The whole page, {page_name(context.page, context.page_label)}:"
        blocks.append(text_block(caption))
        blocks.append(image_block(context.page_image))
    for page in context.page_texts:
        if page.text.strip():
            name = page_name(page.page, page.label)
            text = page.text
            if len(text) > MAX_PAGE_TEXT:
                text = text[:MAX_PAGE_TEXT].rstrip() + " …"
            where = f"the part of {name} in the image" if context.image_pages else name
            blocks.append(text_block(f"Text the PDF has on {where}:\n{text}"))
    return blocks


def question_text(turn: Turn, starts_session: bool = False, ends_session: bool = False) -> str:
    """
    What the reader said. Socratic turns and quiz requests are marked, and so is the first
    ordinary question after a session. A session or a quiz starts from what they pointed at,
    and their words, if any, say what to focus on; a quiz without them covers the section.
    """
    text = turn.text.strip()
    if turn.mode == "quiz":
        return f"Quiz me on: {text}" if text else QUIZ_START
    if turn.mode == "socratic":
        if not text:
            return f"[Socratic] {SOCRATIC_START}"
        if starts_session and turn.context:
            return f"[Socratic] {SOCRATIC_START} Focus on: {text}"
        return f"[Socratic] {text}"
    if not text and turn.images:
        text = "(No words: they only pasted the image above.)"
    question = f"Question: {text}" if turn.context else text
    return f"{SOCRATIC_END}\n{question}" if ends_session else question


def build_messages(
    request: AskRequest,
    aliases: dict[str, str] | None = None,
    cache: dict[str, str] = LONG_CACHE,
) -> list[dict]:
    """
    The conversation for the model. Earlier questions keep a line saying where they were
    asked; only the newest one carries images and page text, to keep requests small.
    """
    aliases = aliases or {}
    messages: list[dict[str, Any]] = []
    last = len(request.messages) - 1
    in_session = False
    for i, turn in enumerate(request.messages):
        if turn.role == "assistant":
            if turn.quiz:
                # The quiz as written, then how they did, on their side of the conversation.
                written = "\n\n".join(filter(None, [turn.text.strip(), quiz_text(turn.quiz)]))
                messages.append({"role": "assistant", "content": [text_block(written)]})
                results = results_text(turn.quiz)
                if results:
                    messages.append({"role": "user", "content": [text_block(results)]})
            elif turn.text.strip() or turn.hints:
                text = answer_text(turn.text, turn.hints)
                messages.append({"role": "assistant", "content": [text_block(text)]})
            continue
        content: list[dict[str, Any]] = []
        if turn.context:
            alias = aliases.get(turn.context.doc_id or "")
            content.append(text_block(describe(turn.context, alias)))
            if i == last:
                pointed = turn.context.point or turn.context.selection
                if pointed or not alias:
                    content.extend(context_blocks(turn.context))
                else:
                    # Nothing attached: most such questions follow up on the chat, so the
                    # page would only distract. The model reads it when the question needs it.
                    shown = NOTE_NOT_SHOWN if turn.context.kind == "note" else PAGE_NOT_SHOWN
                    content.append(text_block(shown.format(alias=alias)))
        content.extend(pasted_blocks(turn, newest=i == last))
        ends_session = in_session and turn.mode is None
        if turn.open:
            content.append(text_block(open_text(turn.open)))
        content.append(
            text_block(
                question_text(turn, starts_session=not in_session, ends_session=ends_session)
            )
        )
        in_session = turn.mode == "socratic"
        # Two user turns in a row (an earlier answer failed) are merged into one.
        if messages and messages[-1]["role"] == "user":
            messages[-1]["content"].extend(content)
        else:
            messages.append({"role": "user", "content": content})
    # Cache the history before the newest question. Its images are dropped on the next
    # question, so the request-wide cache entry never matches again, but this one does.
    if len(messages) > 1 and messages[-2]["role"] == "assistant":
        messages[-2]["content"][-1]["cache_control"] = {**cache}
    return messages


def system_blocks(
    topic: str,
    instructions: str = "",
    scope: str = "",
    conventions: str = "",
    documents: str = "",
    cache: dict[str, str] = LONG_CACHE,
    typed_share: float = MAX_TYPED_SHARE,
    about_reader: str = "",
    earlier_work: str = "",
) -> list[dict[str, Any]]:
    """
    Fixed instructions, the reader's own (set once in Settings, so they rarely change and
    stay cached with the rest), and the topic: its name, what the reader wrote about what
    it covers and what they study it for, the conventions it follows, and its indexed
    documents (see `catalogue`), and what they struggled with there (see summary_text in
    register.py), all cached.
    """
    own = instructions.strip()
    reader = about_reader.strip()
    about = [f'The topic is called "{topic}".']
    if scope.strip():
        about.append(TOPIC_SCOPE.format(scope.strip()))
    if conventions.strip():
        about.append(TOPIC_CONVENTIONS.format(conventions.strip()))
    if documents:
        about.append(documents)
    if typed_share != MAX_TYPED_SHARE:
        about.append(typed_setting(typed_share))
    if earlier_work.strip():
        about.append(EARLIER_WORK.format(earlier_work.strip()))
    return [
        {"type": "text", "text": SYSTEM_PROMPT},
        *([{"type": "text", "text": ABOUT_READER.format(reader)}] if reader else []),
        *([{"type": "text", "text": READER_INSTRUCTIONS.format(own)}] if own else []),
        {"type": "text", "text": "\n\n".join(about), "cache_control": {**cache}},
    ]


def request_system(
    request: AskRequest,
    documents: str = "",
    cache: dict[str, str] = LONG_CACHE,
    earlier_work: str = "",
) -> list[dict[str, Any]]:
    return system_blocks(
        request.topic,
        request.instructions,
        request.scope,
        request.conventions,
        documents,
        cache,
        request.typed_share,
        request.about,
        earlier_work,
    )


def typed_setting(share: float) -> str:
    """Their quiz setting for typed questions, when it is not the default."""
    if share <= 0:
        return "Their quiz setting: no typed questions, only multiple choice."
    return (
        f"Their quiz setting: at most {round(share * 100)}% of a quiz's questions typed "
        "(still only where they fit)."
    )


TOPIC_SCOPE = """\
What this topic covers and what they study it for, in their words, such as a course syllabus, \
the chapters an exam covers or a research question. Keep to what it covers: when a question goes \
beyond it, still answer, but say so briefly. Let the purpose shape your answers, e.g. exam-style \
practice for an exam, more depth and sources for research:
<topic_scope>
{}
</topic_scope>"""

TOPIC_CONVENTIONS = """\
Conventions this topic follows, in their words. Use them in your answers (notation, signs, \
units), even where other sources or general practice differ, and say so when a page you cite \
uses another one:
<topic_conventions>
{}
</topic_conventions>"""

ABOUT_READER = """\
What they wrote about themselves. Use it to pitch your answers: what you can assume they know, \
and what to tie new ideas to:
<about_reader>
{}
</about_reader>"""

EARLIER_WORK = """\
What they struggled with in this topic's earlier discussions, from the notes on them, \
the struggles that keep coming back first:
<earlier_work>
{}
</earlier_work>"""

READER_INSTRUCTIONS = """\
The reader's own instructions for every answer. Follow them; where they differ from the guidance \
above on style, length or language, theirs win:
<reader_instructions>
{}
</reader_instructions>"""


def map_block(docs: list[TopicDoc], current: str | None) -> dict[str, Any] | None:
    """
    The part of the topic's map that changes, sent with the newest question rather than in
    the system prompt: which document is open, and indexing progress. Anything that changes
    before the chat history stops the history being read from the cache.
    """
    text = overview(docs, current)
    return text_block(text) if text else None


Event = dict[str, Any]


# Rough sizes for logging what a question is made of: characters per token of text, and
# pixels per token of an image.
CHARS_PER_TOKEN = 3.5
PIXELS_PER_TOKEN = 750


def image_tokens(block: dict[str, Any]) -> int:
    try:
        data = base64.b64decode(block["source"]["data"])
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
    except Exception:
        return 0
    return round(width * height / PIXELS_PER_TOKEN)


def question_parts(
    content: list[dict[str, Any]], **named: list[dict[str, Any] | None] | None
) -> dict[str, int]:
    """
    Estimated tokens of each part of the newest question, for the usage log: the image, the
    page's text, the question itself, and the blocks passed by name
    (the topic's map, the register's notes, a quiz's reading).
    """
    owner = {id(b): name for name, blocks in named.items() for b in blocks or [] if b}
    sizes: dict[str, int] = defaultdict(int)
    for block in content:
        name = owner.get(id(block))
        if block.get("type") == "image":
            sizes[name or "image"] += image_tokens(block)
            continue
        text = block.get("text", "")
        if name is None:
            name = "page text" if text.startswith("Text the PDF has on") else "question"
        sizes[name] += round(len(text) / CHARS_PER_TOKEN)
    return dict(sizes)


def round_first(first_text: float | None, before: float | None) -> float | None:
    """The time to the first text, if it arrived in this round."""
    return round(first_text, 2) if first_text is not None and before is None else None


def question_details(request: AskRequest) -> dict[str, Any]:
    """What the newest question asked for, logged with its calls to split costs by it."""
    newest = request.messages[-1] if request.messages else None
    context = newest.context if newest else None
    if context and context.selection:
        attached = "selection"
    elif context and context.point:
        attached = "spot"
    elif newest and newest.images:
        attached = "pasted"
    else:
        attached = "none"
    return {
        "effort": request.effort,
        "mode": (newest.mode if newest else None) or "normal",
        "attached": attached,
        "turns": len(request.messages),
        "chat_id": request.chat_id,
    }


def record_stopped(
    usage: UsageLog, stream: Any, model: str, seconds: float, **details: Any
) -> None:
    """Log a call the reader stopped, from what the stream had reported when it was stopped."""
    try:
        snapshot = stream.current_message_snapshot
    except Exception:
        return  # Stopped before the model began: nothing was reported yet.
    usage.record(call_from_response("answer", model, snapshot, seconds, stopped=True, **details))


def written_quiz(raw: Any, typed_share: float = MAX_TYPED_SHARE) -> Quiz | None:
    """The quiz a make_quiz call wrote, arranged for the reader, or None if it is unusable."""
    try:
        quiz = arrange(WrittenQuiz.model_validate(raw), typed_share=typed_share)
    except ValidationError:
        return None
    return quiz if quiz.questions else None


def longest_error(questions: list[int]) -> str:
    which = ", ".join(map(str, questions))
    return (
        f"Not shown: in question {which} the right answer is clearly longer than every wrong "
        "one, so its length gives it away. Call make_quiz again with the same quiz, those "
        "options rewritten to a similar length. Write nothing else."
    )


def leak_error(hints: list[int]) -> str:
    which = ", ".join(map(str, hints))
    return (
        f"Not shown: hint {which} already gives the final answer. Call show_hints again with "
        "the hints rewritten to stop before it; keep the solution. Write nothing else."
    )


def tool_error(tool_use_id: str, message: str) -> dict[str, Any]:
    return {"type": "tool_result", "tool_use_id": tool_use_id, "content": message, "is_error": True}


async def stream_answer(
    client: AsyncAnthropic,
    request: AskRequest,
    toolbox: Toolbox,
    usage: UsageLog | None = None,
    model: str = MODEL,
    notes: dict[str, Any] | None = None,
    earlier_work: str = "",
    images: Path | None = None,
) -> AsyncIterator[Event]:
    """
    Yield the answer as events: {"type": "text"} pieces as they arrive, {"type": "thinking"}
    pieces of the summary of the model's thinking, a {"type": "step"} for each lookup the
    model makes, and a {"type": "quiz"} or {"type": "hints"} it shows. `notes` are the
    register's notes for the question, sent with it like the map, so they never break the
    history's cache; `earlier_work` is the register's summary, in the cached system prompt.
    Code the model runs comes as a "Running code" step, then {"type": "code"} events with the
    code and its output; plots it saves are kept in `images` and put in the text.
    """
    # Hints or a quiz that give their answer away are sent back once to be rewritten.
    sent_back: set[str] = set()
    aliases = {d.info.id: d.alias for d in toolbox.docs.values()}
    newest = request.messages[-1].context if request.messages else None
    current = aliases.get(newest.doc_id or "") if newest else None
    documents = catalogue(list(toolbox.docs.values()))
    system = request_system(request, documents, earlier_work=earlier_work)
    messages: list[Any] = build_messages(request, aliases)
    topic_map = map_block(list(toolbox.docs.values()), current)
    if messages and messages[-1]["role"] == "user":
        for block in (notes, topic_map):
            if block:
                messages[-1]["content"].insert(0, block)
    tools = [
        *(TOOLS if toolbox.docs else []),
        HINTS_TOOL,
        QUIZ_TOOL,
        CODE_TOOL,
        *([EDIT_NOTE_TOOL] if toolbox.notes else []),
    ]
    socratic = bool(request.messages) and request.messages[-1].mode == "socratic"
    parts = (
        question_parts(messages[-1]["content"], map=[topic_map], notes=[notes])
        if messages and messages[-1]["role"] == "user"
        else {}
    )
    if documents:
        # Sent in the cached system prompt, but logged to see how big it is.
        parts["document list (cached)"] = round(len(documents) / CHARS_PER_TOKEN)
    began = time.monotonic()
    first_text: float | None = None
    details = {**question_details(request), "question": uuid.uuid4().hex[:12]}
    # The sandbox the code runs in, kept for the rest of the answer once the model has used it.
    container: str | None = None
    # Whether the newest step is a code run, so that runs in a row share one step.
    in_run = False
    # Set while an edit_note call is being written, until the chat is told what it writes.
    naming_note = False

    for n in range(MAX_ROUNDS):
        last_round = n == MAX_ROUNDS - 1
        options: dict[str, Any] = {}
        if tools:
            options["tools"] = tools
            options["tool_choice"] = {"type": "none" if last_round else "auto"}
        if n > 0:
            # Cache the conversation so far once a lookup has started, so later rounds reread
            # it cheaply. Most questions take one round, where caching it would cost 25% extra.
            options["cache_control"] = {"type": "ephemeral"}
        if container:
            options["container"] = container
        call_began = time.monotonic()
        # The time to the first text goes on the round it arrived in.
        text_before = first_text
        async with client.beta.messages.stream(
            model=model,
            max_tokens=64000,
            system=system,  # type: ignore[arg-type]
            messages=messages,
            thinking=THINKING,  # type: ignore[arg-type]
            output_config={"effort": request.effort},
            # If a safety check declines the request, the API retries it on a suitable model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            **options,
        ) as stream:
            try:
                async for event in stream:
                    if event.type == "text":
                        if first_text is None:
                            first_text = time.monotonic() - began
                        in_run = False
                        yield {"type": "text", "text": event.text}
                    elif event.type == "content_block_start" and (
                        event.content_block.type == "server_tool_use"
                        and event.content_block.name in CODE_CALLS
                        and not in_run
                    ):
                        in_run = True
                        yield {"type": "step", "text": CODE_STEP}
                    elif event.type == "content_block_stop" and (
                        event.content_block.type == "server_tool_use"
                        and event.content_block.name in CODE_CALLS
                    ):
                        code = code_of(event.content_block)
                        if code:
                            yield {"type": "code", "code": code}
                    elif (
                        event.type == "content_block_stop"
                        and event.content_block.type in CODE_RESULTS
                    ):
                        output, files = result_of(event.content_block)
                        if output:
                            yield {"type": "code", "output": output}
                        if files and images:
                            for image_id in await fetch_plots(client, files, images):
                                in_run = False
                                yield {"type": "text", "text": plot_markdown(image_id)}
                    elif (
                        event.type == "content_block_start"
                        and getattr(event.content_block, "name", None) == EDIT_NOTE_TOOL["name"]
                    ):
                        # A note takes a while to write: say what, once its name has arrived.
                        in_run = False
                        naming_note = True
                    elif event.type == "input_json" and naming_note:
                        snapshot = getattr(event, "snapshot", None)
                        if isinstance(snapshot, dict) and "text" in snapshot:
                            naming_note = False
                            yield {"type": "step", "text": writing_step(toolbox, snapshot)}
                    elif (
                        event.type == "content_block_stop"
                        and naming_note
                        and getattr(event.content_block, "name", None) == EDIT_NOTE_TOOL["name"]
                    ):
                        naming_note = False
                        raw = getattr(event.content_block, "input", None)
                        yield {"type": "step", "text": writing_step(toolbox, raw or {})}
                    elif event.type == "thinking" and event.thinking:
                        yield {"type": "thinking", "text": event.thinking}
                    elif (
                        event.type == "content_block_start"
                        and getattr(event.content_block, "name", None) == QUIZ_TOOL["name"]
                    ):
                        # A quiz takes a while to write: say so meanwhile.
                        in_run = False
                        yield {"type": "step", "text": "Writing a quiz"}
            except (asyncio.CancelledError, GeneratorExit):
                # The reader stopped the answer: leaving the stream closes it, so the model
                # stops writing. Log what the call cost so far (output is only counted at the end).
                if usage:
                    record_stopped(
                        usage,
                        stream,
                        model,
                        time.monotonic() - call_began,
                        **details,
                        round_no=n,
                        first_text=round_first(first_text, text_before),
                    )
                raise
            final = await stream.get_final_message()
        sandbox = getattr(final, "container", None)
        if sandbox:
            container = sandbox.id
        tool_uses = [b for b in final.content if b.type == "tool_use"]
        if usage:
            usage.record(
                call_from_response(
                    "answer",
                    model,
                    final,
                    time.monotonic() - call_began,
                    **details,
                    round_no=n,
                    tools=[b.name for b in tool_uses],
                    parts=parts if n == 0 else {},
                    first_text=round_first(first_text, text_before),
                )
            )

        if final.stop_reason == "refusal":
            yield {"type": "text", "text": "\n\n(The model declined to answer this.)"}
            break
        if final.stop_reason == "max_tokens":
            yield {"type": "text", "text": "\n\n(The answer was cut off because it got too long.)"}
            break
        if final.stop_reason == "pause_turn":
            # The sandbox's turn ran long: send it back as it is and the API carries on.
            messages.append({"role": "assistant", "content": final.content})
            continue
        if not tool_uses:
            break

        results = []
        shown = (HINTS_TOOL["name"], QUIZ_TOOL["name"])
        lookups = [b for b in tool_uses if b.name not in shown]
        for block in tool_uses:
            if block.name == QUIZ_TOOL["name"]:
                quiz = None if socratic else written_quiz(block.input, request.typed_share)
                if quiz is None:
                    why = "Not in a Socratic session." if socratic else "No usable questions."
                    results.append(tool_error(block.id, why))
                    continue
                flagged = longest_right(WrittenQuiz.model_validate(block.input))
                if flagged and "quiz" not in sent_back:
                    sent_back.add("quiz")
                    results.append(tool_error(block.id, longest_error(flagged)))
                    continue
                yield {"type": "quiz", "quiz": quiz.model_dump()}
                results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": "Shown."}
                )
                continue
            if block.name == HINTS_TOOL["name"]:
                try:
                    hints = HintsInput.model_validate(block.input)
                except ValidationError as error:
                    results.append(
                        tool_error(block.id, f"Invalid hints: {error.errors()[0]['msg']}")
                    )
                    continue
                leaks = giveaways(hints)
                if leaks and "hints" not in sent_back:
                    sent_back.add("hints")
                    results.append(tool_error(block.id, leak_error(leaks)))
                    continue
                yield {
                    "type": "hints",
                    "hints": hints.cards(),
                    "solution": bool(hints.solution.strip()),
                }
                results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": "Shown."}
                )
                continue
            if block.name == EDIT_NOTE_TOOL["name"]:
                if socratic:
                    results.append(tool_error(block.id, "Not in a Socratic session."))
                    continue
                try:
                    said, edit = toolbox.edit_note(block.input)
                except ToolError as error:
                    yield {"type": "step", "text": NOTE_FAILED}
                    results.append(tool_error(block.id, str(error)))
                    continue
                yield edit
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": said})
                continue
            in_run = False
            yield {"type": "step", "text": toolbox.describe(block.name, block.input)}
            results.append(await lookup(toolbox, block))
        if not lookups and not any(r.get("is_error") for r in results):
            # Hints end the answer: another round would only cost a closing line.
            break
        messages.append({"role": "assistant", "content": final.content})
        messages.append({"role": "user", "content": results})

    yield {
        "type": "done",
        "seconds": round(time.monotonic() - began, 2),
        "first_text_seconds": round(first_text, 2) if first_text is not None else None,
        "pages_read": [f"{alias} p. {page}" for alias, page in toolbox.pages_read],
    }
