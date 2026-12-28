"""The example questions of the web page, with answers recorded beforehand (S21).

A visitor must see an answer at once and for free, also when the daily limit is reached, a key is
missing or the index is being written. So the examples are not asked of the running service: the
events `/query` streamed for them once are kept in `examples.json` next to this module, and served
as they are. `rag record-examples` makes the file again; it says which code, model and prompt the
answers come from. The questions are golden questions, word for word, chosen among those answered
well (the page says so).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from coderag.api.sse import encode
from coderag.service.stream import AnswerStream, Failed

EXAMPLES_PATH = Path(__file__).with_name("examples.json")
# What `done` says about the service that recorded it, not about the answer.
OF_THE_SERVICE = (
    "from_cache", "paid_usd", "spent_today_usd", "daily_limit_usd", "spent_month_usd",
    "monthly_limit_usd",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class ExampleQuestion:
    slug: str  # its address on the page
    golden_id: str
    label: str  # the short form a link shows


EXAMPLES = (
    ExampleQuestion("oauth2-token", "g04", "How is an OAuth2 token read?"),
    ExampleQuestion("no-body", "g02", "Which status codes can't have a body?"),
    ExampleQuestion("docs-page", "g22", "How is the /docs page built?"),
    ExampleQuestion("websocket-order", "g26", "In what order do WebSocket dependencies run?"),
    ExampleQuestion("runs-twice", "g50", "Why can one dependency run twice?"),
    ExampleQuestion("root-path", "g15", "How does root_path reach openapi.json?"),
)


def record(stream: AnswerStream) -> dict[str, Any]:
    """The events of a finished stream, as the page reads them: one entry per kind of event, the
    pieces of the text joined. A failed answer raises its error."""
    recorded: dict[str, Any] = {"text": ""}
    for event in stream:
        if isinstance(event, Failed):
            raise event.error
        for written in encode(event):
            head, _, data = written.rstrip("\n").partition("\ndata: ")
            name, body = head.removeprefix("event: "), json.loads(data)
            if name == "delta":
                recorded["text"] += body["text"]
            else:
                recorded[name] = body
    for name in OF_THE_SERVICE:
        recorded["done"].pop(name)
    return recorded


def record_examples(
    ask: Callable[[str], AnswerStream],
    questions: dict[str, tuple[str, str]],
    source: dict[str, str],
) -> dict[str, Any]:
    """The content of `examples.json`. `questions` is {golden id: (type, question)}; `source`
    says what the answers were made from."""
    items = []
    for example in EXAMPLES:
        kind, question = questions[example.golden_id]
        items.append(
            {
                "slug": example.slug,
                "golden_id": example.golden_id,
                "label": example.label,
                "type": kind,
                "question": question,
                **record(ask(question)),
            }
        )
    return {"source": source, "examples": items}


@cache
def load_examples() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    return loaded


def find_example(slug: str) -> dict[str, Any] | None:
    return next((item for item in load_examples()["examples"] if item["slug"] == slug), None)
