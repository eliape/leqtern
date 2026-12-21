"""
The Claude API with an API key (LLM_MODE=api, the default): prompt caching as each request
asks, adaptive thinking with summaries, server-side fallbacks on refusals, and code runs in
Anthropic's sandbox.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing, contextmanager
from pathlib import Path
from typing import Any

import anthropic
import pydantic

from ..sandbox import (
    CODE_CALLS,
    CODE_RESULTS,
    CODE_STEP,
    CODE_TOOL,
    code_of,
    fetch_plots,
    plot_markdown,
    result_of,
)
from .base import (
    Cards,
    Event,
    LLMAuthError,
    LLMBadRequest,
    LLMError,
    LLMRateLimit,
    LLMUnavailable,
    Round,
    Tool,
    ToolReply,
)

DECLINED = "\n\n(The model declined to answer this.)"
CUT_OFF = "\n\n(The answer was cut off because it got too long.)"
# The key Cards keeps the call being written under.
WRITING = "writing"
# The 5.6 models can end structured output with this stop reason when it doesn't match the
# schema (the SDK may then fail to parse it). Sending the same request again can succeed.
SCHEMA_FAILED = "schema_enforcement_failed"
MISSHAPEN = "The answer didn't come back in the expected shape. Try again."


def translated(error: anthropic.APIError) -> LLMError:
    """The API's error as one the rest of the app understands, in words for the reader."""
    if isinstance(error, anthropic.AuthenticationError):
        return LLMAuthError("The API key in backend/.env was not accepted.")
    if isinstance(error, anthropic.RateLimitError):
        return LLMRateLimit("Too many requests right now. Try again in a moment.")
    if isinstance(error, anthropic.BadRequestError):
        return LLMBadRequest(f"The request was rejected: {error.message}")
    if isinstance(error, anthropic.APIStatusError):
        return LLMUnavailable(
            f"The model service returned an error ({error.status_code}). Try again."
        )
    if isinstance(error, anthropic.APIConnectionError):
        return LLMUnavailable("Could not reach the model service. Check your internet connection.")
    return LLMError("Something went wrong while answering.")


@contextmanager
def api_errors():
    try:
        yield
    except anthropic.APIError as error:
        raise translated(error) from error


async def parse_checked(endpoint: Any, /, **request: Any) -> Any:
    """messages.parse, sent once more if the output didn't match the schema."""
    for attempt in range(2):
        try:
            response = await endpoint.parse(**request)
        except pydantic.ValidationError:
            if attempt:
                raise LLMError(MISSHAPEN) from None
            continue
        if response.stop_reason != SCHEMA_FAILED:
            return response
    raise LLMError(MISSHAPEN)


def replayable(content: list[Any]) -> list[Any]:
    """
    A response's blocks to send back after a lookup, unchanged (thinking blocks must be), but
    without the parsed output the SDK adds to text blocks, which is not part of the API's shape.
    """
    return [
        b.model_dump(exclude={"parsed_output"}, exclude_none=True)
        if hasattr(b, "model_dump")
        else b
        for b in content
    ]


async def run_tool(
    tools: dict[str, Tool], block: Any, show: Callable[[Event], None] | None = None
) -> AsyncIterator[Event | dict[str, Any]]:
    """
    Run one tool_use block: yields the events it shows, and lastly its tool_result (with a
    "shown" key the caller removes).
    """
    tool = tools.get(block.name)
    reply = ToolReply(f"No tool called {block.name}.", is_error=True)
    if tool:
        async for item in tool.run(block.input if isinstance(block.input, dict) else {}):
            if isinstance(item, ToolReply):
                reply = item
            else:
                yield item
    result: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": block.id,
        "content": reply.content,
    }
    if reply.is_error:
        result["is_error"] = True
    yield {**result, "shown": reply.shown}


def round_first(first_text: float | None, before: float | None) -> float | None:
    """The time to the first text, if it arrived in this round."""
    return round(first_text, 2) if first_text is not None and before is None else None


