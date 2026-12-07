from fakes import FakeAnswerClient, FakeFiles, code_result, server_tool_use, text

from leqtern.ask import AskRequest, Turn, stream_answer
from leqtern.library import Library
from leqtern.tools import Toolbox
from leqtern.usage import UsageLog, call_from_response


def question() -> AskRequest:
    return AskRequest(topic="Calc", messages=[Turn(role="user", text="Plot sin x")])


async def test_code_runs_show_as_one_step_with_their_code_output_and_plots(tmp_path) -> None:
    client = FakeAnswerClient(
        [
            (
                [
                    text("Let me draw it."),
                    server_tool_use(
                        "s1",
                        "text_editor_code_execution",
                        {"command": "create", "path": "plot.py", "file_text": "import numpy"},
                    ),
                    server_tool_use("s2", "bash_code_execution", {"command": "python plot.py"}),
                    code_result("s2", stdout="saved\n", files=["f1", "f2"]),
                    text("The plot above shows it."),
                ],
                "end_turn",
            )
        ]
    )
    client.files = FakeFiles({"f1": ("image/png", b"png bytes"), "f2": ("text/csv", b"a,b")})
    images = tmp_path / "images"
    toolbox = Toolbox(Library(tmp_path), [])
    events = [e async for e in stream_answer(client, question(), toolbox, images=images)]

    assert [e["type"] for e in events] == [
        "text",
        "step",
        "code",
        "code",
        "code",
        "text",
        "text",
        "done",
    ]
    assert events[1]["text"] == "Running code"
    assert events[2]["code"] == "# plot.py\nimport numpy"
    assert events[3]["code"] == "python plot.py"
    assert events[4]["output"] == "saved"
    [plot] = list(images.iterdir())
    assert events[5]["text"].strip() == f"![Plot](/api/images/{plot.name})"
    assert plot.read_bytes() == b"png bytes"
    # Only images are kept, but every file is deleted from the Files API.
    assert client.files.deleted == ["f1", "f2"]
    assert client.requests[0]["tools"][-1]["type"] == "code_execution_20260521"


async def test_a_paused_turn_goes_back_in_the_same_sandbox(tmp_path) -> None:
    run = server_tool_use("s1", "bash_code_execution", {"command": "python -c 'print(2)'"})
    client = FakeAnswerClient(
        [
            ([run], "pause_turn"),
            ([code_result("s1", stderr="boom", code=1), text("Done.")], "end_turn"),
        ]
    )
    toolbox = Toolbox(Library(tmp_path), [])
    events = [e async for e in stream_answer(client, question(), toolbox)]

    second = client.requests[1]
    assert second["container"] == "container_1"
    assert second["messages"][-1] == {"role": "assistant", "content": [run]}
    assert {"type": "code", "output": "boom"} in events
    # One step for the run, though it spans two calls.
    assert [e for e in events if e["type"] == "step"] == [{"type": "step", "text": "Running code"}]


async def test_text_between_runs_starts_a_new_code_step(tmp_path) -> None:
    run = server_tool_use("s1", "bash_code_execution", {"command": "ls"})
    again = server_tool_use("s2", "bash_code_execution", {"command": "ls"})
    client = FakeAnswerClient(
        [([run, code_result("s1"), text("So"), again, code_result("s2")], "end_turn")]
    )
    toolbox = Toolbox(Library(tmp_path), [])
    events = [e async for e in stream_answer(client, question(), toolbox)]
    assert [e["text"] for e in events if e["type"] == "step"] == ["Running code", "Running code"]


def test_code_runs_are_logged() -> None:
    from types import SimpleNamespace

    response = SimpleNamespace(
        usage=SimpleNamespace(
            input_tokens=1,
            output_tokens=1,
            server_tool_use=SimpleNamespace(code_execution_requests=2),
        ),
        stop_reason="end_turn",
    )
    call = call_from_response("answer", "claude-opus-5-5", response, 1.0)
    assert call.code_runs == 2
    assert UsageLog(None).record(call).code_runs == 2
