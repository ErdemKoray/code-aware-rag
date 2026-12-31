"""The isolated sessions that write and check the cross-stack questions (S27)."""

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location("isolated", Path("scripts/isolated_session.py"))
assert _SPEC is not None and _SPEC.loader is not None
isolated = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(isolated)


def init(**changes):
    event = {
        "type": "system",
        "subtype": "init",
        "apiKeySource": "none",
        "tools": ["Glob", "Grep", "Read"],
        "mcp_servers": [],
        "plugins": [{"name": "x", "path": "builtin"}],
    }
    return {**event, **changes}


def call(name, **given):
    block = {"type": "tool_use", "name": name, "input": given}
    return {"type": "assistant", "message": {"content": [block]}}


def test_no_credential_and_no_unknown_name_reaches_the_session():
    made = isolated.clean_environment(
        {
            "Path": "x",
            "HOME": "y",
            "ANTHROPIC_API_KEY": "secret",
            "CLAUDE_CODE_OAUTH_TOKEN": "secret",
            "VOYAGE_API_KEY": "secret",
            "CLAUDECODE": "1",
        }
    )

    assert made == {"Path": "x", "HOME": "y"}


def test_an_allowed_name_that_looks_like_a_credential_stops_the_run(monkeypatch):
    monkeypatch.setattr(isolated, "ALLOWED", ["ANTHROPIC_API_KEY"])

    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY") as caught:
        isolated.clean_environment({"ANTHROPIC_API_KEY": "hidden-value"})

    assert "hidden-value" not in str(caught.value)


def test_the_session_is_started_without_project_context():
    made = isolated.command("claude", "S", "m")

    assert {"--safe-mode", "--restricted", "--strict-mcp-config"} <= set(made)
    assert made[made.index("--tools") + 1] == "Read,Grep,Glob"


def test_a_clean_stream_has_no_problem(tmp_path):
    inside = call("Read", file_path=str(tmp_path / "a.ts"))

    assert isolated.check([init(), inside, call("Glob", pattern="src/**/*.ts")], tmp_path) == []


@pytest.mark.parametrize(
    ("event", "said"),
    [
        (init(apiKeySource="ANTHROPIC_API_KEY"), "an API key was used"),
        (init(tools=["Read", "Bash"]), "more tools"),
        (init(mcp_servers=[{"name": "x"}]), "mcp_servers"),
        (init(plugins=[{"name": "x", "path": "C:/x"}]), "plugins"),
    ],
)
def test_what_was_loaded_is_checked(tmp_path, event, said):
    assert any(said in problem for problem in isolated.check([event], tmp_path))


def test_a_look_outside_the_repository_is_found(tmp_path):
    looks = [
        call("Read", file_path=str(tmp_path / ".." / "CLAUDE.md")),
        call("Grep", pattern="x", path="../notes"),
        call("Glob", pattern="../*.md"),
    ]

    assert len(isolated.check([init(), *looks], tmp_path)) == 3


def test_a_session_may_read_a_long_result_of_its_own(tmp_path):
    """The program keeps a result that is too long in a file and tells the session to read it."""
    kept = tmp_path / ".claude" / "projects" / "Q--"
    own = kept / "one" / "tool-results" / "a.txt"
    started = {**init(), "session_id": "one"}
    assert isolated.check([started, call("Read", file_path=str(own))], tmp_path / "repo") == []

    others = [
        call("Read", file_path=str(kept / "two" / "tool-results" / "a.txt")),
        call("Read", file_path=str(own / ".." / ".." / ".." / "memory" / "MEMORY.md")),
        call("Read", file_path=str(tmp_path / "one" / "tool-results" / "a.txt")),
        call("Grep", pattern="x", path=str(own)),
    ]
    assert len(isolated.check([started, *others], tmp_path / "repo")) == len(others)
    assert len(isolated.check([init(), call("Read", file_path=str(own))], tmp_path / "repo")) == 1


def test_a_stream_that_does_not_say_what_was_loaded_is_not_trusted(tmp_path):
    assert isolated.check([], tmp_path) == ["the stream does not say what was loaded"]


def test_the_answer_is_everything_the_session_wrote():
    def said(text):
        return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}

    assert isolated.texts_of([init(), said("one"), call("Read"), said("two")]) == "one\ntwo"
