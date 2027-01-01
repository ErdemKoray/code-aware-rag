"""Lines of the indexed repository, for a reader who follows a citation (S21).

The service has no authentication, so this must never become a way to read other files. A path is
served only when it is, character for character, the path of a file in the symbol graph: nothing a
client sends is ever joined to a folder before that check. The file must then still lie inside the
repository once links are resolved, and still be the file that was indexed: if it changed, its
line numbers no longer mean what the answer says, so that is an error and not a wrong quotation.
"""

import hashlib
import io
import tokenize
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from coderag.redact import mask
from coderag.service.errors import ServiceError

MAX_LINES = 400  # of one request; the longest chunk of FastAPI is well below


@dataclass(frozen=True, slots=True)
class SourceLines:
    path: str
    start_line: int
    end_line: int
    line_count: int  # of the whole file
    lines: list[str]
    inside: str | None = None  # the quotes of the string the first line is in the middle of


def open_string(source: str, line: int) -> str | None:
    """The closing quotes of the string that a line begins inside of, if there is one: a docstring
    cut in the middle cannot be told from code by looking at the piece alone."""
    opened: list[tuple[int, str]] = []  # f-strings, whose parts are tokens of their own
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            name = tokenize.tok_name[token.type]
            if name.endswith("STRING_START"):
                opened.append((token.start[0], token.string.lstrip("rRbBfFtTuU")))
            elif name.endswith("STRING_END") and opened:
                start, quotes = opened.pop()
                if start < line <= token.end[0]:
                    return quotes
            elif name == "STRING" and token.start[0] < line <= token.end[0]:
                return token.string[-3:]
            if token.start[0] > line and not opened:
                return None
    except (tokenize.TokenError, SyntaxError):
        pass  # a file that is not valid Python is shown without this
    return None


def read_lines(
    root: Path,
    indexed: Mapping[str, str],
    path: str,
    start: int,
    end: int,
    *,
    masked: bool = False,
) -> SourceLines:
    """Lines `start` to `end` (1-based, inclusive; cut at the end of the file) of an indexed file.

    `indexed` is {path: sha256} of the files of the graph. `masked`: the lines are shown as they
    were indexed, without the secrets in them (the scope `all`, S26).
    """
    wanted = indexed.get(path)
    if wanted is None:
        raise ServiceError("not_found", "no indexed file has this path")
    if end < start:
        raise ServiceError("invalid", "the range ends before it starts")
    if end - start + 1 > MAX_LINES:
        raise ServiceError("invalid", f"at most {MAX_LINES} lines can be read at once")
    base = root.resolve()
    file = (base / path).resolve()
    if not file.is_relative_to(base) or not file.is_file():
        raise ServiceError("not_found", "no indexed file has this path")
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != wanted:
        raise ServiceError("index_mismatch", "the file has changed since it was indexed")
    if masked:
        taken = mask(data, path)
        if not taken.safe:  # the rules know more now than when the file was indexed
            raise ServiceError("not_found", "no indexed file has this path")
        data = taken.source
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # the newline at the end of the file is not a line
    if start > len(lines):
        raise ServiceError("invalid", f"the file has {len(lines)} lines")
    end = min(end, len(lines))
    inside = open_string(text, start) if path.endswith(".py") else None
    return SourceLines(path, start, end, len(lines), lines[start - 1 : end], inside)
