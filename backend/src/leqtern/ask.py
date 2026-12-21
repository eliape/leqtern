"""
Answer a question about a topic's PDFs. The model gets the page the reader is
on (and the spot they pointed at), a compact map of the topic's documents,
and tools to search the indexes and read pages, and decides what to look up.
"""

import base64
import io
import json
import re
import time
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from .hints import HINTS_TOOL, Hints, HintsInput, OpenCard, answer_text, giveaways, open_text
from .library import labelled_page as page_name
from .llm import LLM, Event, Round, Tool, ToolReply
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
from .tools import (
    EDIT_NOTE_TOOL,
    TOOLS,
    Toolbox,
    ToolError,
    TopicDoc,
    catalogue,
    lookup_tools,
    overview,
    writing_step,
)
from .usage import UsageLog, call_from_response
from .visuals import VISUAL_TOOL, Visuals, visual_preview, visual_tool_run, without_data_file

# The default answering model; ANSWER_MODEL in backend/.env overrides it. Sonnet costs well
# under half what Opus does a question (2.7 against 6.5 cents in December 2026).
MODEL = "claude-sonnet-5-6"
# Medium effort: low kept thinking and lookups short, but gave Sonnet too little room. The
# reader can change it in the chat.
EFFORT = "medium"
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
and quiz answers, or to compute what a figure shows. They can open the code, so don't repeat it \
in your answer.

Figures: when a picture explains better than words, draw it with show_visual: a chart, or an \
interactive demo when playing with a parameter builds intuition (a Bloch sphere with sliders \
for its angles, a wave whose frequency they set). Keep it simple, with labelled axes. Only for \
what it can't draw, save a matplotlib PNG at the top level of $OUTPUT_DIR; it appears where you \
made it."""

# What only applies when answers can run code (API mode; see llm/).
RUNNING_CODE = SYSTEM_PROMPT[
    SYSTEM_PROMPT.index("\n\nRunning code:") : SYSTEM_PROMPT.index("\n\nFigures:")
]
MATPLOTLIB = SYSTEM_PROMPT[SYSTEM_PROMPT.index(" Only for what it can't draw") :]


def without_code(prompt: str) -> str:
    """The instructions for a way in that runs no code: no sandbox, figures only as visuals."""
    return prompt.replace(RUNNING_CODE, "").replace(MATPLOTLIB, "")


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


# A visual's place in an earlier answer. The model sees a note instead: given the address, it
# wrote one with a made-up id rather than call show_visual, and the chat had nothing to show.
PAST_VISUAL = re.compile(r"!\[Visual\]\(/api/visuals/[0-9a-f]{32}\)")


def past_visuals(text: str) -> str:
    return PAST_VISUAL.sub("[A visual made with show_visual was shown here.]", text)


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
AnswerModel = Literal["claude-opus-5-6", "claude-sonnet-5-6"]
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
                said = past_visuals(turn.text).strip()
                written = "\n\n".join(filter(None, [said, quiz_text(turn.quiz)]))
                messages.append({"role": "assistant", "content": [text_block(written)]})
                results = results_text(turn.quiz)
                if results:
                    messages.append({"role": "user", "content": [text_block(results)]})
            elif turn.text.strip() or turn.hints:
                text = answer_text(past_visuals(turn.text), turn.hints)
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
    fixed = [
        {"type": "text", "text": SYSTEM_PROMPT},
        *([{"type": "text", "text": ABOUT_READER.format(reader)}] if reader else []),
        *([{"type": "text", "text": READER_INSTRUCTIONS.format(own)}] if own else []),
    ]
    # Two cache points: one after what every topic shares, one after the topic. The topic's
    # part changes when a source is added or renamed or the register's summary changes (on
    # leaving a discussion); the next question then rewrites only that part and the chat,
    # not the whole prompt.
    fixed[-1] = {**fixed[-1], "cache_control": {**cache}}
    return [*fixed, {"type": "text", "text": "\n\n".join(about), "cache_control": {**cache}}]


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


def unstring(raw: Any) -> Any:
    """
    A tool input with any field the model sent as a JSON string decoded, as models sometimes
    do with a long list (e.g. "questions": "[{...}]"), so the call needn't be written again.
    """
    if isinstance(raw, dict):
        return {k: unstring(v) for k, v in raw.items()}
    if isinstance(raw, list):
        return [unstring(v) for v in raw]
    if isinstance(raw, str) and raw.lstrip()[:1] in ("[", "{"):
        try:
            return unstring(json.loads(raw))
        except ValueError:
            return raw
    return raw


def written_quiz(raw: Any, typed_share: float = MAX_TYPED_SHARE) -> tuple[WrittenQuiz, Quiz] | str:
    """
    The quiz a make_quiz call wrote, and as arranged for the reader; or, if it is unusable,
    what is wrong with it, for the model to fix in one go.
    """
    try:
        written = WrittenQuiz.model_validate(unstring(raw))
    except ValidationError as error:
        problems = [
            f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in error.errors()[:3]
        ]
        return "Not shown, the input is invalid: " + "; ".join(problems)
    quiz = arrange(written, typed_share=typed_share)
    if not quiz.questions:
        return "Not shown: no question has a right answer and, for multiple choice, wrong ones."
    return written, quiz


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


