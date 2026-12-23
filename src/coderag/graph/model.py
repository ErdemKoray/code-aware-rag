"""Records shared by the pieces of the symbol graph."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Symbol:
    """A row of the symbols table, kept in memory while the graph is built."""

    id: int
    path: str
    qualname: str
    name: str
    kind: str
    start_line: int
    end_line: int
