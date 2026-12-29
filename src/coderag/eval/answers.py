"""The golden questions answered and judged (S17): what `rag eval --answers` measures.

For every question the context is built the way `rag ask` builds it, the answer is written (from
the answer cache when it was asked before), its citations are checked, and the judge scores it.
Beside the judge's scores every answer gets signals that need no model: whether the expected
files and places were in the context at all, the share of the key points (`eval.answer_notes`)
whose terms the answer mentions, and the verdict of the citation checker. The judge is checked
against those signals in `eval.reliability`.

A record keeps what the run needs to be measured again from the file: no model is called to make a
report. `AnswerRecord.cause` says, for an answer that went wrong, whether the code that answers
was not in the context (a search failure) or was there and the answer is still wrong
(a generation failure); it is a rule on the record, written out in `cause_of`.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from coderag.context.pack import Pack
from coderag.eval.answer_notes import AnswerNote, points_mentioned
from coderag.eval.golden import GoldenQuestion, LineRange
from coderag.eval.judge import CRITERIA, DEFAULT_PROJECT, JudgeItem, Judgement, judge_answer
from coderag.eval.metrics import answer_source
from coderag.generate.answer import AnswerParams, SpendLimitError, answer_question
from coderag.generate.base import Generator
from coderag.generate.cache import AnswerCache
from coderag.generate.log import CostLog
from coderag.generate.spend import SpendGuard

_NAME = re.compile(r"`([A-Za-z_][A-Za-z0-9_.]*)(?:\(\))?`")
_DISTINCT = re.compile(
    r"_|\.|[a-z][A-Z]|^[A-Z][a-z]+[A-Z]"
)  # not a plain word like `None` or `str`

PackFor = Callable[[str], Pack | None]  # a question in, its context out (None: nothing found)
LOW = 3  # a score at or under this is "went wrong" when finding the cause
COVERED = 0.5  # a key point's code is "in the context" when this share of its lines is


class Answerable(Protocol):
    """What answering and judging a question needs of it: a golden question, or one of the
    documentation set (`eval.docs_answers`)."""

    @property
    def id(self) -> str: ...
    @property
    def question(self) -> str: ...
    @property
    def type(self) -> StrEnum: ...
    @property
    def expected_files(self) -> tuple[str, ...]: ...
    @property
    def expected_symbols(self) -> tuple[str, ...]: ...
    @property
    def expected_lines(self) -> tuple[LineRange, ...]: ...


@dataclass(frozen=True, slots=True)
class BlockRecord:
    path: str
    start_line: int
    end_line: int
    names: tuple[str, ...]
    score: float


@dataclass(frozen=True, slots=True)
class CitationRecord:
    text: str
    valid: bool
    reason: str


@dataclass(frozen=True, slots=True)
class JudgementRecord:
    judge: str  # the model
    repeat: int
    scores: dict[str, int] | None  # None: the reply could not be read
    reasons: dict[str, str]
    paid_usd: float
    from_cache: bool


@dataclass(frozen=True, slots=True)
class AnswerRecord:
    id: str
    type: str
    source: str
    status: str  # ANSWERED, NOT_FOUND, UNKNOWN or NO_CONTEXT (nothing was found to answer from)
    answer: str
    model: str
    from_cache: bool
    stop_reason: str
    cost_usd: float | None  # of the call that made the answer, at the list price
    paid_usd: float  # what this run paid for it
    seconds: float
    input_tokens: int
    output_tokens: int
    context_tokens: int
    blocks: tuple[BlockRecord, ...]
    expected_files_in_context: tuple[bool, ...]  # per expected file
    place_in_context: bool  # a block holds an expected symbol or overlaps an expected line range
    citations: tuple[CitationRecord, ...]
    uncited: bool  # an ANSWERED answer without a citation
    points_mentioned: tuple[bool, ...]  # per key point: its terms are in the answer
    judgements: tuple[JudgementRecord, ...] = ()
    expected_files: tuple[str, ...] = ()
    points_in_context: tuple[bool, ...] = ()  # per key point: the code that shows it is in a block
    identifiers: int = 0  # names the answer puts in backticks (`snake_case`, `CamelCase`, `a.b`)
    identifiers_in_context: int = 0  # of those, how many appear in the context text

    @property
    def invalid_citations(self) -> int:
        return sum(1 for item in self.citations if not item.valid)

    @property
    def coverage(self) -> float:
        return (
            sum(self.points_mentioned) / len(self.points_mentioned)
            if self.points_mentioned
            else 0.0
        )

    @property
    def context_points(self) -> float | None:
        """The share of the key points whose code is in the context (None: not measured)."""
        found = self.points_in_context
        return sum(found) / len(found) if found else None

    @property
    def identifier_share(self) -> float | None:
        """The share of the answer's named identifiers that the context contains (a name that is
        not there is a sign of a claim the context does not support); None when it names none."""
        return self.identifiers_in_context / self.identifiers if self.identifiers else None

    @property
    def context_recall(self) -> float:
        found = self.expected_files_in_context
        return sum(found) / len(found) if found else 0.0

    def judged(self, judge: str | None = None, repeat: int = 1) -> JudgementRecord | None:
        """The judgement of one judge (the first one by default) at a repeat, if it was readable."""
        for item in self.judgements:
            if (judge is None or item.judge == judge) and item.repeat == repeat:
                return item if item.scores is not None else None
        return None

    def score(self, criterion: str, judge: str | None = None, repeat: int = 1) -> int | None:
        item = self.judged(judge, repeat)
        return item.scores[criterion] if item is not None and item.scores else None

    def mean_score(self, criterion: str) -> float | None:
        """The mean of the first judge's scorings (its repeats) that could be read."""
        if not self.judgements:
            return None
        judge = self.judgements[0].judge
        found = [
            item.scores[criterion]
            for item in self.judgements
            if item.judge == judge and item.scores
        ]
        return sum(found) / len(found) if found else None

    @property
    def cause(self) -> str:
        return cause_of(self)


