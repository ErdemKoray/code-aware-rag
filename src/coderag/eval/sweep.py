"""A small sweep of the fusion settings over the golden questions (S12).

The candidates of both channels are fetched once, `depth` deep, for every question; each setting
is then tried on them in memory (fusing is arithmetic), so a sweep of a hundred settings costs
nothing but the one fetch, and the query vectors come from the cache.

Thirty questions are few, so the sweep is built to resist choosing noise:

- **The objective is smooth**: `MRR + Recall@10`, both means over questions, instead of a count of
  questions that crossed a line.
- **A neighbourhood, not a point**: the score of a setting is the mean of its own objective and
  that of its neighbours (one step up and down each axis of the grid); a setting that is good
  only by itself loses to one on a plateau.
- **Two halves**: `g01`-`g15` (the questions of the earlier baselines) and `g16`-`g30` (written
  later, unseen by every earlier decision) are scored apart, and each half's best setting is
  tried on the other half.
"""

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import product

from coderag.eval.golden import GoldenQuestion
from coderag.eval.markdown import table
from coderag.eval.metrics import DEPTH, Metrics, Outcome, measure, outcome_of
from coderag.eval.retrieval import judge
from coderag.index.fusion import FusionParams, fuse
from coderag.index.store import Hit


@dataclass(frozen=True, slots=True)
class Candidates:
    """What the two channels returned for one question, best first."""

    question: GoldenQuestion
    dense: tuple[Hit, ...]
    sparse: tuple[Hit, ...]


def collect(
    questions: Sequence[GoldenQuestion],
    dense: Callable[[str, int], Sequence[Hit]],
    sparse: Callable[[str, int], Sequence[Hit]],
    depth: int,
    on_question: Callable[[int, int], None] | None = None,
) -> list[Candidates]:
    """Ask both channels (`search(question_text, limit)`) for `depth` hits per question."""
    found = []
    for number, question in enumerate(questions, start=1):
        found.append(
            Candidates(
                question,
                tuple(dense(question.question, depth)),
                tuple(sparse(question.question, depth)),
            )
        )
        if on_question is not None:
            on_question(number, len(questions))
    return found


def outcomes_of(candidates: Sequence[Candidates], params: FusionParams) -> list[Outcome]:
    """The outcomes of every question when its candidates are fused with `params`."""
    outcomes = []
    for item in candidates:
        fused = fuse(item.dense[: params.depth], item.sparse[: params.depth], params)[:DEPTH]
        result = judge(item.question, [f.hit for f in fused])
        outcomes.append(outcome_of(item.question, result.file_ranks, result.place_rank))
    return outcomes


def objective(metrics: Metrics) -> float:
    """What the sweep maximises: how early the answer comes plus how much of it comes."""
    return metrics.mrr + metrics.recall(10)


@dataclass(frozen=True, slots=True)
class Axes:
    """The values tried on each axis, in order (the neighbours of a value are its two sides)."""

    k: tuple[int, ...] = (3, 5, 10, 20, 40, 60, 100)
    sparse_weight: tuple[float, ...] = (0.25, 0.5, 0.75, 1.0, 1.5)  # the dense weight stays 1
    test_weight: tuple[float, ...] = (0.5, 0.7, 0.8, 0.9, 1.0)
    depth: int = 50

    def points(self) -> list[tuple[int, int, int]]:
        return list(
            product(
                range(len(self.k)), range(len(self.sparse_weight)), range(len(self.test_weight))
            )
        )

    def params(self, point: tuple[int, int, int]) -> FusionParams:
        i, j, n = point
        return FusionParams(
            k=self.k[i],
            dense_weight=1.0,
            sparse_weight=self.sparse_weight[j],
            test_weight=self.test_weight[n],
            depth=self.depth,
        )

    def neighbours(self, point: tuple[int, int, int]) -> list[tuple[int, int, int]]:
        sizes = (len(self.k), len(self.sparse_weight), len(self.test_weight))
        found = []
        for axis in range(3):
            for step in (-1, 1):
                moved = list(point)
                moved[axis] += step
                if 0 <= moved[axis] < sizes[axis]:
                    found.append((moved[0], moved[1], moved[2]))
        return found


@dataclass(frozen=True, slots=True)
class Scored:
    point: tuple[int, int, int]
    params: FusionParams
    metrics: Metrics  # all questions
    first: Metrics  # the first half of the questions
    second: Metrics  # the second half
    smooth: float  # objective, averaged with the neighbours'


def sweep(
    candidates: Sequence[Candidates],
    axes: Axes,
    halves: Callable[[GoldenQuestion], bool],
) -> list[Scored]:
    """Try every setting of the grid; `halves(question)` is True for the first half."""
    ids_first = {c.question.id for c in candidates if halves(c.question)}
    raw: dict[tuple[int, int, int], tuple[Metrics, Metrics, Metrics]] = {}
    for point in axes.points():
        outcomes = outcomes_of(candidates, axes.params(point))
        first = [o for o in outcomes if o.id in ids_first]
        second = [o for o in outcomes if o.id not in ids_first]
        raw[point] = (measure(outcomes), measure(first), measure(second))
    scored = []
    for point, (everything, first, second) in raw.items():
        around = [point, *axes.neighbours(point)]
        smooth = sum(objective(raw[p][0]) for p in around) / len(around)
        scored.append(Scored(point, axes.params(point), everything, first, second, smooth))
    return scored


PLATEAU = 0.01  # settings this close to the best smooth objective count as equally good
STANDARD_K = 60  # the k of the original RRF paper


