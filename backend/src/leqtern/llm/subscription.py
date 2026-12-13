"""
Claude through Claude Code, signed in with your own Claude plan (LLM_MODE=subscription), using
the Claude Agent SDK. Calls count against the plan's usage limits instead of costing API credit.

Setup, once: `cd backend && uv sync --extra embeddings --extra subscription`, then sign in to
Claude Code with your plan (`claude`, then /login). This is for your own use on your own
computer: Anthropic does not allow an app to sign other people in with their plans.

What it does differently from API mode:
- No code runs: Anthropic's sandbox is an API feature. The model is told it has no code tool.
- No cache control: Claude Code caches prompts its own way; our cache marks are dropped.
- No server-side fallback when a safety check declines a request.
- Earlier turns of a discussion go as one transcript at the start of the newest question.
- Each call starts a Claude Code process, which adds a second or two.
- The usage log marks calls billed "plan"; their cost is what they would cost on the API.
- `max_tokens` is left to Claude Code.
"""

import asyncio
import contextlib
import json
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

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
    partial_json,
)

SERVER = "leqtern"
PREFIX = f"mcp__{SERVER}__"

DECLINED = "\n\n(The model declined to answer this.)"
CUT_OFF = "\n\n(The answer was cut off because it got too long.)"
NOT_SIGNED_IN = (
    "Claude Code is not signed in to your Claude plan. Run `claude` in a terminal and use "
    "/login, then try again."
)
NOT_INSTALLED = (
    "LLM_MODE=subscription needs the Claude Agent SDK: run "
    "`cd backend && uv sync --extra embeddings --extra subscription`."
)
# Tool results can carry page images, far over the SDK's default 1 MB per message.
MAX_BUFFER = 64 * 1024 * 1024


def sdk() -> Any:
    try:
        import claude_agent_sdk
    except ImportError as error:
        raise LLMUnavailable(NOT_INSTALLED) from error
    return claude_agent_sdk


def namespace(value: Any) -> Any:
    """A dict from the SDK as attributes, like the API's response objects."""
    if isinstance(value, dict):
        return SimpleNamespace(**{k: namespace(v) for k, v in value.items()})
    return value


def response(usage: dict[str, Any] | None, model: str | None, stop_reason: str | None) -> Any:
    """A call as the usage log reads API responses (see usage.call_from_response)."""
    usage = usage or {}
    return SimpleNamespace(
        usage=namespace(
            {
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "cache_creation_input_tokens": usage.get("cache_creation_input_tokens", 0),
                "cache_read_input_tokens": usage.get("cache_read_input_tokens", 0),
                "cache_creation": usage.get("cache_creation") or {},
            }
        ),
        model=model,
        stop_reason=stop_reason,
        billed="plan",
    )


def plain(block: dict[str, Any]) -> dict[str, Any]:
    """A content block without our cache marks, which Claude Code decides for itself."""
    return {k: v for k, v in block.items() if k != "cache_control"}


def blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [plain(b) for b in content if isinstance(b, dict)]


def text_of(content: Any) -> str:
    """The text of a message's content, with a note where it had images."""
    parts = []
    for b in blocks(content):
        if b.get("type") == "text":
            parts.append(b["text"])
        elif b.get("type") == "image":
            parts.append("[an image]")
        elif b.get("type") == "tool_result":
            parts.append(text_of(b.get("content") or ""))
    return "\n\n".join(p for p in parts if p)


