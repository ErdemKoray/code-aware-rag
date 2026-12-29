"""How documentation should enter the context of a question (S23).

The candidates and the rule that chooses one are fixed in eval/README.md, committed before
anything was measured. `measure` applies the rule to the code golden sets and the documentation
set; `confirm` runs a candidate other than "off" once on the held-out questions (contexts only).
The repositories are the registered ones named fastapi and click; only question vectors that are
not cached yet are asked of Voyage.

    python -m coderag.eval.docs_context measure -o reports/docs_context.md
    python -m coderag.eval.docs_context confirm --candidate gate --margin 0.02
"""

import argparse
import sqlite3
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from qdrant_client import QdrantClient

from coderag.config import Settings
from coderag.context.build import ContextParams
from coderag.context.docs import DocsMode, gate_gap
from coderag.context.pack import Pack
from coderag.embed.base import Embedder
from coderag.embed.cache import CachedQueryEmbedder, QueryCache
from coderag.embed.tokens import estimate_tokens
from coderag.embed.voyage import VoyageEmbedder
from coderag.eval.docs_golden import DocQuestion, load_docs_golden, section_ranges
from coderag.eval.golden import GoldenQuestion, load_golden, symbol_spans
from coderag.eval.markdown import table
from coderag.graph.schema import open_graph
from coderag.index.fusion import FusionParams
from coderag.index.store import ChunkStore, connect
from coderag.repos import open_repo
from coderag.service.retrieval import Mode, retrieve_hits, retrieve_pack

REPOS = ("fastapi", "click")
CODE_SETS = {"fastapi": Path("eval/golden.jsonl"), "click": Path("eval/click.jsonl")}
DOCS_SET = Path("eval/docs.jsonl")
HELDOUT = Path("eval/heldout.jsonl")
MARGINS = tuple(round(step / 100, 2) for step in range(-10, 11))
FILE_HITS_NEEDED = 13
ORDER = {"gate": 0, "share": 1, "extra": 2}  # on a full tie, the one that adds less
DEPTH = 10  # of the retrieval measures of the documentation alone
# What the numbers of the documentation set cannot carry (details in eval/README.md).
LIMITATIONS = (
    "- **The writer of the documentation set was not blind to the project.** The tool the subagent "
    "ran in had loaded this project's `CLAUDE.md`, recent commit titles and excerpts of the "
    "owner's messages, with the plan for this set, into its session. They hold no question, code "
    "or result, and it said it did not use them; its tool calls were not read back. The results "
    "on these questions are worth less than those of a set written by someone who knew nothing.",
    "- The set is small (16 questions), and the candidate was chosen on it, so what it says about "
    "that candidate flatters it.",
)


@dataclass(frozen=True, slots=True)
class Candidate:
    mode: DocsMode
    margin: float = 0.0

    @property
    def label(self) -> str:
        return f"gate {self.margin:+.2f}" if self.mode == "gate" else self.mode


OFF = Candidate("off")
CANDIDATES = (OFF, *(Candidate("gate", m) for m in MARGINS), Candidate("share"), Candidate("extra"))


@dataclass(frozen=True, slots=True)
class Result:
    """What one candidate did on the code questions and the documentation questions."""

    candidate: Candidate
    losses: tuple[str, ...]  # code questions that lose an expected file or symbol "off" has
    changed: int  # code questions whose context text differs from that of "off"
    file_hits: int
    section_hits: int


def choose(results: Sequence[Result], needed: int = FILE_HITS_NEEDED) -> Candidate:
    """The rule of eval/README.md (steps 1 to 3)."""
    fitting = [r for r in results if r.candidate != OFF and not r.losses and r.file_hits >= needed]
    if not fitting:
        return OFF
    best = max(
        fitting,
        key=lambda r: (
            r.file_hits,
            r.section_hits,
            -r.changed,
            -ORDER[r.candidate.mode],
            r.candidate.margin,
        ),
    )
    return best.candidate


@dataclass(frozen=True, slots=True)
class Packs:
    """The contexts of one question: without documentation, with its share, with it on top."""

    off: Pack
    share: Pack
    extra: Pack
    gap: float | None  # see `context.docs.gate_gap`

    def of(self, candidate: Candidate) -> Pack:
        if candidate.mode == "gate":
            open_ = self.gap is not None and self.gap > candidate.margin
            return self.share if open_ else self.off
        return {"off": self.off, "share": self.share, "extra": self.extra}[candidate.mode]


def overlaps(pack: Pack, path: str, start: int, end: int) -> bool:
    return any(
        part.path == path and part.start_line <= end and start <= part.end_line
        for part in pack.parts
    )


