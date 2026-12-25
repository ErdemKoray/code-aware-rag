"""The golden questions asked of one way of searching, and where the expected places rank (S08-S11).

`evaluate` asks every question of a search function (the dense channel, the sparse one, later a
fusion of the two) and `judge` says where the expected files and places are among the ranked
hits. Nothing here tries to improve the result: it is the number later sprints have to beat. The
measures are in `eval.metrics`, the saved runs in `eval.run`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from coderag.eval.golden import GoldenQuestion
from coderag.eval.metrics import DEPTH
from coderag.index.store import Hit

Search = Callable[[str], Sequence[Hit]]  # a question in, the ranked chunks out


@dataclass(frozen=True, slots=True)
class QuestionResult:
    question: GoldenQuestion
    hits: tuple[Hit, ...]
    file_rank: int | None  # rank (1-based) of the first chunk of an expected file
    files_found: int  # how many of the expected files have a chunk in the top k
    place_rank: int | None  # rank of the first chunk that holds an expected symbol or line range
    file_ranks: tuple[int | None, ...] = ()  # per expected file: rank of its first chunk

    @property
    def found(self) -> bool:
        return self.file_rank is not None


def _holds_expected_place(hit: Hit, question: GoldenQuestion) -> bool:
    for lines in question.expected_lines:
        if hit.path == lines.file and hit.start_line <= lines.end and lines.start <= hit.end_line:
            return True
    if question.expected_lines or hit.qualified_name is None:
        return False
    return f"{hit.path}::{hit.qualified_name}" in question.expected_symbols


def judge(question: GoldenQuestion, hits: Sequence[Hit]) -> QuestionResult:
    """Where the expected files and places are among the ranked hits."""
    wanted = set(question.expected_files)
    file_rank = next((r for r, h in enumerate(hits, 1) if h.path in wanted), None)
    place_rank = next(
        (r for r, h in enumerate(hits, 1) if _holds_expected_place(h, question)), None
    )
    first: dict[str, int] = {}
    for rank, hit in enumerate(hits, 1):
        first.setdefault(hit.path, rank)
    return QuestionResult(
        question=question,
        hits=tuple(hits),
        file_rank=file_rank,
        files_found=len({h.path for h in hits} & wanted),
        place_rank=place_rank,
        file_ranks=tuple(first.get(file) for file in question.expected_files),
    )


def evaluate(
    questions: Sequence[GoldenQuestion],
    search: Search,
    on_question: Callable[[int, int], None] | None = None,
) -> list[QuestionResult]:
    """Ask every question of `search` (which returns up to `DEPTH` hits) and judge the answers."""
    results = []
    for number, question in enumerate(questions, start=1):
        hits = list(search(question.question))[:DEPTH]
        results.append(judge(question, hits))
        if on_question is not None:
            on_question(number, len(questions))
    return results