def cause_of(record: AnswerRecord) -> str:
    """Why an answer went wrong, by a rule on what the context held.

    `search`: less than half of the key points have their code in the context, so the model could
    not have stated them. `generation`: the code of most points is there and the answer is still
    wrong or incomplete. `ok` when it did not go wrong. (A record without the key points' places,
    from before they were measured, is judged by the expected places and files instead.)
    """
    correctness = record.score("correctness")
    if correctness is None or correctness > LOW:
        return "ok"
    share = record.context_points
    if share is not None:
        return "search" if share < COVERED else "generation"
    if not record.place_in_context and record.context_recall < 1.0:
        return "search"
    return "generation"


@dataclass(frozen=True, slots=True)
class JudgeSpec:
    generator: Generator
    repeats: int = 1  # independent scorings of every answer by this judge


@dataclass(frozen=True, slots=True)
class AnswerSection:
    """The answer part of a run: the settings, and a record per question."""

    model: str
    judges: tuple[str, ...]  # models, the first is the one the report's scores come from
    repeats: int  # of the first judge
    settings: dict[str, str | int | float]
    records: tuple[AnswerRecord, ...] = field(default=())

    @property
    def paid_usd(self) -> float:
        return sum(r.paid_usd + sum(j.paid_usd for j in r.judgements) for r in self.records)

    @property
    def paid_for_answers_usd(self) -> float:
        return sum(r.paid_usd for r in self.records)

    @property
    def paid_for_judging_usd(self) -> float:
        return sum(j.paid_usd for r in self.records for j in r.judgements)


def named_identifiers(answer: str) -> tuple[str, ...]:
    """The distinct identifiers an answer puts in backticks (not plain words or file paths)."""
    names = dict.fromkeys(match for match in _NAME.findall(answer) if _DISTINCT.search(match))
    return tuple(names)


