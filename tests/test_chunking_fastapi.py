"""Chunk every indexed file of the pinned FastAPI clone and check the guarantees.

The clone lives in data/repos/ (gitignored), so these tests skip themselves when it is
missing, e.g. in CI.
"""

from collections import Counter
from dataclasses import dataclass

import pytest

from coderag.chunking.chunker import chunk_source
from coderag.chunking.model import Chunk, ChunkKind, make_chunk_id
from coderag.config import Settings
from coderag.embed.text import embedding_text
from coderag.eval.ast_check import CHECKS, CheckResult, run_checks
from coderag.parsing.python import line_range, parse
from coderag.scan import scan


@dataclass(frozen=True)
class ChunkedRepo:
    limit: int
    sources: dict[str, bytes]
    chunks: dict[str, tuple[Chunk, ...]]

    def all_chunks(self) -> list[Chunk]:
        return [chunk for chunks in self.chunks.values() for chunk in chunks]


@pytest.fixture(scope="module")
def repo() -> ChunkedRepo:
    settings = Settings()
    root = settings.fastapi_repo_path
    if not root.is_dir():
        pytest.skip(f"FastAPI clone not found at {root}")
    included = scan(root, settings.max_file_size_bytes).included
    sources = {file.path: (root / file.path).read_bytes() for file in included}
    limit = settings.max_chunk_bytes
    chunks = {path: chunk_source(source, path, limit) for path, source in sources.items()}
    return ChunkedRepo(limit, sources, chunks)


def test_there_is_something_to_check(repo):
    assert len(repo.sources) > 0
    assert len(repo.all_chunks()) > len(repo.sources)


def test_every_non_blank_line_is_in_exactly_one_chunk(repo):
    problems = []
    for path, source in repo.sources.items():
        lines = source.split(b"\n")
        owners = Counter(
            number
            for chunk in repo.chunks[path]
            for number in range(chunk.start_line, chunk.end_line + 1)
        )
        for number, line in enumerate(lines, start=1):
            if owners[number] > 1 or (line.strip() and owners[number] == 0):
                problems.append(f"{path}:{number} is in {owners[number]} chunks")
    assert problems == []


def test_chunk_text_is_exactly_the_cited_lines(repo):
    for path, source in repo.sources.items():
        lines = source.split(b"\n")
        for chunk in repo.chunks[path]:
            cited = b"\n".join(lines[chunk.start_line - 1 : chunk.end_line])
            assert chunk.text.encode("utf-8") == cited, f"{path}:{chunk.start_line}"


def test_no_chunk_is_over_the_limit(repo):
    over = [
        f"{c.path}:{c.start_line} {c.size_bytes} B"
        for c in repo.all_chunks()
        if c.size_bytes > repo.limit and c.start_line != c.end_line
    ]
    assert over == []


def test_ids_are_unique_across_the_repository(repo):
    ids = Counter(chunk.id for chunk in repo.all_chunks())

    assert [chunk_id for chunk_id, count in ids.items() if count > 1] == []


def test_ids_come_from_path_name_kind_and_text_alone(repo):
    """Metadata must never change an id: it is what incremental indexing compares."""
    for path, chunks in repo.chunks.items():
        seen: Counter[tuple[ChunkKind, str | None, str]] = Counter()
        for chunk in chunks:
            key = (chunk.kind, chunk.qualname, chunk.text)
            seen[key] += 1
            expected = make_chunk_id(chunk.path, chunk.qualname, chunk.kind, chunk.text, seen[key])
            assert chunk.id == expected, f"{path}:{chunk.start_line}"


def test_no_file_is_flagged_with_syntax_errors(repo):
    assert [c.path for c in repo.all_chunks() if c.has_error] == []


def test_parts_of_a_split_unit_are_consecutive_and_complete(repo):
    for path, chunks in repo.chunks.items():
        expected: tuple[ChunkKind, str | None, int, int] | None = None
        for chunk in chunks:
            if expected is not None:
                assert (chunk.kind, chunk.qualname, chunk.part, chunk.part_count) == expected, path
            else:
                assert chunk.part == 1, f"{path}:{chunk.start_line}"
            expected = None
            if chunk.part < chunk.part_count:
                expected = (chunk.kind, chunk.qualname, chunk.part + 1, chunk.part_count)
        assert expected is None, path


