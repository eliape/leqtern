"""
Stand-ins for the Anthropic client that return scripted responses. Each is also the backend's
API mode wrapped around itself (an ApiLLM), so it can be passed wherever an LLM goes.
"""

import json
from types import SimpleNamespace
from typing import Any

from leqtern.llm.api import ApiLLM


class FakeLLM(ApiLLM):
    def __init__(self) -> None:
        super().__init__(self)


def usage(input: int = 100, output: int = 20, cache_read: int = 0, cache_write: int = 0):
    return SimpleNamespace(
        input_tokens=input,
        output_tokens=output,
        cache_read_input_tokens=cache_read,
        cache_creation_input_tokens=cache_write,
    )


def text(value: str):
    return SimpleNamespace(type="text", text=value)


def thinking(value: str):
    return SimpleNamespace(type="thinking", thinking=value, signature="sig")


def tool_use(id: str, name: str, input: dict[str, Any]):
    return SimpleNamespace(type="tool_use", id=id, name=name, input=input)


class FakeStream:
    def __init__(self, content: list, stop_reason: str) -> None:
        self.content = content
        self.stop_reason = stop_reason

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    def __aiter__(self):
        async def events():
            for block in self.content:
                if block.type == "text":
                    yield SimpleNamespace(type="text", text=block.text)
                elif block.type == "thinking":
                    yield SimpleNamespace(type="thinking", thinking=block.thinking)
                elif block.type == "tool_use":
                    yield SimpleNamespace(type="content_block_start", content_block=block)
                    yield SimpleNamespace(
                        type="input_json",
                        partial_json=json.dumps(block.input),
                        snapshot=block.input,
                    )
                    yield SimpleNamespace(type="content_block_stop", content_block=block)
                else:  # Code the model runs, and what came of it.
                    yield SimpleNamespace(type="content_block_start", content_block=block)
                    yield SimpleNamespace(type="content_block_stop", content_block=block)

        return events()

    @property
    def current_message_snapshot(self):
        return SimpleNamespace(content=self.content, stop_reason=None, usage=usage(output=1))

    async def get_final_message(self):
        return SimpleNamespace(
            content=self.content,
            stop_reason=self.stop_reason,
            usage=usage(),
            container=SimpleNamespace(id="container_1") if self.ran_code else None,
        )

    @property
    def ran_code(self) -> bool:
        return any(b.type == "server_tool_use" for b in self.content)


def server_tool_use(id: str, name: str, input: dict[str, Any]):
    return SimpleNamespace(type="server_tool_use", id=id, name=name, input=input)


def code_result(id: str, stdout: str = "", stderr: str = "", code: int = 0, files=()):
    return SimpleNamespace(
        type="bash_code_execution_tool_result",
        tool_use_id=id,
        content=SimpleNamespace(
            type="bash_code_execution_result",
            stdout=stdout,
            stderr=stderr,
            return_code=code,
            content=[SimpleNamespace(type="bash_code_execution_output", file_id=f) for f in files],
        ),
    )


class FakeFiles:
    """The Files API, holding what code runs saved: file id -> (mime type, bytes)."""

    def __init__(self, files: dict[str, tuple]) -> None:
        self.files = dict(files)
        self.deleted: list[str] = []

    async def retrieve_metadata(self, file_id: str):
        kind, data, *name = self.files[file_id]
        return SimpleNamespace(
            id=file_id, mime_type=kind, filename=name[0] if name else "", size_bytes=len(data)
        )

    async def download(self, file_id: str):
        data = self.files[file_id][1]

        async def read():
            return data

        return SimpleNamespace(read=read)

    async def delete(self, file_id: str):
        self.deleted.append(file_id)


class FakeAnswerClient(FakeLLM):
    """Each call to beta.messages.stream returns the next scripted turn."""

    def __init__(self, turns: list[tuple[list, str]]) -> None:
        super().__init__()
        self.turns = list(turns)
        self.requests: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))
        self.files = FakeFiles({})

    def _stream(self, **kwargs):
        # Copy the messages: the caller keeps appending to the same list.
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        content, stop = self.turns.pop(0)
        return FakeStream(content, stop)


class FakeIndexClient(FakeLLM):
    """messages.parse returns what `respond(kwargs)` gives as the parsed output."""

    def __init__(self, respond) -> None:
        super().__init__()
        self.respond = respond
        self.requests: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        self.requests.append(kwargs)
        return SimpleNamespace(
            parsed_output=self.respond(kwargs), usage=usage(), stop_reason="end_turn"
        )
