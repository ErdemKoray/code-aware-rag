"""How much of the answer the context holds, with and without the graph (S14).

The search measures of `eval.metrics` say where the expected files rank among ten results. A
language model is not given ten results but a *context*: the first results, what the graph adds
to them, packed into a token budget. What matters there is which of the expected files are in the
context at all, so the measure is file-level and does not look at order:

- **context recall**: the mean, over questions, of the share of the expected files that have a
  block in the context (the recall@10 of the search, for a context made of the first ten results
  with nothing added);
- **context hit**: the share of questions with at least one expected file in the context;
- **gained**: expected files in the context that none of the search results it was made from has;
  these are what the graph brought;
- **noise**: the tokens of the blocks the graph added in files that are not expected files, as a
  share of the context (a proxy: an unexpected file can still be useful to a reader, the golden
  set only names the files its question needs).
"""

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from coderag.context.build import ContextParams, build_context
from coderag.context.expand import ExpandParams
from coderag.context.pack import Pack
from coderag.embed.tokens import budget_tokens
from coderag.eval.golden import GoldenQuestion, QuestionType
from coderag.eval.markdown import table
from coderag.eval.metrics import SOURCES, answer_source
from coderag.graph.related import RELATIONS
from coderag.index.store import ChunkStore, Hit


@dataclass(frozen=True, slots=True)
class ContextOutcome:
    id: str
    type: str
    source: str
    expected: tuple[str, ...]
    files: tuple[str, ...]  # files with a block in the context
    seed_files: tuple[str, ...]  # files of the search results the context was made from
    tokens: int
    blocks: int
    added_blocks: int  # blocks that hold nothing but what the graph added
    noise_tokens: int  # tokens of those in files that are not expected
    left_out: int  # chunks that did not fit the budget

    @property
    def found(self) -> tuple[str, ...]:
        return tuple(file for file in self.expected if file in self.files)

    @property
    def gained(self) -> tuple[str, ...]:
        return tuple(file for file in self.found if file not in self.seed_files)

    @property
    def recall(self) -> float:
        return len(self.found) / len(self.expected)

    @property
    def hit(self) -> bool:
        return bool(self.found)


def outcome_of(
    question: GoldenQuestion, results: Sequence[Hit], pack: Pack, seeds: int
) -> ContextOutcome:
    used = list(results[:seeds])
    expected = set(question.expected_files)
    added = [part for part in pack.parts if part.priority >= len(used)]
    noise = sum(budget_tokens(part.render()) for part in added if part.path not in expected)
    return ContextOutcome(
        id=question.id,
        type=question.type.value,
        source=answer_source(question.expected_files),
        expected=question.expected_files,
        files=pack.files,
        seed_files=tuple(dict.fromkeys(hit.path for hit in used)),
        tokens=pack.tokens,
        blocks=len(pack.parts),
        added_blocks=len(added),
        noise_tokens=noise,
        left_out=len(pack.left_out),
    )


@dataclass(frozen=True, slots=True)
class ContextMetrics:
    questions: int
    recall: float
    hits: int
    mean_tokens: float
    max_tokens: int
    mean_blocks: float
    noise_share: float  # noise tokens / all tokens
    gained: int  # expected files only the graph brought, over all questions


def measure_context(outcomes: Sequence[ContextOutcome]) -> ContextMetrics:
    total = len(outcomes)
    tokens = sum(o.tokens for o in outcomes)
    return ContextMetrics(
        questions=total,
        recall=sum(o.recall for o in outcomes) / total if total else 0.0,
        hits=sum(1 for o in outcomes if o.hit),
        mean_tokens=tokens / total if total else 0.0,
        max_tokens=max((o.tokens for o in outcomes), default=0),
        mean_blocks=sum(o.blocks for o in outcomes) / total if total else 0.0,
        noise_share=sum(o.noise_tokens for o in outcomes) / tokens if tokens else 0.0,
        gained=sum(len(o.gained) for o in outcomes),
    )


