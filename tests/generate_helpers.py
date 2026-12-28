"""Small packs for the tests of the answer code."""

from coderag.context.pack import Pack, Piece, pack
from coderag.index.store import Hit


def hit(path: str, start: int, end: int, name: str | None = "f") -> Hit:
    text = "\n".join(f"line {n}" for n in range(start, end + 1))
    return Hit(0.0, f"{path}:{start}-{end}", path, name, "function", start, end, False, text)


def make_pack(*ranges: tuple[str, int, int], budget: int = 10_000) -> Pack:
    pieces = [
        Piece(hit(p, s, e), f"search result {n}", n - 1) for n, (p, s, e) in enumerate(ranges, 1)
    ]
    return pack(pieces, budget)