def test_chunking_twice_gives_the_same_result(repo):
    for path, source in repo.sources.items():
        assert chunk_source(source, path, repo.limit) == repo.chunks[path]


DEFINITION_KINDS = (ChunkKind.FUNCTION, ChunkKind.METHOD, ChunkKind.CLASS, ChunkKind.CLASS_HEADER)


def test_signatures_are_one_line_definitions_and_only_definitions_have_them(repo):
    problems = []
    for chunk in repo.all_chunks():
        where = f"{chunk.path}:{chunk.start_line}"
        if chunk.kind not in DEFINITION_KINDS:
            if chunk.signature is not None or chunk.decorators:
                problems.append(f"{where} {chunk.kind} has a signature")
            continue
        signature = chunk.signature or ""
        keyword = "class " if chunk.kind in (ChunkKind.CLASS, ChunkKind.CLASS_HEADER) else ""
        starts = signature.startswith(keyword or ("def ", "async def "))
        if not (starts and signature.endswith(":") and "\n" not in signature):
            problems.append(f"{where} bad signature {signature[:60]!r}")
        if len(signature.encode()) > 3_000:
            problems.append(f"{where} signature of {len(signature)} bytes")
    assert problems == []


def test_signature_and_decorators_are_the_same_on_every_part_of_a_unit(repo):
    for path, chunks in repo.chunks.items():
        first = None
        for chunk in chunks:
            if chunk.part == 1:
                first = chunk
            if chunk.part_count > 1:
                assert first is not None
                assert (chunk.signature, chunk.decorators) == (first.signature, first.decorators), (
                    f"{path}:{chunk.start_line}"
                )


def test_decorators_match_the_decorator_lines_of_the_text(repo):
    """Counted from the text, independently of the syntax tree."""
    for chunk in repo.all_chunks():
        if chunk.kind not in DEFINITION_KINDS or chunk.part != 1:
            continue
        at_lines = 0
        for line in chunk.text.split("\n"):
            stripped = line.lstrip()
            if stripped.startswith(("def ", "async def ", "class ")):
                break
            at_lines += stripped.startswith("@")
        assert len(chunk.decorators) == at_lines, f"{chunk.path}:{chunk.start_line}"


def test_calls_on_chunks_are_one_line_names_without_repeats(repo):
    for chunk in repo.all_chunks():
        assert len(set(chunk.calls)) == len(chunk.calls), f"{chunk.path}:{chunk.start_line}"
        assert all(name and not any(c.isspace() for c in name) for name in chunk.calls), (
            f"{chunk.path}:{chunk.start_line}"
        )


@pytest.fixture(scope="module")
def ast_results(repo) -> dict[str, CheckResult]:
    return {result.name: result for result in run_checks(repo.sources, repo.chunks)}


@pytest.mark.parametrize("name", list(CHECKS))
def test_chunks_agree_with_python_s_own_parser(ast_results, name):
    """What each check compares is in coderag.eval.ast_check."""
    result = ast_results[name]

    assert result.compared > 0
    assert result.mismatches[:5] == []


def test_embedding_text_adds_a_short_preamble_and_keeps_the_text(repo):
    overheads = []
    for chunk in repo.all_chunks():
        text = embedding_text(chunk)
        assert text.endswith("\n" + chunk.text), f"{chunk.path}:{chunk.start_line}"
        assert text.startswith(f"# {chunk.path}"), f"{chunk.path}:{chunk.start_line}"
        overheads.append(len(text.encode()) - chunk.size_bytes)
    assert max(overheads) < 1_500


def test_parameters_that_fit_are_never_cut_in_half(repo):
    cut = []
    for path, source in repo.sources.items():
        part_starts = {c.start_line for c in repo.chunks[path] if c.part > 1}
        if not part_starts:
            continue
        stack = [parse(source).tree.root_node]
        while stack:
            node = stack.pop()
            stack.extend(node.named_children)
            if node.type != "parameters":
                continue
            for parameter in node.named_children:
                first, last = line_range(parameter)
                fits = parameter.end_byte - parameter.start_byte < repo.limit // 2
                inside = [line for line in part_starts if first < line <= last]
                if fits and inside:
                    cut.append(f"{path}:{first} cut at {inside}")
    assert cut == []