def _points_in_pack(pack: Pack, note: AnswerNote) -> tuple[bool, ...]:
    found = []
    for point in note.points:
        covered: set[int] = set()
        for part in pack.parts:
            if part.path == point.file:
                covered.update(
                    range(max(part.start_line, point.start), min(part.end_line, point.end) + 1)
                )
        found.append(len(covered) / (point.end - point.start + 1) >= COVERED)
    return tuple(found)


def _in_context(name: str, context: str) -> bool:
    """A dotted name (`APIRouter.add_api_route`) is there when each of its parts is."""
    return all(part in context for part in name.split("."))


def _place_in_pack(pack: Pack, question: GoldenQuestion) -> bool:
    for part in pack.parts:
        for lines in question.expected_lines:
            if (
                part.path == lines.file
                and part.start_line <= lines.end
                and lines.start <= part.end_line
            ):
                return True
        for name in part.names:
            if f"{part.path}::{name}" in question.expected_symbols and not question.expected_lines:
                return True
    return False


def _judgement_record(judge: Judgement, repeat: int) -> JudgementRecord:
    scores = {c: judge.scores[c].score for c in CRITERIA} if judge.scores else None
    reasons = {c: judge.scores[c].reason for c in CRITERIA} if judge.scores else {}
    return JudgementRecord(judge.model, repeat, scores, reasons, judge.paid_usd, judge.from_cache)


@dataclass(slots=True)
class Tools:
    """What a run of answers uses besides the model: caches, logs and the spend limits."""

    answer_cache: AnswerCache | None
    answer_log: CostLog | None
    judge_cache: AnswerCache | None
    judge_log: CostLog | None
    guard: SpendGuard | None = None
    project: str = DEFAULT_PROJECT  # the name the judge is told


ATTEMPTS = 2  # a judge reply that cannot be read is asked for again once


def _judge_once(item: JudgeItem, spec: JudgeSpec, repeat: int, tools: Tools) -> JudgementRecord:
    paid, last = 0.0, None
    for _ in range(ATTEMPTS):
        last = judge_answer(
            item,
            spec.generator,
            cache=tools.judge_cache,
            log=tools.judge_log,
            repeat=repeat,
            guard=tools.guard,
        )
        paid += last.paid_usd
        if last.ok:
            break
    assert last is not None
    record = _judgement_record(last, repeat)
    return JudgementRecord(
        record.judge, repeat, record.scores, record.reasons, paid, record.from_cache
    )


