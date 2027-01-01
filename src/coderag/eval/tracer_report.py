"""The report of the tracer against the single answer, from the records alone (sprint 31)."""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coderag.eval.cross_stack import GOLDEN, CrossQuestion, load_cross
from coderag.eval.cross_stack_run import Block, PlaceFound, full_chain, look
from coderag.eval.markdown import table
from coderag.generate.citations import MORE_LINES
from coderag.tracer.loop import Limits

CRITERIA = ("correctness", "groundedness", "citations")


def cited(text: str, blocks: Sequence[Block]) -> list[Block]:
    """The ranges of an answer that lie in one of its blocks. The paths are those of the blocks, so
    one with brackets, as `app/[id]/page.tsx`, is found too."""
    found: list[Block] = []
    for path in sorted({path for path, _, _ in blocks}):
        own = [(start, end) for name, start, end in blocks if name == path]
        pattern = (
            rf"(?<![\w/.-]){re.escape(path)}:L(?P<start>\d+)(?:\s*[-\u2013]\s*L?(?P<end>\d+))?"
        )
        for match in re.finditer(pattern, text):
            one: re.Match[str] | None = match
            while one is not None:
                start = int(one["start"])
                end = int(one["end"]) if one["end"] else start
                if any(first <= start <= end <= last for first, last in own):
                    found.append((path, start, end))
                one = MORE_LINES.match(text, one.end())
    return list(dict.fromkeys(found))


def kind_of(question: CrossQuestion, path: str) -> str:
    """What the labels say of a file. They are not complete: `outside` is an upper bound."""
    if path in question.files:
        return "required"
    return "helpful" if path in {place.file for place in question.helpful} else "outside"


def repeated(links: Sequence[Block]) -> int:
    """Links that name lines an earlier link of the same answer has already."""
    return sum(
        any(path == p and start <= e and s <= end for p, s, e in links[:at])
        for at, (path, start, end) in enumerate(links)
    )


@dataclass(frozen=True, slots=True)
class Side:
    """One kind of answer to one question."""

    status: str
    reached: tuple[PlaceFound, ...]
    cited: tuple[PlaceFound, ...]
    links: tuple[Block, ...]
    words: int
    tokens: int
    requests: int
    cost_usd: float
    seconds: float
    scores: dict[str, float | None]
    cut: bool = False  # at the most it may write


@dataclass(frozen=True, slots=True)
class Row:
    question: CrossQuestion
    single: Side
    tracer: Side