def departure(params: FusionParams) -> float:
    """How far a setting is from plain RRF (k = 60, equal weights, test chunks as they are)."""
    return (
        abs(math.log(max(params.k, 1) / STANDARD_K))
        + abs(math.log(max(params.sparse_weight, 1e-9) / params.dense_weight))
        + abs(math.log(max(params.test_weight, 1e-9)))
    )


def choose(scored: Sequence[Scored]) -> Scored:
    """The setting to use: among those within `PLATEAU` of the best smooth objective, the one
    that departs least from plain RRF. A tuned value has to earn its distance from the default."""
    top = max(s.smooth for s in scored)
    plateau = [s for s in scored if s.smooth >= top - PLATEAU]
    return min(plateau, key=lambda s: (departure(s.params), s.point))


def best(scored: Iterable[Scored], key: Callable[[Scored], float]) -> Scored:
    """The setting with the highest `key`; ties go to the smaller grid point (a plain default)."""
    return max(scored, key=lambda s: (key(s), tuple(-i for i in s.point)))


# --- the report ---------------------------------------------------------------------------------


def _row(label: str, m: Metrics, extra: Sequence[str] = ()) -> list[str]:
    return [
        label,
        f"{m.mrr:.3f}",
        f"{m.recall(5):.3f}",
        f"{m.recall(10):.3f}",
        f"{m.hit_count(5)}",
        f"{m.hit_count(10)}",
        f"{objective(m):.3f}",
        *extra,
    ]


def _label(params: FusionParams) -> str:
    return (
        f"k={params.k} sparse={params.sparse_weight:g} test={params.test_weight:g}"
        f" depth={params.depth}"
    )


def render_sweep(
    candidates: Sequence[Candidates],
    scored: Sequence[Scored],
    axes: Axes,
    references: Mapping[str, Metrics],
    first_label: str,
    second_label: str,
    top: int = 12,
) -> str:
    """A markdown report of a sweep: references, the best settings, the shape of each axis and
    the check of one half against the other."""
    total = len(candidates)
    head = ["Setting", "MRR", "Recall@5", "Recall@10", "Hit@5", "Hit@10", "Objective"]
    ranked = sorted(scored, key=lambda s: (-s.smooth, s.point))
    lines = [
        "# Hybrid retrieval: sweep of the fusion settings",
        "",
        f"{total} golden questions, {candidates[0].question.id}-{candidates[-1].question.id}; "
        f"the candidates of each channel are the top {max(len(c.dense) for c in candidates)}. "
        "Objective = MRR + Recall@10 (both over all questions). *Smooth* is the objective "
        "averaged with the settings one step away on each axis of the grid; the settings are "
        "ranked by it, so a lone peak loses to a plateau. The dense weight is 1 throughout.",
        "",
        "## References",
        "",
        table(head, [_row(name, m) for name, m in references.items()]),
        "",
        f"## The {top} best settings by the smooth objective",
        "",
    ]
    rows = [
        _row(
            _label(s.params),
            s.metrics,
            [f"{s.smooth:.3f}", f"{objective(s.first):.3f}", f"{objective(s.second):.3f}"],
        )
        for s in ranked[:top]
    ]
    lines.append(
        table(
            [*head, "Smooth", f"Obj. {first_label}", f"Obj. {second_label}"],
            rows,
        )
    )
    lines += [
        "",
        "## The shape of each axis",
        "",
        "Mean objective over the grid with one value fixed.",
        "",
    ]
    for name, values, index in (
        ("k", axes.k, 0),
        ("Sparse weight", axes.sparse_weight, 1),
        ("Test weight", axes.test_weight, 2),
    ):
        marginal = []
        for position, value in enumerate(values):
            group = [s for s in scored if s.point[index] == position]
            marginal.append(
                [
                    f"{value:g}",
                    f"{sum(objective(s.metrics) for s in group) / len(group):.3f}",
                    f"{max(objective(s.metrics) for s in group):.3f}",
                ]
            )
        lines += [
            f"**{name}**",
            "",
            table([name, "Mean objective", "Best objective"], marginal),
            "",
        ]

    chosen = choose(scored)
    around = {s.point: s for s in scored}
    lines += [
        "## The setting chosen, and its neighbours",
        "",
        f"Among the settings within {PLATEAU:g} of the best smooth objective, the one nearest to "
        "plain RRF: "
        f"**{_label(chosen.params)}**. A setting is only worth using if the ones around it do "
        "about as well.",
        "",
    ]
    neighbour_rows = [_row("chosen: " + _label(chosen.params), chosen.metrics)]
    for point in axes.neighbours(chosen.point):
        neighbour = around[point]
        neighbour_rows.append(_row(_label(neighbour.params), neighbour.metrics))
    lines.append(table(head, neighbour_rows, left=(0,)))
    lines.append("")
    lines += ["## One half against the other", ""]
    check = []
    for name, key in (
        (f"best on {first_label}", lambda s: objective(s.first)),
        (f"best on {second_label}", lambda s: objective(s.second)),
        ("best on all (smooth)", lambda s: s.smooth),
    ):
        chosen = best(scored, key)
        check.append(
            [
                name,
                _label(chosen.params),
                f"{objective(chosen.first):.3f}",
                f"{objective(chosen.second):.3f}",
                f"{objective(chosen.metrics):.3f}",
            ]
        )
    lines.append(
        table(
            ["Chosen by", "Setting", f"Obj. {first_label}", f"Obj. {second_label}", "Obj. all"],
            check,
            left=(0, 1),
        )
    )
    lines.append("")
    return "\n".join(lines)