def evaluate_answers(
    questions: Sequence[Answerable],
    notes: dict[str, AnswerNote],
    pack_for: PackFor,
    generator: Generator,
    params: AnswerParams,
    judges: Sequence[JudgeSpec],
    tools: Tools,
    on_question: Callable[[int, int], None] | None = None,
) -> list[AnswerRecord]:
    """Answer and judge every question. Raises `SpendLimitError` when the next call would pass a
    limit (what was done is in the caches, so a second run goes on from there)."""
    records = []
    for number, question in enumerate(questions, start=1):
        note = notes[question.id]
        pack = pack_for(question.question)
        base = {
            "id": question.id,
            "type": question.type.value,
            "source": answer_source(question.expected_files),
            "expected_files": question.expected_files,
        }
        if pack is None:
            records.append(
                AnswerRecord(
                    **base,
                    status="NO_CONTEXT",
                    answer="",
                    model=generator.model,
                    from_cache=False,
                    stop_reason="",
                    cost_usd=None,
                    paid_usd=0.0,
                    seconds=0.0,
                    input_tokens=0,
                    output_tokens=0,
                    context_tokens=0,
                    blocks=(),
                    expected_files_in_context=tuple(False for _ in question.expected_files),
                    place_in_context=False,
                    citations=(),
                    uncited=False,
                    points_mentioned=tuple(False for _ in note.points),
                    points_in_context=tuple(False for _ in note.points),
                )
            )
        else:
            answer = answer_question(
                question.question,
                pack,
                generator,
                params=params,
                cache=tools.answer_cache,
                log=tools.answer_log,
                guard=tools.guard,
                keep_cut=True,
            )
            context = pack.render(numbered=True)
            item = JudgeItem(
                question=question.question,
                points=tuple(point.point for point in note.points),
                context=context,
                status=answer.status,
                answer=answer.text,
                project=tools.project,
            )
            judgements = []
            for position, spec in enumerate(judges):
                for repeat in range(1, (spec.repeats if position == 0 else 1) + 1):
                    judgements.append(_judge_once(item, spec, repeat, tools))
            files = {part.path for part in pack.parts}
            names = named_identifiers(answer.text)
            records.append(
                AnswerRecord(
                    **base,
                    status=answer.status,
                    answer=answer.text,
                    model=answer.model,
                    from_cache=answer.from_cache,
                    stop_reason=answer.stop_reason,
                    cost_usd=answer.cost_usd,
                    paid_usd=answer.paid_usd,
                    seconds=answer.seconds,
                    input_tokens=answer.usage.prompt_tokens,
                    output_tokens=answer.usage.output_tokens,
                    context_tokens=pack.tokens,
                    blocks=tuple(
                        BlockRecord(p.path, p.start_line, p.end_line, p.names, p.score)
                        for p in pack.parts
                    ),
                    expected_files_in_context=tuple(f in files for f in question.expected_files),
                    place_in_context=_place_in_pack(pack, question),
                    citations=tuple(
                        CitationRecord(c.citation.text, c.valid, c.reason) for c in answer.citations
                    ),
                    uncited=answer.uncited,
                    points_mentioned=points_mentioned(answer.text, note),
                    judgements=tuple(judgements),
                    points_in_context=_points_in_pack(pack, note),
                    identifiers=len(names),
                    identifiers_in_context=sum(_in_context(name, context) for name in names),
                )
            )
        if on_question is not None:
            on_question(number, len(questions))
    return records


def section_to_data(section: AnswerSection) -> dict[str, Any]:
    return asdict(section)


def _judgement(data: dict[str, Any]) -> JudgementRecord:
    return JudgementRecord(
        judge=data["judge"],
        repeat=data["repeat"],
        scores=data["scores"],
        reasons=data["reasons"],
        paid_usd=data["paid_usd"],
        from_cache=data["from_cache"],
    )


def _record(data: dict[str, Any]) -> AnswerRecord:
    fields = dict(data)
    fields["blocks"] = tuple(
        BlockRecord(b["path"], b["start_line"], b["end_line"], tuple(b["names"]), b["score"])
        for b in data["blocks"]
    )
    fields["citations"] = tuple(CitationRecord(**c) for c in data["citations"])
    fields["judgements"] = tuple(_judgement(j) for j in data["judgements"])
    for name in (
        "expected_files_in_context",
        "points_mentioned",
        "expected_files",
        "points_in_context",
    ):
        fields[name] = tuple(data.get(name, ()))
    return AnswerRecord(**fields)


def section_from_data(data: dict[str, Any]) -> AnswerSection:
    """The answer part of a saved run (`KeyError` or `TypeError` when it is not one)."""
    return AnswerSection(
        model=data["model"],
        judges=tuple(data["judges"]),
        repeats=data["repeats"],
        settings=data["settings"],
        records=tuple(_record(r) for r in data["records"]),
    )


__all__ = [
    "AnswerRecord",
    "AnswerSection",
    "BlockRecord",
    "CitationRecord",
    "JudgeSpec",
    "JudgementRecord",
    "SpendLimitError",
    "Tools",
    "cause_of",
    "evaluate_answers",
    "section_from_data",
    "section_to_data",
]