def found(pack: Pack, question: GoldenQuestion, spans: dict[str, tuple[int, int]]) -> set[str]:
    """The expected files and symbols of a code question that the context holds."""
    held = {file for file in question.expected_files if file in pack.files}
    for symbol in question.expected_symbols:
        if overlaps(pack, symbol.partition("::")[0], *spans[symbol]):
            held.add(symbol)
    return held


def spans_of(question: GoldenQuestion, root: Path) -> dict[str, tuple[int, int]]:
    spans: dict[str, tuple[int, int]] = {}
    for symbol in question.expected_symbols:
        path, _, name = symbol.partition("::")
        spans[symbol] = symbol_spans((root / path).read_bytes())[name]
    return spans


def result_of(
    candidate: Candidate,
    code: Sequence[tuple[str, Packs, GoldenQuestion, dict[str, tuple[int, int]]]],
    documentation: Sequence[tuple[Packs, set[str], list[tuple[str, int, int]]]],
) -> Result:
    losses, changed = [], 0
    for name, packs, question, spans in code:
        made = packs.of(candidate)
        if found(packs.off, question, spans) - found(made, question, spans):
            losses.append(name)
        changed += made.render(numbered=True) != packs.off.render(numbered=True)
    file_hits = sum(
        1 for packs, files, _ in documentation if files & set(packs.of(candidate).files)
    )
    section_hits = sum(
        1
        for packs, _, sections in documentation
        if any(overlaps(packs.of(candidate), *section) for section in sections)
    )
    return Result(candidate, tuple(losses), changed, file_hits, section_hits)


# --- the repositories ------------------------------------------------------------------------


@dataclass(slots=True)
class Opened:
    settings: Settings
    code: ChunkStore
    docs: ChunkStore
    graph: sqlite3.Connection
    embedder: Embedder

    def packs(self, question: str) -> Packs:
        chosen = ContextParams.from_settings(self.settings)
        fusion = FusionParams.from_settings(self.settings)
        vector = self.embedder.embed_query(question)

        def pack(mode: DocsMode) -> Pack:
            made = retrieve_pack(
                self.code,
                self.embedder,
                self.graph,
                question,
                chosen,
                fusion,
                vector=vector,
                docs=self.docs,
                docs_mode=mode,
            )
            assert made is not None, question
            return made

        gap = gate_gap(self.code, self.docs, vector)
        return Packs(pack("off"), pack("share"), pack("extra"), gap)


@contextmanager
def opened(names: Sequence[str]) -> Iterator[dict[str, Opened]]:
    """The named repositories, over one client (they share the local Qdrant folder)."""
    base = Settings()
    client: QdrantClient | None = None
    caches: list[QueryCache] = []
    made: dict[str, Opened] = {}
    try:
        client = connect(base)
        for name in names:
            settings = open_repo(base, name)
            cache = QueryCache.open(settings.query_cache_path)
            caches.append(cache)
            embedder = CachedQueryEmbedder(
                cache,
                settings.voyage_model,
                settings.embedding_dim,
                lambda settings=settings: VoyageEmbedder.from_settings(settings),
            )
            stores = [
                ChunkStore(client, collection, embedder.dim, embedder.model)
                for collection in (settings.qdrant_collection, settings.docs_collection)
            ]
            graph = open_graph(settings.graph_db_path)
            made[name] = Opened(settings, stores[0], stores[1], graph, embedder)
        yield made
    finally:
        for repo in made.values():
            repo.graph.close()
        for cache in caches:
            cache.close()
        if client is not None:
            client.close()


def _code_questions(
    repos: dict[str, Opened], path: Path, name: str
) -> list[tuple[str, Packs, GoldenQuestion, dict[str, tuple[int, int]]]]:
    repo = repos[name]
    return [
        (
            q.id,
            repo.packs(q.question),
            q,
            spans_of(q, repo.settings.repo_path),
        )
        for q in load_golden(path)
    ]


# --- the documentation alone ------------------------------------------------------------------


