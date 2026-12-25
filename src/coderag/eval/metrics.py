"""The retrieval measures of the evaluation harness (S11).

Every question is judged on the ranked chunks the search returned (`eval.retrieval.judge`) and
reduced to an `Outcome`: for each expected file, the rank of its first chunk (or None), and the
rank of the first chunk at an expected place. The measures are computed from outcomes only, so a
saved run (`eval.run`) gives the same numbers as the run that made it.

- **hit@k**: the share of questions with a chunk of at least one expected file in the top k.
- **recall@k**: the mean, over questions, of the share of the expected files that have a chunk in
  the top k. For a question with one expected file it equals its hit; with several it says how
  much of the answer came back.
- **MRR**: the mean of 1 / (rank of the first chunk of any expected file); 0 when there is none.
  The search is asked for `DEPTH` results, so a rank beyond it counts as 0.
- **place hit@DEPTH**: the share of questions with a chunk that overlaps an expected line range
  (or, without line ranges, is an expected symbol) in the top `DEPTH`.
"""

from collections import Counter
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass

from coderag.eval.golden import GoldenQuestion
from coderag.scan import is_test_path

DEPTH = 10  # how many results every question is asked for
CUTOFFS = (5, 10)  # the ks of hit@k and recall@k; none above DEPTH

SOURCE = "source"  # every expected file is code of the project
TESTS = "tests"  # every expected file is a test file
MIXED = "mixed"
SOURCES = (SOURCE, TESTS, MIXED)


def answer_source(expected_files: Sequence[str]) -> str:
    """Whether the answer is in the source, in the tests, or in both."""
    tests = [is_test_path(path) for path in expected_files]
    if all(tests):
        return TESTS
    if not any(tests):
        return SOURCE
    return MIXED


@dataclass(frozen=True, slots=True)
class Outcome:
    """How one question went."""

    id: str
    type: str
    source: str
    file_ranks: tuple[int | None, ...]  # one per expected file: rank of its first chunk
    place_rank: int | None

    @property
    def files_expected(self) -> int:
        return len(self.file_ranks)

    @property
    def file_rank(self) -> int | None:
        """Rank of the first chunk of any expected file."""
        ranks = [rank for rank in self.file_ranks if rank is not None]
        return min(ranks) if ranks else None

    def files_in_top(self, k: int) -> int:
        return sum(1 for rank in self.file_ranks if rank is not None and rank <= k)

    def hit(self, k: int) -> bool:
        return self.files_in_top(k) > 0

    def recall(self, k: int) -> float:
        return self.files_in_top(k) / len(self.file_ranks)

    @property
    def reciprocal_rank(self) -> float:
        return 1 / self.file_rank if self.file_rank else 0.0


def outcome_of(
    question: GoldenQuestion,
    file_ranks: Sequence[int | None],
    place_rank: int | None,
) -> Outcome:
    """The outcome of a question, from the ranks the judge found."""
    if len(file_ranks) != len(question.expected_files):
        raise ValueError(f"{question.id}: one rank is needed for each expected file")
    return Outcome(
        id=question.id,
        type=question.type.value,
        source=answer_source(question.expected_files),
        file_ranks=tuple(file_ranks),
        place_rank=place_rank,
    )


@dataclass(frozen=True, slots=True)
class Metrics:
    questions: int
    hits: Sequence[int]  # hit count at each cutoff (CUTOFFS order)
    recalls: Sequence[float]  # recall@k at each cutoff
    mrr: float
    places: int  # questions with an expected place in the top DEPTH

    def hit_rate(self, k: int) -> float:
        return self.hits[CUTOFFS.index(k)] / self.questions if self.questions else 0.0

    def hit_count(self, k: int) -> int:
        return self.hits[CUTOFFS.index(k)]

    def recall(self, k: int) -> float:
        return self.recalls[CUTOFFS.index(k)]


def measure(outcomes: Sequence[Outcome]) -> Metrics:
    """The measures of a set of outcomes (an empty set gives zeros)."""
    total = len(outcomes)
    return Metrics(
        questions=total,
        hits=tuple(sum(1 for o in outcomes if o.hit(k)) for k in CUTOFFS),
        recalls=tuple(
            sum(o.recall(k) for o in outcomes) / total if total else 0.0 for k in CUTOFFS
        ),
        mrr=sum(o.reciprocal_rank for o in outcomes) / total if total else 0.0,
        places=sum(1 for o in outcomes if o.place_rank is not None),
    )


def breakdown(
    outcomes: Sequence[Outcome], key: Callable[[Outcome], Hashable], order: Sequence[Hashable]
) -> list[tuple[Hashable, Metrics]]:
    """The measures of each group of outcomes, groups in `order`; groups without questions are
    left out."""
    counts = Counter(key(o) for o in outcomes)
    return [
        (group, measure([o for o in outcomes if key(o) == group]))
        for group in order
        if counts[group]
    ]
