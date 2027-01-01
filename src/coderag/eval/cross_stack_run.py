"""The baseline of the cross-stack questions: contexts, answers, and answers from memory (S27).

What is measured, and that none of it chooses a setting, is in eval/README.md, committed before.
`contexts` needs the question vectors only; `answers` and `memory` write with the development model
and stop before `--max-usd`; `report` makes reports/cross_stack.md from the records alone.

    python -m coderag.eval.cross_stack_run contexts
    python -m coderag.eval.cross_stack_run answers --max-usd 0.28
    python -m coderag.eval.cross_stack_run memory --max-usd 0.05
    python -m coderag.eval.cross_stack_run report

The held-out questions are never read here: there is no option to name another set.
"""

import argparse
import json
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from coderag.config import Settings
from coderag.context.build import ContextParams
from coderag.context.docs import docs_hits, docs_pack, joined
from coderag.context.pack import Pack
from coderag.embed.tokens import budget_tokens
from coderag.eval.answer_notes import AnswerNote, load_notes, points_mentioned
from coderag.eval.answers import (
    AnswerSection,
    JudgeSpec,
    Tools,
    evaluate_answers,
    section_to_data,
)
from coderag.eval.cross_stack import (
    GOLDEN,
    GOLDEN_NOTES,
    REPOS,
    CrossQuestion,
    Place,
    load_cross,
)
from coderag.eval.docs_answers import limits
from coderag.eval.docs_context import Opened, opened
from coderag.eval.golden import LineRange
from coderag.eval.judge import JudgeItem, judge_answer
from coderag.generate.answer import AnswerParams, worst_case_usd
from coderag.generate.base import GenerationError, GenerationRequest, Generator
from coderag.generate.cache import AnswerCache, cache_key
from coderag.generate.claude import AnthropicGenerator
from coderag.generate.ledger import Ledger
from coderag.generate.log import LogRecord
from coderag.generate.pricing import cost_usd
from coderag.generate.spend import SpendGuard, SpendLimitError, eval_guard
from coderag.index.fusion import FusionParams
from coderag.index.store import ChunkStore, Hit
from coderag.service.retrieval import Found, retrieve_context

RUNS = Path("reports/eval/cross_stack")
ARMS = ("today", "sections on top", "sections in the budget")
FIRST = 10  # search results looked at alone
JUDGE_REPEATS = 2
NAMES = {"tempo": "Tempo", "openstudy": "OpenStudy", "bucketwise": "Bucketwise Planner"}
WHAT = {
    "tempo": "a self-hosted running tracker",
    "openstudy": "a self-hosted study dashboard",
    "bucketwise": "a self-hosted budgeting application",
}


# --- what a context holds ------------------------------------------------------------------------

Block = tuple[str, int, int]  # a file and its lines


@dataclass(frozen=True, slots=True)
class PlaceFound:
    layer: str
    file: str
    in_file: bool  # a block of the file is there
    in_lines: bool  # a block overlaps the lines of the place


def look(places: Sequence[Place], blocks: Sequence[Block]) -> tuple[PlaceFound, ...]:
    found = []
    for place in places:
        own = [(start, end) for path, start, end in blocks if path == place.file]
        found.append(
            PlaceFound(
                place.layer.value,
                place.file,
                bool(own),
                any(start <= place.end and place.start <= end for start, end in own),
            )
        )
    return tuple(found)


def full_chain(found: Sequence[PlaceFound], by_lines: bool = False) -> bool:
    """Every required place is there."""
    return all(item.in_lines if by_lines else item.in_file for item in found)


def connected_chain(found: Sequence[PlaceFound], by_lines: bool = False) -> bool:
    """Every layer with a required place has at least one that is there."""
    held = {item.layer for item in found if (item.in_lines if by_lines else item.in_file)}
    return {item.layer for item in found} <= held


@dataclass(frozen=True, slots=True)
class ArmRecord:
    tokens: int
    required: tuple[PlaceFound, ...]
    helpful: tuple[PlaceFound, ...]
    blocks: tuple[Block, ...]


@dataclass(frozen=True, slots=True)
class ContextRecord:
    id: str
    repo: str
    flow: str
    arms: dict[str, ArmRecord]  # the three arms and "first 10 results"


FIRST_NAME = f"first {FIRST} results"


def blocks_of(pack: Pack) -> tuple[Block, ...]:
    return tuple((part.path, part.start_line, part.end_line) for part in pack.parts)


def _arm(question: CrossQuestion, blocks: Sequence[Block], tokens: int) -> ArmRecord:
    return ArmRecord(
        tokens, look(question.required, blocks), look(question.helpful, blocks), tuple(blocks)
    )


