"""LLM_MODE=subscription, against a stand-in for the Claude Agent SDK that plays a script."""

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from leqtern.config import Settings
from leqtern.llm import LLMAuthError, Round, Tool, ToolReply, make_llm
from leqtern.llm import subscription as sub
from leqtern.llm.api import ApiLLM
from leqtern.llm.subscription import SubscriptionLLM
from leqtern.usage import call_from_response

# The SDK's message types, as far as the provider reads them (it goes by class name).


class StreamEvent(SimpleNamespace):
    def __init__(self, event: dict[str, Any]) -> None:
        super().__init__(event=event, parent_tool_use_id=None)


class AssistantMessage(SimpleNamespace):
    def __init__(self, id: str, content: list, stop_reason: str | None = None) -> None:
        super().__init__(
            message_id=id,
            content=content,
            stop_reason=stop_reason,
            model="claude-opus-5-5",
            usage={"input_tokens": 50, "output_tokens": 10, "cache_read_input_tokens": 400},
            parent_tool_use_id=None,
            error=None,
        )


class UserMessage(SimpleNamespace):
    pass


class ResultMessage(SimpleNamespace):
    def __init__(self, structured_output: Any = None, **extra: Any) -> None:
        super().__init__(
            subtype="success",
            is_error=False,
            errors=None,
            result="",
            stop_reason="end_turn",
            usage={"input_tokens": 70, "output_tokens": 15},
            structured_output=structured_output,
            **extra,
        )


def text(value: str, index: int = 0) -> StreamEvent:
    return StreamEvent(
        {
            "type": "content_block_delta",
            "index": index,
            "delta": {"type": "text_delta", "text": value},
        }
    )


def tool_start(name: str, index: int = 1) -> StreamEvent:
    block = {"type": "tool_use", "name": sub.PREFIX + name}
    return StreamEvent({"type": "content_block_start", "index": index, "content_block": block})


def tool_json(partial: str, index: int = 1) -> StreamEvent:
    delta = {"type": "input_json_delta", "partial_json": partial}
    return StreamEvent({"type": "content_block_delta", "index": index, "delta": delta})


def tool_stop(index: int = 1) -> StreamEvent:
    return StreamEvent({"type": "content_block_stop", "index": index})


def use(name: str, input: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", name=sub.PREFIX + name, input=input)


class FakeSDK:
    """Plays `script`: SDK messages, and ("call", tool, input) to run one of our tools."""

    class CLINotFoundError(Exception):
        pass

    def __init__(self, script: list[Any]) -> None:
        self.script = script
        self.options: dict[str, Any] = {}
        self.prompts: list[dict[str, Any]] = []
        self.played = 0

    def ClaudeAgentOptions(self, **options: Any) -> SimpleNamespace:  # noqa: N802
        self.options = options
        return SimpleNamespace(**options)

    def tool(self, name: str, description: str, schema: dict[str, Any]):
        return lambda handler: SimpleNamespace(name=name, schema=schema, handler=handler)

    def create_sdk_mcp_server(self, name: str, tools: list[Any]) -> dict[str, Any]:
        return {t.name: t for t in tools}

    async def query(self, *, prompt, options):
        async for message in prompt:
            self.prompts.append(message)
        tools = options.mcp_servers.get(sub.SERVER, {})
        for step in self.script:
            self.played += 1
            if isinstance(step, tuple):
                _, name, args = step
                result = await tools[name].handler(args)
                yield UserMessage(content=[result])
            else:
                yield step


@pytest.fixture
def fake_sdk(monkeypatch):
    def install(script: list[Any]) -> FakeSDK:
        fake = FakeSDK(script)
        monkeypatch.setattr(sub, "sdk", lambda: fake)
        return fake

    return install


def search_tool(found: list[dict[str, Any]]) -> Tool:
    async def run(raw: dict[str, Any]):
        found.append(raw)
        yield {"type": "step", "text": f"Searched for {raw['query']}"}
        yield ToolReply(
            [
                {"type": "text", "text": "p. 3"},
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/jpeg", "data": "AAA"},
                },
            ]
        )

    spec = {"name": "search", "description": "Search.", "input_schema": {"type": "object"}}
    return Tool(spec, run)


def quiz_tool() -> Tool:
    async def run(raw: dict[str, Any]):
        yield {"type": "quiz", "quiz": raw}
        yield ToolReply("Shown.", shown=True)

    spec = {"name": "make_quiz", "description": "Quiz.", "input_schema": {"type": "object"}}
    return Tool(spec, run, preview=lambda _raw, _done: {"type": "step", "text": "Writing a quiz"})