def evaluate_context(
    questions: Sequence[GoldenQuestion],
    results: Mapping[str, Sequence[Hit]],
    graph: sqlite3.Connection,
    store: ChunkStore,
    params: ContextParams,
) -> list[ContextOutcome]:
    """The context of every question made with `params` from its search results."""
    outcomes = []
    for question in questions:
        hits = results[question.id]
        pack = build_context(hits, graph, store, params)
        outcomes.append(outcome_of(question, hits, pack, params.expand.seeds))
    return outcomes


def params_of(
    seeds: int,
    per_result: int,
    budget: int,
    relations: tuple[str, ...] = RELATIONS,
) -> ContextParams:
    return ContextParams(ExpandParams(seeds, per_result, relations), budget)


# --- the report ---------------------------------------------------------------------------------


def _row(label: str, m: ContextMetrics) -> list[str]:
    return [
        label,
        f"{m.recall:.3f}",
        f"{m.hits}/{m.questions}",
        f"{m.mean_tokens:.0f}",
        str(m.max_tokens),
        f"{m.mean_blocks:.1f}",
        f"{100 * m.noise_share:.1f}%",
        str(m.gained),
    ]


_HEAD = ["Context", "Recall", "Hit", "Tokens (mean)", "Tokens (max)", "Blocks", "Noise", "Gained"]


def _groups(
    base: Sequence[ContextOutcome], grown: Sequence[ContextOutcome], key: Callable, order: Sequence
) -> str:
    rows = []
    for group in order:
        b = [o for o in base if key(o) == group]
        g = [o for o in grown if key(o) == group]
        if not b:
            continue
        mb, mg = measure_context(b), measure_context(g)
        rows.append(
            [
                str(group),
                str(len(b)),
                f"{mb.recall:.3f} -> {mg.recall:.3f}",
                f"{mb.hits} -> {mg.hits}",
                f"{mb.mean_tokens:.0f} -> {mg.mean_tokens:.0f}",
                f"{100 * mg.noise_share:.1f}%",
            ]
        )
    return table(["Group", "Questions", "Recall", "Hit", "Tokens (mean)", "Noise"], rows)


HALVES = ("g01-g15", "g16-g30")


def _half(outcome: ContextOutcome) -> str:
    return HALVES[0] if int(outcome.id[1:]) <= 15 else HALVES[1]


def _short(text: str, size: int = 70) -> str:
    return text if len(text) <= size else text[: size - 3] + "..."