@dataclass(slots=True)
class Searched:
    """One repository, with the store of its sections."""

    repo: Opened
    sections: ChunkStore
    asks_at_forks: bool = True  # False: the control of the chain (eval/README.md, sprint 30)

    def context(self, question: str, vector: list[float], budget_taken: int = 0) -> Found:
        settings = self.repo.settings
        chosen = ContextParams.from_settings(settings)
        chosen = replace(chosen, expand=replace(chosen.expand, asks_at_forks=self.asks_at_forks))
        made = retrieve_context(
            self.repo.code,
            self.repo.embedder,
            self.repo.graph,
            question,
            replace(chosen, budget=chosen.budget - budget_taken),
            FusionParams.from_settings(settings),
            vector=vector,
            docs=self.repo.docs,
            docs_mode=settings.context_docs,
            docs_margin=settings.context_docs_margin,
        )
        assert made is not None, question
        return made

    def today(self, question: str) -> Pack:
        return self.context(question, self.repo.embedder.embed_query(question)).pack

    def section_pack(self, question: str, vector: list[float]) -> Pack:
        fusion = FusionParams.from_settings(self.repo.settings)
        return docs_pack(docs_hits(self.sections, vector, question, fusion))

    def measure(self, question: CrossQuestion) -> ContextRecord:
        text = question.question
        vector = self.repo.embedder.embed_query(text)
        today = self.context(text, vector)
        extra = self.section_pack(text, vector)
        smaller = self.context(text, vector, extra.tokens).pack
        packs = (
            today.pack,
            joined(today.pack, extra, today.pack.budget + extra.budget),
            joined(smaller, extra, today.pack.budget),
        )
        arms = {
            name: _arm(question, blocks_of(made), made.tokens)
            for name, made in zip(ARMS, packs, strict=True)
        }
        hits: list[Hit] = [item.hit for item in today.hits[:FIRST]]
        alone = [(hit.path, hit.start_line, hit.end_line) for hit in hits]
        arms[FIRST_NAME] = _arm(question, alone, sum(budget_tokens(hit.text) for hit in hits))
        return ContextRecord(question.id, question.repo, question.flow.value, arms)


@contextmanager
def searched(names: Sequence[str] = REPOS) -> Iterator[dict[str, Searched]]:
    with opened(names) as repos:
        made = {}
        for name, repo in repos.items():
            code = repo.code
            sections = ChunkStore(
                code.client, repo.settings.sections_collection, code.dim, repo.embedder.model
            )
            made[name] = Searched(repo, sections)
        yield made


# --- answers -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Asked:
    """A question in the form `evaluate_answers` takes."""

    id: str
    question: str
    type: StrEnum
    expected_files: tuple[str, ...]
    expected_symbols: tuple[str, ...] = ()
    expected_lines: tuple[LineRange, ...] = ()


def asked(question: CrossQuestion) -> Asked:
    lines = tuple(LineRange(file=p.file, start=p.start, end=p.end) for p in question.required)
    return Asked(question.id, question.question, question.flow, question.files, (), lines)


MEMORY_VERSION = "m1"
MEMORY_SYSTEM = """\
You are asked how an open source application works inside: from the front end through the server \
to the database. You are given no code. Answer from what you remember of this project's source \
code. Do not describe how such applications are usually built: when you do not know this project's \
code, or a part of the answer, say so plainly. Answer in at most 200 words."""


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    id: str
    repo: str
    answer: str
    correctness: int | None  # None: the judgement could not be read
    reason: str
    points_mentioned: tuple[bool, ...]
    paid_usd: float


def memory_request(question: CrossQuestion, params: AnswerParams) -> GenerationRequest:
    about = f"The application: {NAMES[question.repo]}, {WHAT[question.repo]}."
    return GenerationRequest(
        MEMORY_SYSTEM, about, question.question, params.max_tokens, params.effort
    )


def from_memory(
    question: CrossQuestion,
    note: AnswerNote,
    generator: Generator,
    params: AnswerParams,
    tools: Tools,
) -> MemoryRecord:
    """The question answered without a context, and the correctness of what came."""
    request = memory_request(question, params)
    key = cache_key(
        generator.model,
        question.question,
        f"{MEMORY_VERSION}\n{request.system}\n{request.context}",
        effort=params.effort,
        max_tokens=params.max_tokens,
    )
    assert tools.answer_cache is not None and tools.guard is not None
    cached = tools.answer_cache.get(key)
    paid = 0.0
    if cached is not None:
        text = cached.text
    else:
        with tools.guard.reserve(worst_case_usd(generator.model, request) or 0.0):
            made = generator.generate(request)
            paid = cost_usd(generator.model, made.usage) or 0.0
            text = made.text
            tools.answer_cache.put(
                key,
                model=generator.model,
                question=question.question,
                context="",
                text=text,
                usage=made.usage,
                seconds=made.seconds,
            )
            if tools.answer_log is not None:
                tools.answer_log.append(
                    LogRecord(
                        model=generator.model,
                        prompt_version=MEMORY_VERSION,
                        status="MEMORY",
                        from_cache=False,
                        usage=made.usage,
                        cost_usd=paid,
                        paid_usd=paid,
                        citations=0,
                        invalid_citations=0,
                        seconds=made.seconds,
                        request_id=made.request_id,
                    )
                )
    judged = judge_answer(
        JudgeItem(
            question=question.question,
            points=tuple(point.point for point in note.points),
            context="(the assistant was given no context)",
            status="ANSWERED",
            answer=text,
            project=NAMES[question.repo],
        ),
        generator,
        cache=tools.judge_cache,
        log=tools.judge_log,
        guard=tools.guard,
    )
    score = judged.scores["correctness"] if judged.scores else None
    return MemoryRecord(
        question.id,
        question.repo,
        text,
        score.score if score else None,
        score.reason if score else "",
        points_mentioned(text, note),
        paid + judged.paid_usd,
    )


