"""What the baseline of the cross-stack questions counts, and how it is reported (S27)."""

import json
from dataclasses import asdict

import pytest

from coderag.eval.answer_notes import AnswerNote, KeyPoint
from coderag.eval.answers import Tools
from coderag.eval.cross_stack import CrossQuestion, Flow, Layer, Place
from coderag.eval.cross_stack_report import (
    chains,
    changed,
    files_in,
    load_contexts,
    only_in_sections,
    render,
)
from coderag.eval.cross_stack_run import (
    ARMS,
    FIRST_NAME,
    MEMORY_SYSTEM,
    ArmRecord,
    ContextRecord,
    MemoryRecord,
    connected_chain,
    from_memory,
    full_chain,
    look,
    main,
)
from coderag.generate.answer import AnswerParams
from coderag.generate.base import Generation, Usage
from coderag.generate.cache import AnswerCache


def place(layer, file, start=1, end=10):
    return Place(layer, file, "x", start, end, "quote...")


UI = place(Layer.UI, "web/a.tsx")
CLIENT = place(Layer.UI, "web/api.ts", 100, 120)
API = place(Layer.API, "app/a.py")
DATA = place(Layer.DATA, "db/a.sql")
REQUIRED = (UI, CLIENT, API, DATA)


def test_a_full_chain_has_every_file_and_a_connected_one_a_file_of_every_layer():
    every = look(REQUIRED, [("web/a.tsx", 1, 5), ("web/api.ts", 1, 9), ("app/a.py", 3, 3)])

    assert [item.in_file for item in every] == [True, True, True, False]
    assert not full_chain(every) and not connected_chain(every)

    without_client = look(REQUIRED, [("web/a.tsx", 1, 5), ("app/a.py", 3, 3), ("db/a.sql", 9, 9)])
    assert connected_chain(without_client) and not full_chain(without_client)


def test_by_lines_a_block_elsewhere_in_the_file_does_not_count():
    blocks = [("web/a.tsx", 1, 5), ("web/api.ts", 1, 99), ("app/a.py", 3, 3), ("db/a.sql", 10, 40)]
    found = look(REQUIRED, blocks)

    assert full_chain(found) and not full_chain(found, by_lines=True)
    assert connected_chain(found, by_lines=True)  # the page itself is there


def record(name, repo, today, on_top=(), budget=()):
    def arm(files):
        blocks = tuple((file, 1, 200) for file in files)
        return ArmRecord(100, look(REQUIRED, blocks), (), blocks)

    arms = {
        ARMS[0]: arm(today),
        ARMS[1]: arm([*today, *on_top]),
        ARMS[2]: arm(budget),
        FIRST_NAME: arm(today[:1]),
    }
    return ContextRecord(name, repo, "create", arms)


ALL = ["web/a.tsx", "web/api.ts", "app/a.py"]
RECORDS = [
    record("t01", "tempo", ALL, ["db/a.sql"], [*ALL[:2], "db/a.sql"]),
    record("o01", "openstudy", ALL[:1], [], ALL[:1]),
]


def test_the_counts_of_the_report():
    assert chains(RECORDS, ARMS[0]) == (0, 0)
    assert chains(RECORDS, ARMS[1]) == (1, 1)
    assert files_in(RECORDS, ARMS[0]) == (4, 8)
    assert files_in(RECORDS, ARMS[0], "ui") == (3, 4)
    assert only_in_sections(RECORDS) == [("t01", "db/a.sql"), ("o01", "db/a.sql")]
    assert changed(RECORDS, ARMS[1]) == (["t01 `db/a.sql`"], [])
    assert changed(RECORDS, ARMS[2]) == (["t01 `db/a.sql`"], ["t01 `app/a.py`"])


def test_a_file_in_two_layers_counts_in_both_and_once_in_all():
    twice = (API, place(Layer.DATA, "app/a.py", 20, 30))
    arm = ArmRecord(1, look(twice, [("app/a.py", 1, 2)]), (), ())
    records = [ContextRecord("t01", "tempo", "create", {ARMS[0]: arm})]

    assert files_in(records, ARMS[0]) == (1, 1)
    assert files_in(records, ARMS[0], "api") == files_in(records, ARMS[0], "data") == (1, 1)
    assert files_in(records, ARMS[0], "data", by_lines=True) == (0, 1)


def test_the_records_survive_the_file_and_make_a_report(tmp_path):
    path = tmp_path / "contexts.json"
    path.write_text(json.dumps([asdict(item) for item in RECORDS]), encoding="utf-8")

    loaded = load_contexts(path)
    memory = [MemoryRecord("t01", "tempo", "no idea", 1, "", (False,), 0.0)]
    text = render(loaded, [], memory, "a-model", "What it means.")

    assert loaded == RECORDS
    assert "What it means." in text
    assert "data: `db/a.sql`" in text
    assert "| **All** | 0/2 (0%)" in text


def test_the_command_cannot_be_pointed_at_the_held_out_questions():
    with pytest.raises(SystemExit):
        main(["contexts", "--golden", "eval/cross_stack_heldout.jsonl"])


class Replies:
    model = "claude-haiku-5-5"

    def __init__(self, *texts):
        self.texts, self.requests = list(texts), []

    def generate(self, request, on_text=None):
        self.requests.append(request)
        return Generation(self.texts.pop(0), self.model, Usage(10, 10), "end_turn")


class Guard:
    def reserve(self, worst_usd):
        from contextlib import nullcontext

        return nullcontext()


def test_from_memory_no_code_is_sent_and_a_second_run_pays_nothing(tmp_path):
    question = CrossQuestion(
        id="t01",
        repo="tempo",
        flow=Flow.CREATE,
        entry="POST /shoes",
        question="What happens when I add shoes?",
        required=REQUIRED,
    )
    note = AnswerNote(
        id="t01", points=(KeyPoint(point="p", terms=("db",), file="f", start=1, end=1, quote="q"),)
    )
    score = '{"reason": "r", "score": 2}'
    judged = f'{{"correctness": {score}, "groundedness": {score}, "citations": {score}}}'
    generator = Replies("I do not know this code.", judged)
    answers, judgements = (AnswerCache.open(tmp_path / f"{name}.sqlite") for name in "ab")
    tools = Tools(answers, None, judgements, None, Guard())

    first = from_memory(question, note, generator, AnswerParams(), tools)
    again = from_memory(question, note, generator, AnswerParams(), tools)
    answers.close()
    judgements.close()

    assert first.correctness == again.correctness == 2
    assert first.paid_usd > 0 and again.paid_usd == 0
    assert len(generator.requests) == 2
    assert generator.requests[0].system == MEMORY_SYSTEM
    assert "web/a.tsx" not in generator.requests[0].context
