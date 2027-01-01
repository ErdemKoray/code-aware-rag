"""`rag trace` (S31): what it prints, its JSON, and Ctrl+C."""

import json

import pytest
from service_helpers import index_it, make_engine, service_env
from typer.testing import CliRunner

from coderag import cli
from coderag.embed.fake import FakeEmbedder
from coderag.generate.base import GenerationError
from coderag.service.tracing import TraceStream
from coderag.tracer.fake import ScriptedTurns

LOOK = ("read", {"path": "app/helpers.py", "start": 1, "end": 5})
FOUND = (
    "add_link",
    {
        "path": "app/helpers.py",
        "start": 1,
        "end": 2,
        "layer": "service",
        "explanation": "Helps.",
        "previous": 0,
    },
)
DONE = ("finish", {"summary": "It helps."})


@pytest.fixture
def run(monkeypatch, tmp_path):
    settings = service_env(monkeypatch, tmp_path)
    monkeypatch.chdir(tmp_path)
    engine = make_engine(settings)
    index_it(engine)
    engine.close()
    monkeypatch.setattr(cli, "make_embedder", lambda _: FakeEmbedder(dim=8, model="fake-embedder"))

    def call(*options, script=([LOOK], [FOUND], [DONE])):
        turns = ScriptedTurns(*script, model="claude-haiku-5-5")
        monkeypatch.setattr(cli, "make_turns", lambda settings, model: turns)
        return CliRunner().invoke(cli.app, ["trace", "where?", *options])

    return call


def test_the_chain_is_printed_and_the_way_there_goes_to_the_error_output(run):
    made = run()

    assert made.exit_code == 0, made.output
    assert made.stdout == "It helps.\n\n1. **service**: Helps. [app/helpers.py:L1-2]\n"
    assert "step 1: read app/helpers.py:L1-5" in made.stderr
    assert "link 1: service app/helpers.py:L1-2" in made.stderr
    assert "[complete, finished: 1 links, 0 not found, 0 refused; 3 requests, 3 tool calls]" in (
        made.stderr
    )


def test_the_links_as_json(run):
    data = json.loads(run("--json").stdout)

    assert data["status"] == "complete" and data["links"][0]["path"] == "app/helpers.py"


def test_a_limit_is_said_in_the_answer(run):
    made = run("--max-steps", "2")

    assert made.exit_code == 0
    assert "The trace ended early: the limit of steps was reached" in made.stdout
    assert "Helps." in made.stdout
    assert run("--max-steps", "11").exit_code == 1


def test_a_failure_is_an_error(run):
    made = run(script=(GenerationError("the service is away"),))

    assert made.exit_code == 1 and "the service is away" in made.stderr


def test_the_first_ctrl_c_asks_to_stop_and_the_second_leaves(monkeypatch):
    stream = TraceStream("repo", lambda _: None, lambda _: None)
    pressed = []

    def poll(seconds=0.5):
        pressed.append(1)
        raise KeyboardInterrupt

    monkeypatch.setattr(stream, "poll", poll)
    with pytest.raises(KeyboardInterrupt):
        cli._follow_trace(stream)

    assert stream.cancelled and len(pressed) == 2
