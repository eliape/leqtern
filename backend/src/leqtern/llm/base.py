"""What every way of reaching Claude offers, and the pieces requests and answers are made of."""

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

# One thing to show in the chat while an answer arrives: {"type": "text", "text": ...},
# {"type": "thinking", ...}, {"type": "step", ...}, {"type": "code", ...}, or whatever a tool
# shows (a quiz, hints, a note edit).
Event = dict[str, Any]


@dataclass
class ToolReply:
    """What a tool call gives back to the model."""

    # Text, or a list of text and image blocks in the Messages API's shape.
    content: str | list[dict[str, Any]]
    is_error: bool = False
    # The call showed the reader something (a quiz, hints) rather than looking something up.
    # When every call of a round only showed something, the answer is over: another round
    # would only add a closing line.
    shown: bool = False


# Runs one call with the model's input: yields events to show, and lastly its ToolReply.
ToolRun = Callable[[dict[str, Any]], AsyncIterator[Event | ToolReply]]


@dataclass
class Tool:
    """A tool the model can call, run here in the backend."""

    # Its definition in the Messages API's shape: name, description, input_schema.
    spec: dict[str, Any]
    run: ToolRun
    # An event to show while the model is still writing a call, from the input so far (None
    # before any has arrived; `done` once all of it has). The first one given is shown.
    preview: Callable[[dict[str, Any] | None, bool], Event | None] | None = None
    # A placeholder card the chat shows while the call is written ("quiz", "visual"): see Cards.
    card: str | None = None

    @property
    def name(self) -> str:
        return self.spec["name"]


@dataclass
class Round:
    """One model call of an answer or a parse, for the usage log."""

    # The call's response, or what had arrived when it was stopped. It has the Messages
    # API's `usage`, `model` and `stop_reason` (see usage.call_from_response).
    response: Any
    seconds: float
    round_no: int
    tools: list[str] = field(default_factory=list)
    stopped: bool = False
    # Seconds from the start to the answer's first text, on the round it arrived in.
    first_text: float | None = None


class LLMError(Exception):
    """A model call failed; the message says why, in words for the reader."""


class LLMAuthError(LLMError):
    pass


class LLMRateLimit(LLMError):
    pass


class LLMBadRequest(LLMError):
    pass


class LLMUnavailable(LLMError):
    pass


class LLM(Protocol):
    # "api" or "subscription", as LLM_MODE names it.
    mode: str
    # How calls are paid for, for the usage log: "api" (dollars) or "plan" (plan limits).
    billed: str
    # Whether answers can run code in Anthropic's sandbox.
    code_execution: bool

    async def parse(
        self,
        *,
        tools: list[Tool] | None = None,
        max_rounds: int = 1,
        on_round: Callable[[Round], None] | None = None,
        on_event: Callable[[Event], None] | None = None,
        **request: Any,
    ) -> Any:
        """
        A structured answer: `request` is a Messages API request with `output_format` (a
        pydantic model). With tools, the model may call them first, for up to `max_rounds`
        calls. Returns the last response: `parsed_output`, `stop_reason`, `usage`, `model`.
        `on_round` hears about each call when there are tools (callers log the returned
        response themselves otherwise); `on_event` gets what tools show.
        """
        ...

    def converse(
        self,
        *,
        model: str,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        effort: str,
        tools: list[Tool],
        max_rounds: int,
        thinking: dict[str, Any],
        on_round: Callable[[Round], None] | None = None,
        plots: Path | None = None,
        outputs: dict[str, Any] | None = None,
    ) -> AsyncIterator[Event]:
        """
        Stream an answer as events, running the tools the model calls for up to `max_rounds`
        calls (the last may not call any). Code it runs comes as a "Running code" step and
        {"type": "code"} events; plots are kept in `plots` and put in the text, and JSON files
        it saves go in `outputs` by name.
        """
        ...


def partial_json(text: str) -> dict[str, Any] | None:
    """The input of a tool call so far, from the JSON that has arrived."""
    try:
        import jiter

        value = jiter.from_json(text.encode(), partial_mode="trailing-strings")
    except Exception:
        return None
    return value if isinstance(value, dict) else None


class Cards:
    """
    Placeholder cards for tool calls being written, by stream block: {"type": "pending", "card":
    "quiz"} as a call starts, then again with its "title" once the title is written in full
    (the next field has begun, or the call is done). Titles come first in the tools' inputs, so
    they arrive while the rest is still being written.
    """

    def __init__(self) -> None:
        # The calls being written: their tool, JSON so far, and whether the title went out.
        self.calls: dict[Any, list[Any]] = {}

    def start(self, key: Any, tool: Tool | None) -> list[Event]:
        if not tool or not tool.card:
            return []
        self.calls[key] = [tool, "", False]
        return [{"type": "pending", "card": tool.card}]

    def delta(self, key: Any, partial: str) -> list[Event]:
        call = self.calls.get(key)
        if not call or call[2]:
            return []
        call[1] += partial
        raw = partial_json(call[1]) or {}
        if not set(raw) - {"title"}:
            return []
        # The next field has begun: the title is whole, or there is none to wait for.
        call[2] = True
        return self.titled(call, raw)

    def stop(self, key: Any) -> list[Event]:
        call = self.calls.pop(key, None)
        if not call or call[2]:
            return []
        return self.titled(call, partial_json(call[1]) or {})

    @staticmethod
    def titled(call: list[Any], raw: dict[str, Any]) -> list[Event]:
        call[2] = True
        title = raw.get("title")
        if not isinstance(title, str) or not title.strip():
            return []
        return [{"type": "pending", "card": call[0].card, "title": title.strip()}]
