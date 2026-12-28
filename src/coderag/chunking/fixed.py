"""The baseline chunker of the ablation (S18): pieces of a fixed size, cut at line ends.

It reads no syntax tree. Lines are added to the piece until the next one would take it past
`target_tokens` (the estimate of `embed.tokens`), so a function or a class is cut wherever the
size says, and the pieces do not overlap. A single line longer than the target is a piece of its
own. As with `chunk_source`, every non-blank line is in exactly one chunk and blank lines at the
edges of a chunk are dropped.

The chunks carry only what needs no parsing: the path, the line range and the text. They have no
name, class context, imports, calls, routes or dependencies, so the text that is embedded is the
chunk under a header of path and lines, and the symbol graph has nothing to say about them. Their
kind is `module`, the only kind without a name.
"""

from coderag.chunking.model import Chunk, ChunkKind, make_chunk_id
from coderag.embed.tokens import PIECES_PER_TOKEN, count_pieces
from coderag.scan import is_test_path

FIXED_CHUNK_TOKENS = 500


def _ranges(lines: list[str], target_tokens: int) -> list[tuple[int, int]]:
    """1-based, inclusive line ranges, each at most `target_tokens` or a single line."""
    # `estimate_tokens` of the joined lines is the sum of their pieces, divided once.
    limit = target_tokens * PIECES_PER_TOKEN
    ranges: list[tuple[int, int]] = []
    first, size = 1, 0
    for number, line in enumerate(lines, start=1):
        pieces = count_pieces(line)
        if number > first and size + pieces > limit:
            ranges.append((first, number - 1))
            first, size = number, 0
        size += pieces
    ranges.append((first, len(lines)))
    return ranges


def fixed_chunks(
    source: bytes, path: str, target_tokens: int = FIXED_CHUNK_TOKENS
) -> tuple[Chunk, ...]:
    """Split one file into pieces of about `target_tokens` tokens, in source order."""
    if target_tokens <= 0:
        raise ValueError("target_tokens must be > 0")
    # Split on "\n" only, as the structure-aware chunker does, so line numbers mean the same.
    lines = source.decode("utf-8", errors="replace").split("\n")
    chunks: list[Chunk] = []
    seen: dict[str, int] = {}
    for first, last in _ranges(lines, target_tokens):
        while first <= last and not lines[first - 1].strip():
            first += 1
        while last >= first and not lines[last - 1].strip():
            last -= 1
        if first > last:
            continue
        text = "\n".join(lines[first - 1 : last])
        seen[text] = seen.get(text, 0) + 1
        chunks.append(
            Chunk(
                id=make_chunk_id(path, None, ChunkKind.MODULE, text, seen[text]),
                path=path,
                kind=ChunkKind.MODULE,
                qualname=None,
                start_line=first,
                end_line=last,
                text=text,
                context=path,
                is_test=is_test_path(path),
                has_error=False,
            )
        )
    return tuple(chunks)