def render_context_report(
    questions: Sequence[GoldenQuestion],
    base: Sequence[ContextOutcome],
    grown: Sequence[ContextOutcome],
    chosen: ContextParams,
    grids: Mapping[str, str],
    rank_in_search: Mapping[str, Mapping[str, int | None]],
    target: float = 0.8,
) -> str:
    """The markdown report: the context without and with the graph, by group, and the cases."""
    mb, mg = measure_context(base), measure_context(grown)
    by_id = {q.id: q for q in questions}
    lines = [
        "# Context evaluation: the first search results with and without the graph",
        "",
        f"{len(questions)} golden questions. The context of a question is made of its first "
        f"{chosen.expand.seeds} hybrid search results and, for each, up to "
        f"{chosen.expand.per_result} chunks the symbol graph adds, packed into "
        f"{chosen.budget} tokens (`rag context`). *Recall* is the mean share of the expected "
        "files that have a block in the context, *Hit* the questions with at least one, "
        "*Gained* the expected files only the graph brought, *Noise* the tokens the graph "
        "added in files that are not expected, as a share of the context. Without the graph the "
        "context is the same search results alone, so its recall is the recall@10 of the search "
        "when they all fit.",
        "",
        "## Summary",
        "",
        table(
            _HEAD,
            [_row("without the graph", measure_context(base)), _row("with the graph", mg)],
        ),
        "",
        f"Target: context recall >= {target:.0%}. With the graph: {mg.recall:.1%} "
        f"({'met' if mg.recall >= target else 'not met'}); without: {mb.recall:.1%}.",
        "",
        "### By question type",
        "",
        _groups(base, grown, lambda o: o.type, [t.value for t in QuestionType]),
        "",
        "### By where the answer is",
        "",
        _groups(base, grown, lambda o: o.source, SOURCES),
        "",
        "### By half of the golden set",
        "",
        "`g01`-`g15` are the questions of the first baselines, `g16`-`g30` were written later; a "
        "setting that helps both is less likely to be a trick of these questions.",
        "",
        _groups(base, grown, _half, HALVES),
    ]
    for title, text in grids.items():
        lines += ["", f"## {title}", "", text]
    gained = [(b, g) for b, g in zip(base, grown, strict=True) if g.recall > b.recall]
    lines += ["", f"## Questions where the graph brought expected files ({len(gained)})", ""]
    lines += [
        table(
            ["Id", "Type", "Recall", "Files only the graph brought", "Question"],
            [
                [
                    g.id,
                    g.type,
                    f"{b.recall:.2f} -> {g.recall:.2f}",
                    ", ".join(g.gained) or "-",
                    _short(by_id[g.id].question),
                ]
                for b, g in gained
            ],
            left=(0, 1, 3, 4),
        )
        if gained
        else "None."
    ]
    lost = [(b, g) for b, g in zip(base, grown, strict=True) if g.recall < b.recall]
    lines += ["", f"## Questions where the graph lost expected files ({len(lost)})", ""]
    lines += [
        table(
            ["Id", "Type", "Recall", "Files lost", "Chunks left out"],
            [
                [
                    g.id,
                    g.type,
                    f"{b.recall:.2f} -> {g.recall:.2f}",
                    ", ".join(f for f in b.found if f not in g.found),
                    str(g.left_out),
                ]
                for b, g in lost
            ],
            left=(0, 1, 3),
        )
        if lost
        else "None: no question lost a file to the graph (or to the budget it fills)."
    ]
    noisy = sorted(
        (g for g in grown if g.noise_tokens and not g.gained),
        key=lambda o: (-o.noise_tokens, o.id),
    )
    lines += [
        "",
        f"## Questions where the graph added noise and brought nothing ({len(noisy)})",
        "",
        "Blocks added in files that are not expected, in questions where the graph brought no "
        "expected file. The ten with the most noise tokens.",
        "",
    ]
    lines += [
        table(
            ["Id", "Type", "Noise tokens", "Share of context", "Added blocks"],
            [
                [
                    o.id,
                    o.type,
                    str(o.noise_tokens),
                    f"{100 * o.noise_tokens / o.tokens:.0f}%" if o.tokens else "0%",
                    str(o.added_blocks),
                ]
                for o in noisy[:10]
            ],
            left=(0, 1),
        )
        if noisy
        else "None."
    ]
    missing = [g for g in grown if g.recall < 1]
    lines += [
        "",
        f"## Expected files still missing from the context ({len(missing)} questions)",
        "",
    ]
    lines += [
        "Where each missing file ranks in the first 50 hybrid results of its question "
        "('-' when it is not among them).",
        "",
        table(
            ["Id", "Type", "Recall", "Missing file", "Rank in the search"],
            [
                [
                    o.id,
                    o.type,
                    f"{o.recall:.2f}",
                    file,
                    str(rank_in_search.get(o.id, {}).get(file) or "-"),
                ]
                for o in missing
                for file in o.expected
                if file not in o.found
            ],
            left=(0, 1, 3),
        ),
    ]
    return "\n".join(lines) + "\n"


# --- the grids and the whole report -------------------------------------------------------------

PER_RESULT_GRID = (0, 1, 2, 3, 4, 6, 8)
BUDGET_GRID = (4_000, 8_000, 16_000)
SEEDS_GRID = (3, 5, 10, 15, 20)


