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
