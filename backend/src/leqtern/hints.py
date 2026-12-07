"""
Hints for an exercise: the answering model can show them as a deck of cards, from a nudge to
the full solution on the last card, which the reader turns over one at a time.
"""

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

HINTS_TOOL: dict[str, Any] = {
    "name": "show_hints",
    "description": (
        "Show the remaining steps of an exercise as cards they turn over one at a time, after "
        "your answer has worked out the first step with them: hints, then the full solution "
        "on the last card. Use it for exercises unless they asked for the solution."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "hints": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Usually 2 or 3, gentlest first: the first names the idea or "
                "step to try next, each later one adds one step. No hint gives the result the "
                "exercise asks for. Maths in LaTeX.",
            },
            "solution": {
                "type": "string",
                "description": "The full worked solution, shown as the last card. Maths in LaTeX.",
            },
            "answer": {
                "type": "string",
                "description": "The final result alone, e.g. $p = 3/8$; never shown, only used "
                "to check that no hint gives it away.",
            },
        },
        "required": ["hints", "solution", "answer"],
    },
}


class HintsInput(BaseModel):
    hints: list[str] = Field(min_length=1, max_length=10)
    solution: str = ""
    answer: str = ""

    def cards(self) -> list[str]:
        """The cards in order: the hints, then the solution if there is one."""
        cards = [h for h in self.hints if h.strip()]
        return [*cards, self.solution] if self.solution.strip() else cards


def bare(text: str) -> str:
    """Text without the spacing and LaTeX dressing that differ between equal results."""
    text = re.sub(r"\\(left|right|big|Big|,|;|!|quad|displaystyle)", "", text)
    return re.sub(r"[\s${}]", "", text).lower()


def giveaways(hints: HintsInput) -> list[int]:
    """
    The hints (numbered from 1) that already hold the final result, the whole of it or what
    follows its last "=", when that is long enough not to turn up by chance.
    """
    result = bare(hints.answer)
    wanted = {result, result.rsplit("=", 1)[-1]} if result else set()
    wanted = {w for w in wanted if len(w) >= 3}
    return [n for n, hint in enumerate(hints.hints, 1) if any(w in bare(hint) for w in wanted)]


class Hints(BaseModel):
    """Hints as the chat keeps them: with how many the reader has turned over."""

    items: list[str]
    revealed: int = 0
    solution: bool = Field(default=False, description="Whether the last card is the solution")


class OpenCard(BaseModel):
    """A quiz question or hint on show in the chat when the reader asked."""

    kind: Literal["quiz", "hint"]
    number: int
    of: int
    text: str


def open_text(card: OpenCard) -> str:
    """Which card they were looking at, so "why not B?" is understood."""
    what = "question" if card.kind == "quiz" else "hint"
    where = "quiz" if card.kind == "quiz" else "hints"
    return f"[Open in the chat: {what} {card.number} of {card.of} of your {where}: {card.text}]"


def hints_text(hints: Hints) -> str:
    """The hints as the model reads them back in the conversation."""
    last = "; the last is the full solution" if hints.solution else ""
    lines = [
        f"[Hints shown as cards{last}; they turned over {hints.revealed} of {len(hints.items)}]"
    ]
    lines += [f"{i}. {hint}" for i, hint in enumerate(hints.items, 1)]
    return "\n".join(lines)


def answer_text(text: str, hints: Hints | None) -> str:
    """An answer's text, followed by any hints it showed."""
    if not hints:
        return text
    return f"{text.strip()}\n\n{hints_text(hints)}".strip()