def note_tool() -> Tool:
    async def run(raw: dict[str, Any]):
        yield ToolReply("Saved.")

    def preview(raw: dict[str, Any] | None, done: bool):
        if raw is None or not (done or "text" in raw):
            return None
        return {"type": "step", "text": f"Writing {raw.get('name')}"}

    spec = {"name": "edit_note", "description": "Edit.", "input_schema": {"type": "object"}}
    return Tool(spec, run, preview=preview)


async def answer(llm: SubscriptionLLM, tools: list[Tool], rounds: list[Round], **extra: Any):
    messages = extra.pop(
        "messages",
        [
            {"role": "user", "content": [{"type": "text", "text": "What is a limit?"}]},
            {"role": "assistant", "content": [{"type": "text", "text": "A value approached."}]},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "And a derivative?", "cache_control": {"x": 1}}
                ],
            },
        ],
    )
    events = llm.converse(
        model="claude-opus-5-5",
        system=[{"type": "text", "text": "You teach.", "cache_control": {"type": "ephemeral"}}],
        messages=messages,
        effort="low",
        tools=tools,
        max_rounds=8,
        thinking={"type": "adaptive", "display": "summarized"},
        on_round=rounds.append,
    )
    return [e async for e in events]


async def test_an_answer_streams_runs_lookups_and_logs_each_call_on_the_plan(fake_sdk) -> None:
    found: list[dict[str, Any]] = []
    fake = fake_sdk(
        [
            StreamEvent(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "thinking_delta", "thinking": "Look it up."},
                }
            ),
            AssistantMessage("m1", [use("search", {"query": "derivative"})], "tool_use"),
            ("call", "search", {"query": "derivative"}),
            text("A derivative is "),
            text("a rate."),
            AssistantMessage("m2", [SimpleNamespace(type="text", text="...")], "end_turn"),
            ResultMessage(),
        ]
    )
    rounds: list[Round] = []
    events = await answer(SubscriptionLLM(), [search_tool(found)], rounds)

    assert events == [
        {"type": "thinking", "text": "Look it up."},
        {"type": "step", "text": "Searched for derivative"},
        {"type": "text", "text": "A derivative is "},
        {"type": "text", "text": "a rate."},
    ]
    assert found == [{"query": "derivative"}]
    # Only our tools, none of Claude Code's, and nothing from this computer's settings.
    options = fake.options
    assert options["tools"] == []
    assert options["allowed_tools"] == ["mcp__leqtern__search"]
    assert options["setting_sources"] == []
    assert options["effort"] == "low" and options["model"] == "claude-opus-5-5"
    assert options["thinking"] == {"type": "adaptive", "display": "summarized"}
    # The earlier turns go as a transcript, the newest question as itself, without cache marks.
    [prompt] = fake.prompts
    first, newest = prompt["message"]["content"]
    assert (
        "Reader: What is a limit?" in first["text"] and "You: A value approached." in first["text"]
    )
    assert newest == {"type": "text", "text": "And a derivative?"}
    # Two API calls, logged as billed to the plan.
    assert [(r.round_no, r.tools, r.stopped) for r in rounds] == [
        (0, ["search"], False),
        (1, [], False),
    ]
    call = call_from_response("answer", "claude-opus-5-5", rounds[0].response, 1.0)
    assert (call.billed, call.input, call.cache_read) == ("plan", 50, 400)
    assert rounds[1].first_text is not None and rounds[0].first_text is None


async def test_a_shown_quiz_ends_the_answer_and_its_preview_shows_first(fake_sdk) -> None:
    fake = fake_sdk(
        [
            tool_start("make_quiz"),
            AssistantMessage("m1", [use("make_quiz", {"q": 1})], "tool_use"),
            ("call", "make_quiz", {"q": 1}),
            text("Good luck!"),
            ResultMessage(),
        ]
    )
    events = await answer(SubscriptionLLM(), [quiz_tool()], [])
    assert events == [
        {"type": "step", "text": "Writing a quiz"},
        {"type": "quiz", "quiz": {"q": 1}},
    ]
    assert fake.prompts  # The closing line was not shown.


async def test_a_note_edit_is_named_once_its_text_starts(fake_sdk) -> None:
    fake_sdk(
        [
            tool_start("edit_note"),
            tool_json('{"name": "Plan", '),
            tool_json('"text": "# Pl'),
            tool_json('an"}'),
            tool_stop(),
            ResultMessage(),
        ]
    )
    events = await answer(SubscriptionLLM(), [note_tool()], [])
    assert events == [{"type": "step", "text": "Writing Plan"}]


