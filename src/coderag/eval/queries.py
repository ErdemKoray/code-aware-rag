"""The identifier queries shown side by side, dense and sparse (S09).

`rag compare-queries` runs the queries of `eval/identifier_queries.txt` on both channels and
`render_side_by_side` puts the top results of each next to each other.
"""

from collections.abc import Sequence

from coderag.index.store import Hit


def read_queries(text: str) -> list[str]:
    """The queries of a file: one per line; empty lines and lines that begin with # are skipped."""
    queries = [line.strip() for line in text.splitlines()]
    return [query for query in queries if query and not query.startswith("#")]


def _cell(hit: Hit) -> str:
    name = hit.qualified_name or "<module>"
    test = " (test)" if hit.is_test else ""
    return f"`{hit.path}:{hit.start_line}-{hit.end_line}` {name} [{hit.kind}]{test}"


def render_side_by_side(
    queries: Sequence[str],
    sparse: Sequence[Sequence[Hit]],
    dense: Sequence[Sequence[Hit]] | None,
    limit: int = 5,
) -> str:
    """The first `limit` hits of the two channels for each query, in two columns.

    `dense` is None when the dense channel was not asked (it needs the embedding service); its
    column then says so.
    """
    lines = [
        "# Identifier queries: dense and sparse side by side",
        "",
        f"The top {limit} of each channel for queries that are a single identifier of the "
        "FastAPI clone. Dense is the vector search, sparse the word search (BM25 over code "
        "tokens); neither is combined with the other.",
        "",
    ]
    if dense is None:
        lines += [
            "**The dense column was not filled in:** a dense search embeds the query, which is a "
            "request to the embedding service, and sprint 09 sends none. Run "
            "`rag compare-queries --with-dense` to fill it in (a few tokens).",
            "",
        ]
    for number, query in enumerate(queries):
        lines += [f"## `{query}`", "", "| Rank | Dense | Sparse |", "|---:|---|---|"]
        for rank in range(limit):
            if dense is None:
                left = "not run"
            else:
                left = _cell(dense[number][rank]) if rank < len(dense[number]) else ""
            right = _cell(sparse[number][rank]) if rank < len(sparse[number]) else ""
            lines.append(f"| {rank + 1} | {left} | {right} |")
        lines.append("")
    lines.append("`(test)` marks a chunk of a test file.")
    return "\n".join(lines) + "\n"