def prompt_blocks(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    The conversation as one user message: earlier turns as a transcript, then the newest
    question's own blocks (with its images). Claude Code takes only user messages as input.
    """
    *earlier, newest = messages
    out: list[dict[str, Any]] = []
    if earlier:
        names = {"user": "Reader", "assistant": "You"}
        turns = [f"{names.get(m['role'], m['role'])}: {text_of(m['content'])}" for m in earlier]
        transcript = "\n\n".join(turns)
        out.append(
            {
                "type": "text",
                "text": f"<earlier_conversation>\n{transcript}\n</earlier_conversation>",
            }
        )
    return out + blocks(newest["content"])


def system_text(system: Any) -> str:
    if not system:
        return ""
    if isinstance(system, str):
        return system
    return "\n\n".join(b["text"] for b in system if b.get("type") == "text")


def mcp_content(content: str | list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A tool's reply as MCP content: text, and images as data with a MIME type."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    out = []
    for b in content:
        if b.get("type") == "image" and b.get("source", {}).get("type") == "base64":
            source = b["source"]
            out.append({"type": "image", "data": source["data"], "mimeType": source["media_type"]})
        elif b.get("type") == "text":
            out.append({"type": "text", "text": b["text"]})
    return out


def failed(error: str | None, detail: str = "") -> LLMError:
    """An error Claude Code reported, in words for the reader."""
    if error == "authentication_failed":
        return LLMAuthError(NOT_SIGNED_IN)
    if error in ("rate_limit", "billing_error"):
        return LLMRateLimit("Your Claude plan's usage limit is reached for now. Try again later.")
    if error == "invalid_request":
        return LLMBadRequest(f"The request was rejected: {detail}".rstrip(": "))
    return LLMUnavailable(f"Claude Code returned an error. {detail}".strip())


class Session:
    """
    One Claude Code run: the prompt, our tools as an in-process MCP server, and a queue the
    run's messages and the tools' events both arrive on, in the order they happen.
    """

    def __init__(
        self,
        *,
        model: str,
        system: Any,
        messages: list[dict[str, Any]],
        effort: str | None,
        tools: list[Tool],
        max_rounds: int,
        thinking: dict[str, Any] | None = None,
        output_format: Any = None,
        partial: bool = False,
    ) -> None:
        self.sdk = sdk()
        self.model = model
        self.messages = messages
        self.tools = tools
        self.queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        # What the tool calls since the last results came back gave the model.
        self.replies: list[ToolReply] = []
        self.folder = tempfile.TemporaryDirectory(prefix="leqtern-claude-")
        prompt_file = Path(self.folder.name) / "system.md"
        prompt_file.write_text(system_text(system))
        servers = {}
        if tools:
            servers[SERVER] = self.sdk.create_sdk_mcp_server(
                SERVER, tools=[self.mcp_tool(t) for t in tools]
            )
        options: dict[str, Any] = {
            "model": model,
            # Our own prompt, not Claude Code's, from a file: it can be long.
            "system_prompt": {"type": "file", "path": str(prompt_file)},
            # None of Claude Code's own tools (files, shell, web): only ours.
            "tools": [],
            "mcp_servers": servers,
            "strict_mcp_config": True,
            "allowed_tools": [PREFIX + t.name for t in tools],
            # No settings, CLAUDE.md or plugins from this computer.
            "setting_sources": [],
            "cwd": self.folder.name,
            # Never an API key from the environment: calls go to the plan.
            "env": {"ANTHROPIC_API_KEY": ""},
            "max_turns": max_rounds,
            "include_partial_messages": partial,
            "max_buffer_size": MAX_BUFFER,
        }
        if effort:
            options["effort"] = effort
        if thinking:
            options["thinking"] = thinking
        if output_format is not None:
            options["output_format"] = {
                "type": "json_schema",
                "schema": output_format.model_json_schema(),
            }
        self.options = self.sdk.ClaudeAgentOptions(**options)
        self.task: asyncio.Task | None = None

    def mcp_tool(self, tool: Tool) -> Any:
        async def handler(args: dict[str, Any]) -> dict[str, Any]:
            reply = ToolReply("The tool gave no result.", is_error=True)
            async for item in tool.run(args):
                if isinstance(item, ToolReply):
                    reply = item
                else:
                    await self.queue.put(("event", item))
            self.replies.append(reply)
            return {"content": mcp_content(reply.content), "is_error": reply.is_error}

        spec = tool.spec
        return self.sdk.tool(spec["name"], spec.get("description", ""), spec["input_schema"])(
            handler
        )

    async def prompt(self) -> AsyncIterator[dict[str, Any]]:
        yield {
            "type": "user",
            "message": {"role": "user", "content": prompt_blocks(self.messages)},
            "parent_tool_use_id": None,
        }

    async def pump(self) -> None:
        try:
            async for message in self.sdk.query(prompt=self.prompt(), options=self.options):
                await self.queue.put(("message", message))
        except asyncio.CancelledError:
            raise
        except self.sdk.CLINotFoundError:
            await self.queue.put(("error", LLMUnavailable(NOT_INSTALLED)))
        except Exception as error:
            await self.queue.put(("error", error))
        await self.queue.put(("end", None))

    async def items(self) -> AsyncIterator[tuple[str, Any]]:
        """("message", an SDK message) and ("event", a tool's event), until the run ends."""
        self.task = asyncio.create_task(self.pump())
        try:
            while True:
                kind, item = await self.queue.get()
                if kind == "end":
                    return
                if kind == "error":
                    if isinstance(item, LLMError):
                        raise item
                    raise LLMUnavailable(f"Claude Code failed: {item}") from item
                yield kind, item
        finally:
            await self.close()

    async def close(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            with contextlib.suppress(BaseException):
                await self.task
        self.folder.cleanup()


class Rounds:
    """Each API call of a run, logged once its last message has arrived."""

    def __init__(self, on_round: Callable[[Round], None] | None) -> None:
        self.on_round = on_round
        self.n = 0
        self.id: str | None = None
        self.message: Any = None
        self.tools: list[str] = []
        self.began = time.monotonic()
        self.first_text: float | None = None
        # The answer's first text, when it has streamed in but its message has not arrived.
        self.text_at: float | None = None

    def add(self, message: Any) -> None:
        if message.message_id != self.id:
            self.finish()
            self.id = message.message_id
        if self.text_at is not None:
            self.first_text, self.text_at = self.text_at, None
        self.message = message
        self.tools += [b.name.removeprefix(PREFIX) for b in message.content if hasattr(b, "input")]

    def finish(self, stopped: bool = False) -> None:
        if self.message is None:
            return
        m = self.message
        if self.on_round:
            self.on_round(
                Round(
                    response(m.usage, m.model, None if stopped else m.stop_reason),
                    time.monotonic() - self.began,
                    self.n,
                    tools=self.tools,
                    stopped=stopped,
                    first_text=round(self.first_text, 2) if self.first_text is not None else None,
                )
            )
        self.n += 1
        self.message = None
        self.tools = []
        self.began = time.monotonic()
        self.first_text = None


def check(message: Any) -> None:
    """Raise what went wrong, from a message that reports an error."""
    error = getattr(message, "error", None)
    if error:
        raise failed(error)
    if type(message).__name__ == "ResultMessage" and message.is_error:
        detail = "; ".join(message.errors or []) or (message.result or "")
        status = getattr(message, "api_error_status", None)
        if status == 401:
            raise failed("authentication_failed")
        if status == 429:
            raise failed("rate_limit")
        if message.subtype == "error_max_turns":
            return
        raise failed(None, detail)


class SubscriptionLLM:
    mode = "subscription"
    billed = "plan"
    code_execution = False

    async def parse(
        self,
        *,
        tools: list[Tool] | None = None,
        max_rounds: int = 1,
        on_round: Callable[[Round], None] | None = None,
        on_event: Callable[[Event], None] | None = None,
        **request: Any,
    ) -> Any:
        model_type = request["output_format"]
        session = Session(
            model=request["model"],
            system=request.get("system"),
            messages=request["messages"],
            effort=(request.get("output_config") or {}).get("effort"),
            tools=tools or [],
            # Structured output takes a call of its own after any lookups.
            max_rounds=max_rounds + 1,
            output_format=model_type,
        )
        rounds = Rounds(on_round if tools else None)
        result: Any = None
        last: Any = None
        items = session.items()
        async with aclosing(items):
            async for kind, item in items:
                if kind == "event":
                    if on_event:
                        on_event(item)
                    continue
                check(item)
                name = type(item).__name__
                if name == "AssistantMessage":
                    rounds.add(item)
                    last = item
                elif name == "ResultMessage":
                    result = item
        rounds.finish()
        parsed = None
        structured = getattr(result, "structured_output", None)
        if structured is not None:
            try:
                parsed = model_type.model_validate(structured)
            except ValueError:
                parsed = None
        stop = getattr(last, "stop_reason", None) or getattr(result, "stop_reason", None)
        out = response(
            getattr(result, "usage", None) or getattr(last, "usage", None),
            getattr(last, "model", None),
            stop,
        )
        out.parsed_output = parsed
        out.content = []
        return out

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
        system = [
            *system,
            {
                "type": "text",
                "text": "In this session you have no code execution tool: work maths out "
                "by hand, and draw plots only with show_visual, writing its data out.",
            },
        ]
        session = Session(
            model=model,
            system=system,
            messages=messages,
            effort=effort,
            tools=tools,
            max_rounds=max_rounds,
            thinking=thinking,
            partial=True,
        )
        by_name = {t.name: t for t in tools}
        rounds = Rounds(on_round)
        began = time.monotonic()
        first_text: float | None = None
        # Tool calls being written, by block index: the tool, its JSON so far, and whether it
        # still has a preview to show.
        writing: dict[int, list[Any]] = {}
        cards = Cards()
        done = False
        items = session.items()
        try:
            async with aclosing(items):
                async for kind, item in items:
                    if kind == "event":
                        yield item
                        continue
                    check(item)
                    name = type(item).__name__
                    if name == "StreamEvent" and item.parent_tool_use_id is None:
                        for event in self.stream_event(item.event, by_name, writing, cards):
                            if event["type"] == "text" and first_text is None:
                                # Logged on the round it arrived in.
                                first_text = rounds.text_at = time.monotonic() - began
                            yield event
                    elif name == "AssistantMessage" and item.parent_tool_use_id is None:
                        rounds.add(item)
                        if item.stop_reason == "refusal":
                            yield {"type": "text", "text": DECLINED}
                        elif item.stop_reason == "max_tokens":
                            yield {"type": "text", "text": CUT_OFF}
                    elif name == "UserMessage" and self.replies_done(session):
                        # Hints end the answer: another round would only cost a closing line.
                        break
            done = True
        finally:
            rounds.finish(stopped=not done)

    @staticmethod
    def replies_done(session: Session) -> bool:
        """After tool results go back: whether every call only showed something, cleanly."""
        replies, session.replies = session.replies, []
        return bool(replies) and all(r.shown and not r.is_error for r in replies)

    @staticmethod
    def stream_event(
        event: dict[str, Any],
        tools: dict[str, Tool],
        writing: dict[int, list[Any]],
        cards: Cards | None = None,
    ) -> list[Event]:
        """What to show for one raw API stream event of the answer."""
        kind = event.get("type")
        index = event.get("index", 0)
        cards = cards or Cards()
        if kind == "content_block_start":
            block = event.get("content_block") or {}
            tool = tools.get(str(block.get("name", "")).removeprefix(PREFIX))
            if block.get("type") != "tool_use" or not tool:
                return []
            shown = []
            if tool.preview:
                step = tool.preview(None, False)
                if step:
                    shown.append(step)
                else:
                    writing[index] = [tool, ""]
            return shown + cards.start(index, tool)
        if kind == "content_block_delta":
            delta = event.get("delta") or {}
            if delta.get("type") == "text_delta" and delta.get("text"):
                return [{"type": "text", "text": delta["text"]}]
            if delta.get("type") == "thinking_delta" and delta.get("thinking"):
                return [{"type": "thinking", "text": delta["thinking"]}]
            if delta.get("type") != "input_json_delta":
                return []
            shown = cards.delta(index, delta.get("partial_json", ""))
            if index in writing:
                tool, so_far = writing[index]
                so_far += delta.get("partial_json", "")
                writing[index][1] = so_far
                raw = partial_json(so_far)
                step = tool.preview(raw, False) if raw is not None else None
                if step:
                    del writing[index]
                    shown.insert(0, step)
            return shown
        if kind == "content_block_stop":
            shown = []
            if index in writing:
                tool, so_far = writing.pop(index)
                try:
                    raw = json.loads(so_far) if so_far else {}
                except ValueError:
                    raw = partial_json(so_far) or {}
                step = tool.preview(raw, True)
                if step:
                    shown.append(step)
            return shown + cards.stop(index)
        return []