def finished(results: list[dict[str, Any]]) -> bool:
    """Whether every call of a round only showed something, without errors."""
    return all(r["shown"] for r in results) and not any(r.get("is_error") for r in results)


class ApiLLM:
    mode = "api"
    billed = "api"

    def __init__(self, client: Any, code_execution: bool = True) -> None:
        self.client = client
        # Whether answers get Anthropic's code execution tool (CODE_EXECUTION in backend/.env).
        self.code_execution = code_execution

    async def parse(
        self,
        *,
        tools: list[Tool] | None = None,
        max_rounds: int = 1,
        on_round: Callable[[Round], None] | None = None,
        on_event: Callable[[Event], None] | None = None,
        **request: Any,
    ) -> Any:
        with api_errors():
            messages = self.client.beta.messages if "betas" in request else self.client.messages
            if not tools:
                return await parse_checked(messages, **request)
            by_name = {t.name: t for t in tools}
            conversation: list[Any] = list(request.pop("messages"))
            response: Any = None
            for n in range(max_rounds):
                began = time.monotonic()
                response = await parse_checked(
                    messages,
                    **request,
                    messages=conversation,
                    tools=[t.spec for t in tools],
                    tool_choice={"type": "none" if n == max_rounds - 1 else "auto"},
                )
                tool_uses = [b for b in response.content if b.type == "tool_use"]
                if on_round:
                    on_round(
                        Round(response, time.monotonic() - began, n, [b.name for b in tool_uses])
                    )
                if not tool_uses or response.stop_reason in ("refusal", "max_tokens"):
                    return response
                results = []
                for block in tool_uses:
                    async for item in run_tool(by_name, block):
                        if item.get("type") == "tool_result":
                            item.pop("shown")
                            results.append(item)
                        elif on_event:
                            on_event(item)
                conversation.append({"role": "assistant", "content": replayable(response.content)})
                conversation.append({"role": "user", "content": results})
            return response

    async def converse(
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
        events = self._converse(
            model, system, messages, effort, tools, max_rounds, thinking, on_round, plots, outputs
        )
        with api_errors():
            async with aclosing(events):
                async for event in events:
                    yield event

    async def _converse(
        self,
        model: str,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        effort: str,
        tools: list[Tool],
        max_rounds: int,
        thinking: dict[str, Any],
        on_round: Callable[[Round], None] | None,
        plots: Path | None,
        outputs: dict[str, Any] | None = None,
    ) -> AsyncIterator[Event]:
        client = self.client
        by_name = {t.name: t for t in tools}
        specs = [*(t.spec for t in tools), *([CODE_TOOL] if self.code_execution else [])]
        began = time.monotonic()
        first_text: float | None = None
        # The sandbox the code runs in, kept for the rest of the answer once the model has used it.
        container: str | None = None
        # Whether the newest step is a code run, so that runs in a row share one step.
        in_run = False
        # The tool whose call is being written and has shown nothing yet, while it has a preview.
        previewing: Tool | None = None
        # Placeholder cards for the call being written (see Cards).
        cards = Cards()

        for n in range(max_rounds):
            last_round = n == max_rounds - 1
            options: dict[str, Any] = {
                "tools": specs,
                "tool_choice": {"type": "none" if last_round else "auto"},
            }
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
                thinking=thinking,  # type: ignore[arg-type]
                output_config={"effort": effort},
                # If a safety check declines the request, the API retries it on a suitable model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **options,
            ) as stream:
                try:
                    async for event in stream:
                        block = getattr(event, "content_block", None)
                        kind = getattr(block, "type", None)
                        name = getattr(block, "name", None)
                        if event.type == "text":
                            if first_text is None:
                                first_text = time.monotonic() - began
                            in_run = False
                            yield {"type": "text", "text": event.text}
                        elif event.type == "thinking" and event.thinking:
                            yield {"type": "thinking", "text": event.thinking}
                        elif kind == "server_tool_use" and name in CODE_CALLS:
                            if event.type == "content_block_start" and not in_run:
                                in_run = True
                                yield {"type": "step", "text": CODE_STEP}
                            elif event.type == "content_block_stop":
                                code = code_of(block)
                                if code:
                                    yield {"type": "code", "code": code}
                        elif event.type == "content_block_stop" and kind in CODE_RESULTS:
                            output, files = result_of(block)
                            if output:
                                yield {"type": "code", "output": output}
                            if files and (plots or outputs is not None):
                                for image_id in await fetch_plots(client, files, plots, outputs):
                                    in_run = False
                                    yield {"type": "text", "text": plot_markdown(image_id)}
                        elif kind == "tool_use" and name in by_name:
                            tool = by_name[name]
                            if event.type == "content_block_start":
                                previewing = tool if tool.preview else None
                                shown = tool.preview(None, False) if tool.preview else None
                                if shown:
                                    in_run = False
                                    previewing = None
                                    yield shown
                                for card in cards.start(WRITING, tool):
                                    in_run = False
                                    yield card
                            elif event.type == "content_block_stop":
                                if previewing is tool:
                                    previewing = None
                                    raw = getattr(block, "input", None)
                                    shown = tool.preview(raw if isinstance(raw, dict) else {}, True)  # type: ignore[misc]
                                    if shown:
                                        in_run = False
                                        yield shown
                                for card in cards.stop(WRITING):
                                    yield card
                        elif event.type == "input_json":
                            # One call is written at a time, so its pieces need no block index.
                            for card in cards.delta(WRITING, getattr(event, "partial_json", "")):
                                in_run = False
                                yield card
                            snapshot = getattr(event, "snapshot", None)
                            if previewing and isinstance(snapshot, dict):
                                shown = previewing.preview(snapshot, False)  # type: ignore[misc]
                                if shown:
                                    in_run = False
                                    previewing = None
                                    yield shown
                except (asyncio.CancelledError, GeneratorExit):
                    # The reader stopped the answer: leaving the stream closes it, so the model
                    # stops writing. Log what the call cost so far (output is only counted at
                    # the end).
                    if on_round:
                        try:
                            snapshot = stream.current_message_snapshot
                        except Exception:
                            snapshot = None  # Stopped before the model began: nothing to log.
                        if snapshot is not None:
                            seconds = time.monotonic() - call_began
                            on_round(
                                Round(
                                    snapshot,
                                    seconds,
                                    n,
                                    stopped=True,
                                    first_text=round_first(first_text, text_before),
                                )
                            )
                    raise
                final = await stream.get_final_message()
            sandbox = getattr(final, "container", None)
            if sandbox:
                container = sandbox.id
            tool_uses = [b for b in final.content if b.type == "tool_use"]
            if on_round:
                on_round(
                    Round(
                        final,
                        time.monotonic() - call_began,
                        n,
                        tools=[b.name for b in tool_uses],
                        first_text=round_first(first_text, text_before),
                    )
                )

            if final.stop_reason == "refusal":
                yield {"type": "text", "text": DECLINED}
                break
            if final.stop_reason == "max_tokens":
                yield {"type": "text", "text": CUT_OFF}
                break
            if final.stop_reason == "pause_turn":
                # The sandbox's turn ran long: send it back as it is and the API carries on.
                messages.append({"role": "assistant", "content": final.content})
                continue
            if not tool_uses:
                break

            results = []
            for block in tool_uses:
                async for item in run_tool(by_name, block):
                    if item.get("type") == "tool_result":
                        results.append(item)
                    else:
                        in_run = False
                        yield item
            if finished(results):
                # Hints end the answer: another round would only cost a closing line.
                break
            for r in results:
                r.pop("shown")
            messages.append({"role": "assistant", "content": final.content})
            messages.append({"role": "user", "content": results})
