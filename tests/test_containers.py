"""What the container files must keep true, checked without Docker (S22). That the stack runs is
checked by `scripts/smoke.py`, a CI job of its own."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_every_published_port_is_on_this_machine_only():
    pattern = r'^\s+- "([^"\n]+:\d+)"$'  # a quoted "host:container" mapping
    published = re.findall(pattern, text("docker-compose.yml"), re.M)

    assert len(published) == 3 and all(port.startswith("127.0.0.1:") for port in published)


def test_the_image_takes_only_what_is_named():
    rules = [
        line
        for line in text(".dockerignore").splitlines()
        if line.strip() and not line.startswith("#")
    ]

    assert rules[0] == "*"
    named = [rule[1:] for rule in rules if rule.startswith("!")]
    assert set(named) == {"pyproject.toml", "uv.lock", "README.md", "LICENSE", "src"}


def test_no_key_is_written_into_the_image_or_the_stack():
    for name in ("Dockerfile", "docker-compose.yml"):
        assert "ANTHROPIC_API_KEY" not in text(name) and "VOYAGE_API_KEY" not in text(name)
    assert ".env" not in re.sub(r"#.*", "", text("Dockerfile"))


def test_the_repositories_are_mounted_read_only():
    assert "${CODERAG_REPOS:-./data/repos}:/app/data/repos:ro" in text("docker-compose.yml")
