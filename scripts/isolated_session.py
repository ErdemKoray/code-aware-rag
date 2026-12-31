"""Run one `claude -p` session that knows a cloned repository and nothing of this project (S27).

The writers and the auditors of the cross-stack question sets run in it. The subagents of earlier
sprints had this project's CLAUDE.md, commit titles and the owner's messages in their context; here

- `--safe-mode` loads no CLAUDE.md, memory, skill, plugin, hook or MCP server;
- `--restricted` ignores the settings files and keeps the file tools inside the working directory,
  which is the clone (mapped to a drive letter with `subst`, so that its path names nothing);
- the only tools are Read, Grep and Glob, and the system prompt is the one given;
- the environment is built from a short list of names, so no API credential reaches the process:
  it runs on the subscription, never on the API.

The whole stream (what was loaded, every tool call, the answer) is kept, and `check` says what in
it breaks these rules. The session never starts when a credential is in the environment made for it,
and its answer is not used when the stream says that a key was used.

    python scripts/isolated_session.py --repo data/repos/tempo --system S.txt --prompt P.txt -o OUT
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

TOOLS = ("Read", "Grep", "Glob")
# What a program needs to run on Windows or Linux and to find the login of the subscription.
ALLOWED = (
    "PATH PATHEXT SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC HOME HOMEDRIVE HOMEPATH USERPROFILE "
    "APPDATA LOCALAPPDATA PROGRAMDATA PROGRAMFILES TEMP TMP TMPDIR LANG CLAUDE_CODE_GIT_BASH_PATH"
).split()
_CREDENTIAL = re.compile(r"API_?KEY|TOKEN|SECRET|CREDENTIAL|ANTHROPIC|BEDROCK|VERTEX|AWS_|FOUNDRY")
_NO_KEY = ("none", None)


def clean_environment(source: Mapping[str, str]) -> dict[str, str]:
    """The environment of the session: the allowed names only, and never a credential."""
    made = {name: value for name, value in source.items() if name.upper() in ALLOWED}
    held = [name for name in made if _CREDENTIAL.search(name.upper())]
    if held:
        raise RuntimeError(f"a credential would reach the session: {', '.join(held)}")
    return made


def command(claude: str, system: str, model: str) -> list[str]:
    return [
        claude,
        "-p",
        "--safe-mode",
        "--restricted",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--permission-prompts",
        "none",
        "--tools",
        ",".join(TOOLS),
        "--model",
        model,
        "--system-prompt",
        system,
        "--output-format",
        "stream-json",
        "--verbose",
    ]


def events_of(stream: str) -> list[dict[str, Any]]:
    events = []
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def tool_calls(events: Sequence[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    return [
        (block["name"], block.get("input") or {})
        for event in events
        if event.get("type") == "assistant"
        for block in event["message"].get("content", [])
        if block.get("type") == "tool_use"
    ]


def _outside(value: str, root: Path) -> bool:
    path = Path(value)
    whole = path if path.is_absolute() else root / path
    return not Path(os.path.normpath(whole)).is_relative_to(root)


def _own_result(value: str, session: object) -> bool:
    """Whether a file is where the program keeps a long tool result of this very session: what it
    holds came from the repository."""
    parts = Path(os.path.normpath(value)).parts
    kept = parts[-6:-4] == (".claude", "projects") and parts[-3:-1] == (session, "tool-results")
    return isinstance(session, str) and bool(session) and kept


def check(events: Sequence[dict[str, Any]], root: Path) -> list[str]:
    """What in the stream breaks the isolation; empty when nothing does."""
    problems = []
    started = [e for e in events if e.get("type") == "system" and e.get("subtype") == "init"]
    if not started:
        return ["the stream does not say what was loaded"]
    for event in started:
        if event.get("apiKeySource") not in _NO_KEY:
            problems.append("an API key was used")
        extra = sorted(set(event.get("tools", [])) - set(TOOLS))
        if extra:
            problems.append(f"more tools than allowed: {', '.join(extra)}")
        for name in ("mcp_servers", "skills", "slash_commands", "memory_paths"):
            if event.get(name):
                problems.append(f"{name} were loaded")
        # The tool brings plugins of its own, which hold nothing of the user or of this project.
        installed = [p for p in event.get("plugins", []) if p.get("path") != "builtin"]
        if installed:
            problems.append("plugins were loaded")
    root = Path(os.path.normpath(root.absolute()))
    session = started[0].get("session_id")
    for name, given in tool_calls(events):
        for key in ("file_path", "path"):
            if not isinstance(given.get(key), str) or not _outside(given[key], root):
                continue
            if name != "Read" or not _own_result(given[key], session):
                problems.append(f"{name} asked for a place outside the repository: {given[key]}")
        pattern = given.get("pattern") if name == "Glob" else given.get("glob")
        if isinstance(pattern, str) and (".." in pattern or Path(pattern).is_absolute()):
            problems.append(f"{name} asked for a pattern outside the repository: {pattern}")
    return problems


def texts_of(events: Sequence[dict[str, Any]]) -> str:
    """Everything the session wrote, in order: an answer may be spread over several messages."""
    return "\n".join(
        block["text"]
        for event in events
        if event.get("type") == "assistant"
        for block in event["message"].get("content", [])
        if block.get("type") == "text"
    )


def result_of(events: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    return next((e for e in reversed(events) if e.get("type") == "result"), None)


def run(root: Path, system: str, prompt: str, model: str, output: Path, timeout: int) -> int:
    claude = shutil.which("claude")
    if claude is None:
        print("claude is not installed", file=sys.stderr)
        return 2
    try:
        done = subprocess.run(
            command(claude, system, model),
            input=prompt.encode(),
            capture_output=True,
            cwd=root,
            env=clean_environment(os.environ),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        output.with_suffix(".jsonl").write_bytes(error.stdout or b"")
        print(f"no answer in {timeout} s", file=sys.stderr)
        return 1
    stream = done.stdout.decode("utf-8", errors="replace")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.with_suffix(".jsonl").write_text(stream, encoding="utf-8", newline="\n")
    events = events_of(stream)
    problems = check(events, root)
    result = result_of(events)
    output.with_suffix(".txt").write_text(texts_of(events), encoding="utf-8", newline="\n")
    print(
        json.dumps(
            {
                "output": output.name,
                "exit": done.returncode,
                "error": (result or {}).get("is_error", True),
                "turns": (result or {}).get("num_turns"),
                "tool_calls": len(tool_calls(events)),
                "problems": problems,
                "stderr": done.stderr.decode("utf-8", errors="replace")[-300:],
            }
        )
    )
    return 0 if result and not result.get("is_error") and not problems else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--system", type=Path, required=True)
    parser.add_argument("--prompt", type=Path, required=True)
    parser.add_argument("--model", default="claude-sonnet-5-6")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("-o", "--output", type=Path, required=True)
    given = parser.parse_args(argv)
    return run(
        given.repo,
        given.system.read_text(encoding="utf-8"),
        given.prompt.read_text(encoding="utf-8"),
        given.model,
        given.output,
        given.timeout,
    )


if __name__ == "__main__":
    sys.exit(main())