async def test_a_card_shows_while_a_call_is_written_titled_once_the_title_is_whole(
    fake_sdk,
) -> None:
    fake_sdk(
        [
            tool_start("make_quiz"),
            tool_json('{"title": "Deriv'),
            tool_json('atives", "quest'),
            tool_json('ions": []}'),
            tool_stop(),
            ResultMessage(),
        ]
    )
    tool = quiz_tool()
    tool.card = "quiz"
    events = await answer(SubscriptionLLM(), [tool], [])
    assert events == [
        {"type": "step", "text": "Writing a quiz"},
        {"type": "pending", "card": "quiz"},
        {"type": "pending", "card": "quiz", "title": "Derivatives"},
    ]


async def test_a_card_title_comes_at_the_end_when_nothing_follows_it() -> None:
    cards = sub.Cards()
    tool = quiz_tool()
    tool.card = "visual"
    assert cards.start(1, tool) == [{"type": "pending", "card": "visual"}]
    assert cards.delta(1, '{"title": "Bloch sphere"') == []
    assert cards.stop(1) == [{"type": "pending", "card": "visual", "title": "Bloch sphere"}]
    assert cards.start(2, quiz_tool()) == []  # No card for a tool without one.


async def test_a_tool_reply_with_page_images_goes_back_as_mcp_content() -> None:
    content = sub.mcp_content(
        [
            {"type": "text", "text": "p. 3"},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "B"}},
        ]
    )
    assert content == [
        {"type": "text", "text": "p. 3"},
        {"type": "image", "data": "B", "mimeType": "image/png"},
    ]


class Title(BaseModel):
    text: str


async def test_parse_gives_the_structured_output(fake_sdk) -> None:
    fake = fake_sdk(
        [
            AssistantMessage("m1", [SimpleNamespace(type="text", text="")], "end_turn"),
            ResultMessage(structured_output={"text": "Limits"}),
        ]
    )
    response = await SubscriptionLLM().parse(
        model="claude-haiku-5-5",
        max_tokens=200,
        messages=[{"role": "user", "content": "Name it"}],
        output_format=Title,
        output_config={"effort": "low"},
    )
    assert response.parsed_output == Title(text="Limits")
    assert response.billed == "plan"
    assert fake.options["output_format"]["schema"]["properties"]["text"]["type"] == "string"
    assert fake.options["effort"] == "low"
    assert fake.prompts[0]["message"]["content"] == [{"type": "text", "text": "Name it"}]


async def test_a_sign_in_problem_says_how_to_sign_in(fake_sdk) -> None:
    signed_out = AssistantMessage("m1", [], None)
    signed_out.error = "authentication_failed"
    fake_sdk([signed_out])
    with pytest.raises(LLMAuthError, match="/login"):
        await answer(SubscriptionLLM(), [], [])


def test_llm_mode_picks_the_way_in() -> None:
    assert isinstance(make_llm(Settings(anthropic_api_key="k")), ApiLLM)
    # Code execution is off unless CODE_EXECUTION turns it on.
    assert not make_llm(Settings(anthropic_api_key="k")).code_execution  # type: ignore[union-attr]
    on = make_llm(Settings(anthropic_api_key="k", code_execution=True))
    assert on.code_execution  # type: ignore[union-attr]
    assert make_llm(Settings(anthropic_api_key=None)) is None
    chosen = make_llm(Settings(llm_mode="subscription", anthropic_api_key=None))
    assert isinstance(chosen, SubscriptionLLM)


async def test_without_code_execution_the_bot_is_not_told_about_the_sandbox(tmp_path) -> None:
    from fakes import FakeAnswerClient
    from fakes import text as api_text

    from leqtern.ask import AskRequest, Turn, stream_answer
    from leqtern.tools import Toolbox
    from leqtern.visuals import Visuals

    llm = FakeAnswerClient([([api_text("Hi.")], "end_turn")])
    llm.code_execution = False
    request = AskRequest(topic="T", docs=[], messages=[Turn(role="user", text="Plot sin")])
    visuals = Visuals(tmp_path / "visuals")
    toolbox = Toolbox(None, [])  # type: ignore[arg-type]
    [e async for e in stream_answer(llm, request, toolbox, None, visuals=visuals)]
    prompt = llm.requests[0]["system"][0]["text"]
    assert "Running code" not in prompt and "matplotlib" not in prompt
    assert "show_visual" in prompt
    # Nor given the sandbox, or a visual's data from files its code saved.
    tools = llm.requests[0]["tools"]
    assert not any(t.get("type", "").startswith("code_execution") for t in tools)
    [visual] = [t for t in tools if t.get("name") == "show_visual"]
    assert "data_file" not in visual["input_schema"]["properties"]
