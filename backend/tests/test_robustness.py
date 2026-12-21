"""Damaged files and odd data don't take the backend down."""

import json
from pathlib import Path

from leqtern.config import BACKEND_DIR, Settings
from leqtern.deck import Decks
from leqtern.quiz import QuizQuestion, QuizRecord, results_text
from leqtern.register import Registers
from leqtern.usage import UsageLog


def test_a_cut_off_usage_line_is_skipped(tmp_path):
    path = tmp_path / "usage.jsonl"
    good = {
        "kind": "answer",
        "model": "claude-haiku-5-5",
        "input": 10,
        "output": 5,
        "cache_write": 0,
        "cache_read": 0,
        "seconds": 1.0,
        "cost": 0.0,
    }
    path.write_text(json.dumps(good) + "\n" + '{"kind": "ans')
    log = UsageLog(path)
    assert len(log.calls) == 1


def test_a_pick_out_of_range_does_not_break_the_results():
    question = QuizQuestion(question="q", choices=["a", "b", "c", "d"], answer=0, explanation="e")
    quiz = QuizRecord(title="t", questions=[question], picked=[9])
    assert "could not be read" in (results_text(quiz) or "")


def test_data_dir_is_found_from_the_backend_folder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATA_DIR", raising=False)
    assert Settings(_env_file=None).data_dir == BACKEND_DIR / "data"
    assert Settings(_env_file=None, data_dir=Path("/x")).data_dir == Path("/x")


def test_deleting_a_topic_removes_damaged_copies(tmp_path):
    decks, registers = Decks(tmp_path / "decks"), Registers(tmp_path / "registers")
    for folder in (decks.root, registers.root):
        folder.mkdir()
        (folder / "t1.json").write_text("{broken")
    decks.load("t1")
    registers.load("t1")
    assert list(decks.root.glob("t1.unreadable-*")) and list(registers.root.glob("t1.unreadable-*"))
    decks.delete("t1")
    registers.delete("t1")
    assert not list(decks.root.iterdir()) and not list(registers.root.iterdir())


async def test_output_that_misses_the_schema_is_asked_for_once_more():
    import pydantic
    import pytest
    from fakes import FakeIndexClient

    from leqtern.llm.base import LLMError

    class Shaped(pydantic.BaseModel):
        n: int

    stops = iter(["schema_enforcement_failed", "end_turn"])
    client = FakeIndexClient(lambda _: Shaped(n=1))
    plain = client.messages.parse

    async def parse(**kwargs):
        response = await plain(**kwargs)
        response.stop_reason = next(stops)
        return response

    client.messages.parse = parse
    response = await client.parse(model="m", max_tokens=10, messages=[], output_format=Shaped)
    assert response.stop_reason == "end_turn" and len(client.requests) == 2

    async def misshapen(**_):
        Shaped.model_validate_json('{"n": ')

    client.messages.parse = misshapen
    with pytest.raises(LLMError):
        await client.parse(model="m", max_tokens=10, messages=[], output_format=Shaped)