# --- the runs ------------------------------------------------------------------------------------


def save(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def by_repo(questions: Sequence[CrossQuestion]) -> dict[str, list[CrossQuestion]]:
    return {repo: [q for q in questions if q.repo == repo] for repo in REPOS}


def run_contexts(runs: Path) -> None:
    with searched() as repos:
        records = [repos[q.repo].measure(q) for q in load_cross(GOLDEN)]
    save(runs / "contexts.json", [asdict(record) for record in records])


@contextmanager
def paying(repo: Settings, base: Settings, max_usd: float, start: Any) -> Iterator[Tools]:
    """The caches and logs of a repository, under a ceiling that all of them share."""
    ledger = Ledger.from_settings(base)
    guard = SpendGuard("eval", ledger, *limits(start, base, max_usd))
    answers = AnswerCache.open(repo.answer_cache_path)
    judgements = AnswerCache.open(repo.judge_cache_path)
    try:
        yield Tools(
            answers,
            ledger.log("eval", event="answer"),
            judgements,
            ledger.log("eval", event="judge"),
            guard,
            NAMES[repo.repo_id or ""],
        )
    finally:
        answers.close()
        judgements.close()


def _progress(tools: Tools, name: str) -> Callable[[int, int], None]:
    def show(number: int, total: int) -> None:
        assert tools.guard is not None
        spent = tools.guard.spent().today_usd
        print(f"  {name} {number}/{total} (eval today ${spent:.4f})", file=sys.stderr)

    return show


def run_answers(runs: Path, max_usd: float) -> None:
    base = Settings()
    notes = load_notes(GOLDEN_NOTES)
    start = eval_guard(base).spent()
    generator = AnthropicGenerator.from_settings(base, base.answer_model)
    params = AnswerParams(base.answer_max_tokens, base.answer_effort)
    records = []
    with searched() as repos:
        for name, questions in by_repo(load_cross(GOLDEN)).items():
            with paying(repos[name].repo.settings, base, max_usd, start) as tools:
                records += evaluate_answers(
                    [asked(question) for question in questions],
                    notes,
                    repos[name].today,
                    generator,
                    params,
                    [JudgeSpec(generator, JUDGE_REPEATS)],
                    tools,
                    _progress(tools, name),
                )
    section = AnswerSection(
        model=generator.model,
        judges=(generator.model,),
        repeats=JUDGE_REPEATS,
        settings={"arm": ARMS[0], "context_budget": base.context_token_budget},
        records=tuple(records),
    )
    save(runs / "answers.json", section_to_data(section))
    print(f"paid in this run: ${section.paid_usd:.4f}")


def run_memory(runs: Path, max_usd: float) -> None:
    base = Settings()
    notes = load_notes(GOLDEN_NOTES)
    start = eval_guard(base).spent()
    generator = AnthropicGenerator.from_settings(base, base.answer_model)
    params = AnswerParams(base.answer_max_tokens, base.answer_effort)
    records = []
    with opened(REPOS) as repos:
        for name, questions in by_repo(load_cross(GOLDEN)).items():
            with paying(repos[name].settings, base, max_usd, start) as tools:
                show = _progress(tools, f"{name}, from memory")
                for number, question in enumerate(questions, start=1):
                    records.append(
                        from_memory(question, notes[question.id], generator, params, tools)
                    )
                    show(number, len(questions))
    save(runs / "memory.json", [asdict(record) for record in records])
    print(f"paid in this run: ${sum(record.paid_usd for record in records):.4f}")


def main(argv: Sequence[str] | None = None) -> int:
    from coderag.eval.cross_stack_report import write_report

    parser = argparse.ArgumentParser(prog="python -m coderag.eval.cross_stack_run")
    parser.add_argument("--runs", type=Path, default=RUNS)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("contexts", help="what reaches the context, in the three arms")
    for name, text in (("answers", "answer and judge"), ("memory", "the same without a context")):
        paid = commands.add_parser(name, help=text)
        paid.add_argument("--max-usd", type=float, required=True, help="no call may pass this")
    report = commands.add_parser("report", help="write the report from the records")
    report.add_argument("-o", "--output", type=Path, default=Path("reports/cross_stack.md"))
    given = parser.parse_args(argv)
    try:
        if given.command == "contexts":
            run_contexts(given.runs)
        elif given.command == "answers":
            run_answers(given.runs, given.max_usd)
        elif given.command == "memory":
            run_memory(given.runs, given.max_usd)
        else:
            write_report(given.runs, given.output)
    except (GenerationError, SpendLimitError) as error:
        print(f"{error}\nWhat was done is cached; run the command again to go on.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