async def stream_answer(
    llm: LLM,
    request: AskRequest,
    toolbox: Toolbox,
    usage: UsageLog | None = None,
    model: str = MODEL,
    notes: dict[str, Any] | None = None,
    earlier_work: str = "",
    images: Path | None = None,
    visuals: Visuals | None = None,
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
    aliases = {d.info.id: d.alias for d in toolbox.docs.values()}
    newest = request.messages[-1].context if request.messages else None
    current = aliases.get(newest.doc_id or "") if newest else None
    documents = catalogue(list(toolbox.docs.values()))
    system = request_system(request, documents, earlier_work=earlier_work)
    if not llm.code_execution:
        system[0] = {**system[0], "text": without_code(system[0]["text"])}
    messages: list[Any] = build_messages(request, aliases)
    topic_map = map_block(list(toolbox.docs.values()), current)
    if messages and messages[-1]["role"] == "user":
        for block in (notes, topic_map):
            if block:
                messages[-1]["content"].insert(0, block)
    socratic = bool(request.messages) and request.messages[-1].mode == "socratic"
    # JSON files the model's code saves, by name, for its visuals to show.
    outputs: dict[str, Any] = {}
    tools = answer_tools(
        toolbox, socratic, request.typed_share, visuals, outputs, code=llm.code_execution
    )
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

    def log(r: Round) -> None:
        if usage:
            usage.record(
                call_from_response(
                    "answer",
                    model,
                    r.response,
                    r.seconds,
                    **details,
                    round_no=r.round_no,
                    tools=r.tools,
                    parts=parts if r.round_no == 0 and not r.stopped else {},
                    first_text=r.first_text,
                    stopped=r.stopped,
                )
            )

    answer = llm.converse(
        model=model,
        system=system,
        messages=messages,
        effort=request.effort,
        tools=tools,
        max_rounds=MAX_ROUNDS,
        thinking=THINKING,
        on_round=log,
        plots=images,
        outputs=outputs,
    )
    # Closed with this generator when the reader stops the answer, so the call stops too.
    async with aclosing(answer):
        async for event in answer:
            if event["type"] == "text" and first_text is None:
                first_text = time.monotonic() - began
            yield event

    yield {
        "type": "done",
        "seconds": round(time.monotonic() - began, 2),
        "first_text_seconds": round(first_text, 2) if first_text is not None else None,
        "pages_read": [f"{alias} p. {page}" for alias, page in toolbox.pages_read],
    }


def visual_tool(visuals: Visuals, outputs: dict[str, Any] | None, code: bool = True) -> Tool:
    run = visual_tool_run(visuals, {} if outputs is None else outputs)
    spec = VISUAL_TOOL if code else without_data_file(VISUAL_TOOL)
    return Tool(spec, run, preview=visual_preview, card="visual")


def answer_tools(
    toolbox: Toolbox,
    socratic: bool,
    typed_share: float,
    visuals: Visuals | None = None,
    outputs: dict[str, Any] | None = None,
    code: bool = True,
) -> list[Tool]:
    """
    The tools an answer can use: lookups (when the topic has documents), hints, quizzes,
    visuals (given where to keep them; reading data the model's code saved only with `code`)
    and, when the topic has notes, editing them. Hints or a quiz that give their answer away
    are sent back once to be rewritten.
    """
    sent_back: set[str] = set()

    async def make_quiz(raw: dict[str, Any]) -> AsyncIterator[Event | ToolReply]:
        if socratic:
            yield ToolReply("Not in a Socratic session.", is_error=True, shown=True)
            return
        made = written_quiz(raw, typed_share)
        if isinstance(made, str):
            yield ToolReply(made, is_error=True, shown=True)
            return
        written, quiz = made
        flagged = longest_right(written)
        if flagged and "quiz" not in sent_back:
            sent_back.add("quiz")
            yield ToolReply(longest_error(flagged), is_error=True, shown=True)
            return
        yield {"type": "quiz", "quiz": quiz.model_dump()}
        yield ToolReply("Shown.", shown=True)

    async def show_hints(raw: dict[str, Any]) -> AsyncIterator[Event | ToolReply]:
        try:
            hints = HintsInput.model_validate(raw)
        except ValidationError as error:
            yield ToolReply(f"Invalid hints: {error.errors()[0]['msg']}", is_error=True, shown=True)
            return
        leaks = giveaways(hints)
        if leaks and "hints" not in sent_back:
            sent_back.add("hints")
            yield ToolReply(leak_error(leaks), is_error=True, shown=True)
            return
        yield {"type": "hints", "hints": hints.cards(), "solution": bool(hints.solution.strip())}
        yield ToolReply("Shown.", shown=True)

    async def edit_note(raw: dict[str, Any]) -> AsyncIterator[Event | ToolReply]:
        if socratic:
            yield ToolReply("Not in a Socratic session.", is_error=True)
            return
        try:
            said, edit = toolbox.edit_note(raw)
        except ToolError as error:
            yield {"type": "step", "text": NOTE_FAILED}
            yield ToolReply(str(error), is_error=True)
            return
        yield edit
        yield ToolReply(said)

    def writing_quiz(_raw: dict[str, Any] | None, _done: bool) -> Event | None:
        # A quiz takes a while to write: say so meanwhile. A quiz sent back to be fixed is
        # written again under the same step, so the reader sees one quiz being written.
        if "writing quiz" in sent_back:
            return None
        sent_back.add("writing quiz")
        return {"type": "step", "text": "Writing a quiz"}

    def writing_note(raw: dict[str, Any] | None, done: bool) -> Event | None:
        # A note takes a while to write: say what, once its name has arrived.
        if raw is None or not (done or "text" in raw):
            return None
        return {"type": "step", "text": writing_step(toolbox, raw)}

    return [
        *(lookup_tools(toolbox, TOOLS) if toolbox.docs else []),
        Tool(HINTS_TOOL, show_hints),
        Tool(QUIZ_TOOL, make_quiz, preview=writing_quiz, card="quiz"),
        *([Tool(EDIT_NOTE_TOOL, edit_note, preview=writing_note)] if toolbox.notes else []),
        *([visual_tool(visuals, outputs, code)] if visuals else []),
    ]
