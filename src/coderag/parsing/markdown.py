"""The sections of a Markdown document: from a heading to the next one, of any level (S23).

Only what decides where a section starts is read: ATX headings (`## Title`), setext headings (a
paragraph line underlined with `===` or `---`), fenced code blocks, whose lines are never headings,
and a front matter block at the top. Lines are numbered as the file has them (split on "\\n"), so a
line range of a section is a citation of the file.
"""

import re
from dataclasses import dataclass

_ATX = re.compile(r"^ {0,3}(?P<marks>#{1,6})(?:[ \t]+(?P<title>.*?))?[ \t]*$")
_SETEXT = re.compile(r"^ {0,3}(?P<mark>=+|-+)[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(?P<marks>`{3,}|~{3,})(?P<info>.*)$")
# What cannot be the text line of a setext heading: a list item, a quote, a table, a fence, markup.
_NOT_PARAGRAPH = re.compile(r"^ {0,3}(?:[-*+>|#<`~:/{]|\d+[.)]\s)|^ {4}")
_CLOSING_MARKS = re.compile(r"[ \t]+#+$")
_ANCHOR = re.compile(r"[ \t]*\{[ \t]*#[^}]*\}[ \t]*$")  # `{ #deploy }` of MkDocs


@dataclass(frozen=True, slots=True)
class Heading:
    level: int  # 1 to 6
    raw: str  # as written, without the marks that make it a heading
    line: int  # 1-based
    height: int = 1  # lines of the heading itself: 2 for a setext heading

    @property
    def title(self) -> str:
        """The heading as a reader names it: without an explicit anchor."""
        return _ANCHOR.sub("", self.raw).strip()


@dataclass(frozen=True, slots=True)
class Section:
    heading: Heading | None  # None: what comes before the first heading
    parents: tuple[Heading, ...]  # the headings this one is under, outermost first
    start_line: int
    end_line: int

    @property
    def breadcrumb(self) -> str | None:
        """`Title > Subtitle`, or None for what comes before the first heading."""
        if self.heading is None:
            return None
        return " > ".join(h.title for h in (*self.parents, self.heading))


def split_lines(text: str) -> list[str]:
    """The lines of a document, numbered as citations number them."""
    return text.split("\n")


def _front_matter_end(lines: list[str]) -> int:
    """The number of lines of a front matter block at the top, 0 when there is none."""
    if not lines or lines[0].strip() != "---":
        return 0
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            return index + 1
    return 0


def fenced_lines(lines: list[str]) -> set[int]:
    """The 1-based numbers of the lines that belong to a fenced code block, fences included.

    A fence that is never closed runs to the end of the document, as Markdown says.
    """
    inside: set[int] = set()
    fence = ""
    for number, line in enumerate(lines, start=1):
        match = _FENCE.match(line.rstrip("\r"))
        if fence:
            inside.add(number)
            if (
                match
                and match["marks"][0] == fence[0]
                and len(match["marks"]) >= len(fence)
                and not match["info"].strip()
            ):
                fence = ""
        elif match and not (match["marks"][0] == "`" and "`" in match["info"]):
            fence = match["marks"]
            inside.add(number)
    return inside


def headings(lines: list[str]) -> list[Heading]:
    """Every heading of a document, in order."""
    skipped = fenced_lines(lines)
    skipped.update(range(1, _front_matter_end(lines) + 1))
    found: list[Heading] = []
    for number, line in enumerate(lines, start=1):
        if number in skipped:
            continue
        line = line.rstrip("\r")
        if match := _ATX.match(line):
            title = _CLOSING_MARKS.sub("", match["title"] or "").strip()
            found.append(Heading(len(match["marks"]), title, number))
            continue
        under = _SETEXT.match(line)
        if not under or number == 1 or number - 1 in skipped:
            continue
        above = lines[number - 2].rstrip("\r")
        # A one-line paragraph only: the line before it is blank or the top of the document.
        alone = number == 2 or not lines[number - 3].strip()
        if above.strip() and alone and not _NOT_PARAGRAPH.match(above):
            level = 1 if under["mark"][0] == "=" else 2
            found.append(Heading(level, above.strip(), number - 1, height=2))
    return found


def sections(text: str) -> list[Section]:
    """The document as consecutive sections that together hold every line."""
    lines = split_lines(text)
    found = headings(lines)
    result: list[Section] = []
    first = found[0].line if found else len(lines) + 1
    if first > 1:
        result.append(Section(None, (), 1, first - 1))
    above: list[Heading] = []
    for position, heading in enumerate(found):
        while above and above[-1].level >= heading.level:
            above.pop()
        end = found[position + 1].line - 1 if position + 1 < len(found) else len(lines)
        result.append(Section(heading, tuple(above), heading.line, end))
        above.append(heading)
    return result