def retrieval_alone(repos: dict[str, Opened], questions: Sequence[DocQuestion]) -> list[list[str]]:
    """Hit@5, Hit@10 and MRR of the documentation search, by the expected file and section."""
    rows = []
    modes: tuple[Mode, ...] = ("dense", "sparse", "hybrid")
    for mode in modes:
        ranks: dict[str, list[int | None]] = {"file": [], "section": []}
        for question in questions:
            repo = repos[question.repo]
            hits = [
                item.hit
                for item in retrieve_hits(
                    repo.docs,
                    repo.embedder,
                    question.question,
                    limit=DEPTH,
                    fusion=FusionParams.from_settings(repo.settings),
                    mode=mode,
                )
            ]
            sections = section_ranges(question, repo.settings.repo_path)
            of_file = [h.path in question.expected_files for h in hits]
            of_section = [
                any(
                    h.path == path and h.start_line <= end and start <= h.end_line
                    for path, start, end in sections
                )
                for h in hits
            ]
            for key, matches in (("file", of_file), ("section", of_section)):
                ranks[key].append(matches.index(True) + 1 if True in matches else None)
        for key, found_ranks in ranks.items():
            total = len(found_ranks)
            rows.append(
                [
                    mode,
                    key,
                    f"{sum(1 for r in found_ranks if r and r <= 5)}/{total}",
                    f"{sum(1 for r in found_ranks if r and r <= 10)}/{total}",
                    f"{sum(1 / r for r in found_ranks if r) / total:.3f}",
                ]
            )
    return rows


# --- the report -------------------------------------------------------------------------------


def render(
    results: Sequence[Result],
    chosen: Candidate,
    alone: Sequence[Sequence[str]],
    code_questions: int,
    doc_questions: int,
) -> str:
    rows = [
        [
            r.candidate.label,
            str(len(r.losses)),
            str(r.changed),
            f"{r.file_hits}/{doc_questions}",
            f"{r.section_hits}/{doc_questions}",
        ]
        for r in results
    ]
    lines = [
        "# Documentation in the context of a question (sprint 23)",
        "",
        f"The rule is in [eval/README.md](../eval/README.md), committed before measuring. "
        f"{code_questions} code golden questions (FastAPI and click) and {doc_questions} "
        "documentation questions; contexts only, no answers.",
        "",
        "## The candidates",
        "",
        "*Lose*: code questions whose context loses an expected file or symbol that it has "
        "without documentation (any loss drops the candidate). *Changed*: code questions whose "
        "context text differs. *File* and *section hits*: documentation questions whose context "
        f"holds an expected file or section; a candidate needs {FILE_HITS_NEEDED} file hits.",
        "",
        table(["Candidate", "Lose", "Changed", "File hits", "Section hits"], rows),
        "",
        f"**The rule chooses: {chosen.label}.** Whether it becomes the default is settled by "
        "steps 4 and 5 of the rule (the held-out questions; a check of answers when the code "
        "questions' context changes); what happened is recorded in "
        "[eval/README.md](../eval/README.md).",
        "",
        "## The documentation alone",
        "",
        "The search of the documentation collection for the documentation questions. It chooses "
        "nothing.",
        "",
        table(["Search", "Counted by", "Hit@5", "Hit@10", "MRR"], alone, left=(0, 1)),
        "",
        "## Limitations",
        "",
        *LIMITATIONS,
    ]
    return "\n".join(lines) + "\n"


def measure(output: Path) -> Candidate:
    questions = load_docs_golden(DOCS_SET)
    with opened(REPOS) as repos:
        code = [item for name in REPOS for item in _code_questions(repos, CODE_SETS[name], name)]
        documentation = []
        for q in questions:
            repo = repos[q.repo]
            sections = section_ranges(q, repo.settings.repo_path)
            documentation.append((repo.packs(q.question), set(q.expected_files), sections))
        alone = retrieval_alone(repos, questions)
    results = [result_of(c, code, documentation) for c in CANDIDATES]
    chosen = choose(results)
    report = render(results, chosen, alone, len(code), len(questions))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    tokens = sum(estimate_tokens(q.question) for q in questions)
    print(f"documentation questions: about {tokens} tokens if none was cached")
    return chosen


def confirm(candidate: Candidate) -> list[str]:
    """The held-out questions that lose an expected file or symbol with `candidate`."""
    if candidate == OFF:
        raise ValueError("'off' needs no confirmation")
    with opened(("fastapi",)) as repos:
        code = _code_questions(repos, HELDOUT, "fastapi")
    return list(result_of(candidate, code, []).losses)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.docs_context")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("measure", help="apply the rule to the golden sets")
    one.add_argument("-o", "--output", type=Path, required=True)
    two = commands.add_parser("confirm", help="run a candidate once on the held-out set")
    two.add_argument("--candidate", choices=("gate", "share", "extra"), required=True)
    two.add_argument("--margin", type=float, default=0.0)
    arguments = parser.parse_args(argv)
    if arguments.command == "measure":
        chosen = measure(arguments.output)
        print(f"The rule chooses: {chosen.label}. Wrote {arguments.output}")
        return 0
    lost = confirm(Candidate(arguments.candidate, arguments.margin))
    print(f"held-out questions that lose something: {len(lost)} {' '.join(lost)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