def build_grids(
    questions: Sequence[GoldenQuestion],
    results: Mapping[str, Sequence[Hit]],
    graph: sqlite3.Connection,
    store: ChunkStore,
    chosen: ContextParams,
) -> dict[str, str]:
    """The context recall for other settings than the chosen, as markdown tables."""

    def run(seeds: int, per_result: int, budget: int, relations=RELATIONS) -> ContextMetrics:
        params = params_of(seeds, per_result, budget, relations)
        return measure_context(evaluate_context(questions, results, graph, store, params))

    seeds = chosen.expand.seeds
    rows = []
    for per_result in PER_RESULT_GRID:
        row = [str(per_result)]
        for budget in BUDGET_GRID:
            m = run(seeds, per_result, budget)
            row.append(f"{m.recall:.3f} / {m.mean_tokens:.0f} / {100 * m.noise_share:.0f}%")
        rows.append(row)
    heads = ["Chunks added per result"] + [f"{b} tokens" for b in BUDGET_GRID]
    grids = {
        f"Chunks added per result and the budget ({seeds} results)": (
            "Each cell: context recall / mean tokens / noise share.\n\n" + table(heads, rows)
        )
    }
    rows = []
    for count in SEEDS_GRID:
        cells = [str(count)]
        for per_result in (0, chosen.expand.per_result):
            m = run(count, per_result, chosen.budget)
            cells.append(f"{m.recall:.3f} / {m.mean_tokens:.0f}")
        rows.append(cells)
    grids[
        f"Results put in the context ({chosen.expand.per_result} added per result, "
        f"{chosen.budget} tokens)"
    ] = "Each cell: context recall / mean tokens.\n\n" + table(
        ["Results", "Without the graph", "With the graph"], rows
    )
    rows = []
    variants = [("all", RELATIONS)]
    variants += [(f"only {r}", (r,)) for r in RELATIONS]
    variants += [(f"all but {r}", tuple(x for x in RELATIONS if x != r)) for r in RELATIONS]
    for label, relations in variants:
        m = run(seeds, chosen.expand.per_result, chosen.budget, relations)
        rows.append(
            [label, f"{m.recall:.3f}", f"{m.hits}/{m.questions}", f"{m.mean_tokens:.0f}",
             f"{100 * m.noise_share:.1f}%", str(m.gained)]
        )  # fmt: skip
    grids["Which relations the graph is asked for"] = table(
        ["Relations", "Recall", "Hit", "Tokens (mean)", "Noise", "Gained"], rows
    )
    return grids


def rank_in_results(
    questions: Sequence[GoldenQuestion], results: Mapping[str, Sequence[Hit]]
) -> dict[str, dict[str, int]]:
    """For each question and expected file, the rank of its first chunk among the results."""
    ranks: dict[str, dict[str, int]] = {}
    for question in questions:
        first: dict[str, int] = {}
        for rank, hit in enumerate(results[question.id], start=1):
            first.setdefault(hit.path, rank)
        ranks[question.id] = {f: first[f] for f in question.expected_files if f in first}
    return ranks


def context_report(
    questions: Sequence[GoldenQuestion],
    results: Mapping[str, Sequence[Hit]],
    graph: sqlite3.Connection,
    store: ChunkStore,
    chosen: ContextParams,
    with_grids: bool = True,
) -> str:
    """Everything: the chosen context with and without the graph, the grids, the cases."""
    base_params = ContextParams(
        ExpandParams(chosen.expand.seeds, 0, chosen.expand.relations), chosen.budget
    )
    base = evaluate_context(questions, results, graph, store, base_params)
    grown = evaluate_context(questions, results, graph, store, chosen)
    grids = build_grids(questions, results, graph, store, chosen) if with_grids else {}
    return render_context_report(
        questions, base, grown, chosen, grids, rank_in_results(questions, results)
    )