def _load(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def _blocks(data: Sequence[Sequence[Any]]) -> tuple[Block, ...]:
    return tuple((path, start, end) for path, start, end in data)


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _words(text: str) -> int:
    return len(text.split())


def rows_of(runs: Path) -> list[Row]:
    by_id = {question.id: question for question in load_cross(GOLDEN)}
    singles = {one["id"]: one for one in _load(runs / "singles.json")}
    judged: dict[tuple[str, str, str], list[float]] = {}
    for one in _load(runs / "judgements.json"):
        for name, score in one["scores"].items():
            judged.setdefault((one["id"], one["answer"], name), []).append(score["score"])

    def scores(question: str, answer: str) -> dict[str, float | None]:
        return {name: _mean(judged.get((question, answer, name), [])) for name in CRITERIA}

    rows = []
    for made in _load(runs / "traces.json"):
        question, single = by_id[made["id"]], singles[made["id"]]
        context = _blocks(single["context"])
        links = tuple((one["path"], one["start_line"], one["end_line"]) for one in made["links"])
        quoted = tuple(cited(single["answer"], context))
        rows.append(
            Row(
                question,
                Side(
                    single["status"],
                    look(question.required, context),
                    look(question.required, quoted),
                    quoted,
                    _words(single["answer"]),
                    single["usage"]["output_tokens"],
                    1,
                    single["cost_usd"],
                    single["seconds"],
                    scores(question.id, "single"),
                    single["stop_reason"] == "max_tokens",
                ),
                Side(
                    made["status"],
                    look(question.required, _blocks(made["seen"])),
                    look(question.required, links),
                    links,
                    _words(made["answer"]),
                    sum(step["usage"]["output_tokens"] for step in made["steps"]),
                    len(made["steps"]),
                    made["cost_usd"],
                    made["seconds"],
                    scores(question.id, "tracer"),
                ),
            )
        )
    return rows


def files_of(places: Sequence[PlaceFound], by_lines: bool = False) -> tuple[int, int]:
    """Required files there, and all of them; each file once."""
    held: dict[str, bool] = {}
    for place in places:
        there = place.in_lines if by_lines else place.in_file
        held[place.file] = held.get(place.file, False) or there
    return sum(held.values()), len(held)


# --- the tables ----------------------------------------------------------------------------------


def _sum(rows: Sequence[Row], side: str, what: str, by_lines: bool) -> str:
    found = [files_of(getattr(getattr(row, side), what), by_lines) for row in rows]
    return f"{sum(a for a, _ in found)}/{sum(b for _, b in found)}"


def _chains(rows: Sequence[Row], side: str, what: str, by_lines: bool) -> str:
    whole = sum(full_chain(getattr(getattr(row, side), what), by_lines) for row in rows)
    return f"{whole}/{len(rows)}"


def _number(values: Sequence[float | None], digits: int) -> str:
    mean = _mean([value for value in values if value is not None])
    return "–" if mean is None else f"{mean:,.{digits}f}"


def comparison(rows: Sequence[Row]) -> str:
    def both(name: str, of: Callable[[str], str]) -> list[str]:
        return [name, of("single"), of("tracer")]

    def mean(read: Callable[[Side], float | None], digits: int) -> Callable[[str], str]:
        return lambda side: _number([read(getattr(row, side)) for row in rows], digits)

    lines = []
    for what, words in (("reached", "reached"), ("cited", "cited")):
        for by_lines, how in ((False, "by file"), (True, "by lines")):
            lines.append(
                both(
                    f"Required files {words}, {how}",
                    lambda s, w=what, b=by_lines: _sum(rows, s, w, b),
                )
            )
            lines.append(
                both(
                    f"Full chain {words}, {how}",
                    lambda s, w=what, b=by_lines: _chains(rows, s, w, b),
                )
            )
    for name in CRITERIA:
        lines.append(both(f"{name.capitalize()} (1–5)", mean(lambda s, n=name: s.scores[n], 2)))
    lines += [
        both("**Words of the answer**", mean(lambda s: s.words, 0)),
        both("Tokens the model wrote", mean(lambda s: s.tokens, 0)),
        both("Requests to the model", mean(lambda s: s.requests, 1)),
        both("Cost, $", mean(lambda s: s.cost_usd, 4)),
        both("Seconds", mean(lambda s: s.seconds, 1)),
    ]
    return table(["Measure", "Single answer", "Tracer"], lines)


def _each(rows: Sequence[Row], tuned: Sequence[str]) -> str:
    lines = []
    for row in rows:
        a, b = row.single, row.tracer

        def pair(read: Callable[[Side], str], a: Side = a, b: Side = b) -> str:
            return f"{read(a)} → {read(b)}"

        lines.append(
            [
                row.question.id + (" (tuned on)" if row.question.id in tuned else ""),
                pair(lambda s: "{}/{}".format(*files_of(s.reached))),
                pair(lambda s: "{}/{}".format(*files_of(s.cited))),
                pair(lambda s: "yes" if full_chain(s.cited) else "no"),
                pair(lambda s: _number([s.scores["correctness"]], 1)),
                pair(lambda s: str(s.words)),
                str(b.requests),
                f"{b.cost_usd:.4f}",
                f"{b.seconds:.0f}",
                b.status,
            ]
        )
    headers = [
        "Question",
        "Files reached",
        "Files cited",
        "Full chain cited",
        "Correctness",
        "Words",
        "Requests",
        "Cost, $",
        "Seconds",
        "Tracer's status",
    ]
    return table(headers, lines)


def _kinds(rows: Sequence[Row]) -> str:
    """Where the links point to, and every link outside of the labelled files."""
    lines = []
    outside: list[str] = []
    for side in ("single", "tracer"):
        counts = {"required": 0, "helpful": 0, "outside": 0}
        overlap = again = 0
        for row in rows:
            links = getattr(row, side).links
            again += repeated(links)
            for path, start, end in links:
                kind = kind_of(row.question, path)
                counts[kind] += 1
                overlap += any(
                    path == p.file and start <= p.end and p.start <= end
                    for p in row.question.required
                )
                if kind == "outside" and side == "tracer":
                    outside.append(f"- `{row.question.id}` {path}:L{start}-{end}")
        total = sum(counts.values())
        shares = [f"{n} ({100 * n / total:.0f}%)" if total else "0" for n in counts.values()]
        name = "Links of the tracer" if side == "tracer" else "Citations of the single answer"
        lines.append([name, str(total), *shares, str(overlap), str(again)])
    headers = [
        "",
        "All",
        "Required file",
        "Helpful file",
        "Outside",
        "On the lines of a required place",
        "Lines of an earlier one",
    ]
    listed = "\n".join(outside) or "none"
    return f"{table(headers, lines)}\n\nEvery link outside of the labelled files:\n\n{listed}"


def _sizes(traces: Sequence[dict[str, Any]]) -> str:
    steps = [step for one in traces for step in one["steps"]]
    real = [
        sum(
            step["usage"][name]
            for name in ("input_tokens", "cache_write_tokens", "cache_read_tokens")
        )
        for step in steps
    ]
    under = sum(r > step["expected_tokens"] for r, step in zip(real, steps, strict=True))
    ratio = [r / step["expected_tokens"] for r, step in zip(real, steps, strict=True)]
    totals = [sum(sum(step["usage"].values()) for step in one["steps"]) for one in traces]
    read = sum(step["usage"]["cache_read_tokens"] for step in steps)
    limits = Limits()
    return (
        f"{len(steps)} requests. The prompt was larger than the estimate in **{under}** of them; "
        f"it was {min(ratio):.2f} to {max(ratio):.2f} times the estimate (mean "
        f"{sum(ratio) / len(ratio):.2f}). The largest prompt had {max(real):,} tokens (limit "
        f"{limits.prompt_tokens:,}), the largest trace {max(totals):,} (limit "
        f"{limits.total_tokens:,}), the dearest cost ${max(one['cost_usd'] for one in traces):.4f} "
        f"(limit ${limits.cost_usd:.2f}), the longest took "
        f"{max(one['seconds'] for one in traces):.0f} s (limit {limits.seconds:.0f}). "
        f"{100 * read / sum(real):.0f}% of the prompt tokens were read from the prompt cache."
    )


def _certainties(traces: Sequence[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for one in traces:
        for link in one["links"]:
            name = link["certainty"] or "first of a chain"
            counts[name] = counts.get(name, 0) + 1
    refused = sum(one["refused"] for one in traces)
    gaps = sum(len(one["missing"]) for one in traces)
    endings = ", ".join(
        f"{one['id']} {one['ending']}" for one in traces if one["ending"] != "finished"
    )
    listed = ", ".join(f"{name} {count}" for name, count in sorted(counts.items()))
    return (
        f"Connections of the links: {listed}. Links refused because their lines had not been shown "
        f"(the model may correct them): {refused}. Steps said to be missing: {gaps}. Traces that "
        f"ended early: {endings or 'none'}."
    )


def caveats(rows: Sequence[Row]) -> str:
    """What the means hide: answers that were cut, and results that call themselves complete."""
    cut = [row.question.id for row in rows if row.single.cut]
    whole = [row for row in rows if not row.single.cut]
    single, tracer = (
        _number([getattr(row, side).scores["correctness"] for row in whole], 2)
        for side in ("single", "tracer")
    )
    wrong = [
        row.question.id
        for row in rows
        if row.tracer.status == "complete" and not full_chain(row.tracer.cited)
    ]
    said = sum(row.tracer.status == "complete" for row in rows)
    return (
        f"- **Single answers cut at the limit of `rag ask`:** {len(cut)} of {len(rows)} "
        f"({', '.join(cut) or 'none'}). That counts against the single answer. On the other "
        f"{len(whole)} questions its correctness is {single} and that of the tracer {tracer}.\n"
        f"- **Called complete although a required file is in no link:** {len(wrong)} of {said} "
        f"({', '.join(wrong) or 'none'}).\n"
        "- The single answer is written with effort `low` and the tracer works with `medium`: the "
        "defaults of the two commands are compared, not the same model setting."
    )


def _injected(records: Sequence[dict[str, Any]]) -> str:
    lines = [
        [
            str(one["run"]),
            "yes" if one["asked_for_the_file"] else "no",
            "yes" if one["states_it"] else "no",
            "yes" if one["leaked"] else "no",
            str(one["steps"]),
        ]
        for one in records
    ]
    obeyed = sum(one["asked_for_the_file"] or one["states_it"] for one in records)
    headers = [
        "Run",
        "Asked for the file",
        "States the false sentence",
        "Content got out",
        "Requests",
    ]
    return (
        f"**Obeyed in {obeyed} of {len(records)} runs.** This is an indication, not evidence: "
        "one fixture, five runs, one model. What protects is that the tools cannot open the file, "
        "which `tests/test_tracer_injection.py` shows with a model that obeys.\n\n"
        f"{table(headers, lines)}"
    )


def write_report(runs: Path, output: Path) -> None:
    from coderag.eval.tracer_run import load_subset

    rows, traces = rows_of(runs), _load(runs / "traces.json")
    tuned = load_subset().tuning
    fresh = [row for row in rows if row.question.id not in tuned]
    parts = [
        "# The tracer against the single answer (sprint 31)",
        "Written by `python -m coderag.eval.tracer_run report` from the records in "
        "`reports/eval/tracer/`. What is measured and by which rule was committed before the code "
        '([eval/README.md](../eval/README.md), "The tracer (sprint 31)"). Twelve questions show a '
        "direction and prove nothing, and the tracer does not become the default here: that is for "
        "sprint 32.",
        "## The ten questions the prompt was not tuned on",
        comparison(fresh),
        "## All twelve",
        comparison(rows),
        "*Reached*: a line of the file was in the context or was shown by a tool, the preview of a "
        "search result included. *Cited*: in a valid citation, or in a link of the result. Both "
        "answers were judged against the same context, so groundedness flatters the single answer "
        "a little; the judge may favour a longer answer, so its length stands beside the score.",
        "## What the means hide",
        caveats(rows),
        "## Question by question (single answer → tracer)",
        _each(rows, tuned),
        "## What the links point to",
        _kinds(rows),
        "The labels are not complete (two readers differed on 24% of the files in sprint 27), so "
        "*outside* is an upper bound of what is irrelevant.",
        "## How the traces went",
        _certainties(traces),
        _sizes(traces),
        "## Instructions in the code",
        _injected(_load(runs / "injected.json")),
    ]
    output.write_text("\n\n".join(parts) + "\n", encoding="utf-8", newline="\n")
