"""Which tables SQL uses that is written as text in the code (S30).

An extractor cuts a text of its language into parts: pieces, which are written in the source, and
gaps, which the code fills in when it runs. `read_sql` says which tables the text reads, writes
and deletes from. Neither the language of the code nor the function that gets the text matters: SQL
is recognised by its shape, also in a part of a statement that is added later
(`query += " JOIN orders o ON o.id = i.order_id"`).

Statements that make or change tables are left out, and so are the names of WITH parts and
functions that give rows. A name in a gap is for the extractor to look up (`table_name`).
"""

import re
from collections.abc import Collection, Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from enum import Enum, auto

from coderag.adapters.records import Confidence, DataAccess, Location, Operation


@dataclass(frozen=True, slots=True)
class Piece:
    """A part of a text as it stands in the source. Every `\\n` is a line of the file: a line break
    that is only an escape is a `\\r` (`unescaped`)."""

    text: str
    line: int


@dataclass(frozen=True, slots=True)
class Gap:
    """A part the code fills in, with the expression as the adapter keeps it."""

    value: Hashable
    line: int


Part = Piece | Gap
Name = tuple[str | Gap, ...]


@dataclass(frozen=True, slots=True)
class TableUse:
    operation: Operation
    name: Name  # of the table alone, without its schema and without quotes
    line: int
    has_schema: bool = False


@dataclass(frozen=True, slots=True)
class SqlText:
    """What one text of SQL says."""

    uses: tuple[TableUse, ...] = ()
    parts: frozenset[str] = frozenset()  # the names of its WITH parts, in small letters
    begins_open: bool = False  # it begins with a gap: there can be WITH parts in it
    hides_parts: bool = False  # WITH {gap}: there are


NAME = "sql"  # of the extractors, and what kind of use a table in a text is (`via`)
COMPUTED = "computed"  # why a table stays open: its name is put together by the code

# Texts without any of this are not looked at.
LIKELY = re.compile(r"\b(?:from|join|into|update|using|truncate)\b", re.IGNORECASE)

_ESCAPE = re.compile(r"\\(\r?\n|.)", re.DOTALL)
_BREAKS = {"n": "\r", "r": "\r", "t": " ", "f": " ", "v": " "}


def unescaped(text: str) -> str:
    """The text of a string from its source, with the lines of the source."""
    return _ESCAPE.sub(lambda found: _BREAKS.get(found[1], found[1]), text)


def table_name(text: str) -> str | None:
    """The table a text names, without its schema and quotes; None when it is more than a name."""
    found = _QUALIFIED.fullmatch(text.strip())
    return None if found is None else _bare(found["last"])


_ONE = r'(?:[^\W\d][\w$-]*|"[^"]+"|`[^`]+`|\[[^\[\]]+\])'
_QUALIFIED = re.compile(rf"(?:{_ONE}\s*\.\s*)*(?P<last>{_ONE})")


def _bare(name: str) -> str:
    """A name without its quotes; in BigQuery the schema stands inside them."""
    return name.strip('"`[]').rpartition(".")[2]


# --- words of a text ------------------------------------------------------------------------------


class _Kind(Enum):
    WORD = auto()
    QUOTED = auto()  # a name in quotes
    GAP = auto()
    HOLDER = auto()  # a value that is handed over beside the text: %s, $1, :id, ?
    TEXT = auto()
    NUMBER = auto()
    MARK = auto()


_GAP = "\ue000"  # stands for a gap while the text is cut into words
_TOKEN = re.compile(
    rf"""
      (?P<space> \s+ | --[^\n\r]* | /\*.*?(?:\*/|\Z) )
    | (?P<TEXT> '(?:[^']|'')*' | \$(?P<tag>\w*)\$.*?\$(?P=tag)\$ )
    | (?P<QUOTED> "(?:[^"]|"")*" | `[^`]*` | (?<![\w\])"{_GAP}])\[[^\[\]]+\] )
    | (?P<GAP> {_GAP} | \{{\w*\}} )
    | (?P<WORD> [^\W\d][\w$]* )
    | (?P<HOLDER> %\(\w+\)s | %s | \$\d+ | (?<!:):[^\W\d]\w* | \? | @\w+ )
    | (?P<NUMBER> \d\w* )
    | (?P<MARK> :: | . )
    """,
    re.VERBOSE | re.DOTALL,
)


# DO $$ ... $$ runs at once; the body of a function is only a definition, and stays a text.
_BLOCK = re.compile(r"(\bDO\s+(?:LANGUAGE\s+\w+\s+)?)(\$\w*\$)(.*?)(\2)", re.IGNORECASE | re.DOTALL)
_IN_QUOTES = re.compile(rf"[ $#.-]*[\w{_GAP}][\w{_GAP} $#.-]*")


@dataclass(frozen=True, slots=True)
class _Token:
    kind: _Kind
    text: str
    line: int
    glued: bool  # nothing stands between it and the one before
    name: Name = ()  # what it adds to a name

    @property
    def word(self) -> str:
        """A word in capitals, nothing for anything else."""
        return self.text.upper() if self.kind is _Kind.WORD else ""


def _tokens(parts: Sequence[Part]) -> list[_Token]:
    text, starts, gaps = "", [], {}
    for part in parts:
        starts.append((len(text), part.line))
        if isinstance(part, Gap):
            gaps[len(text)] = part
        text += _GAP if isinstance(part, Gap) else part.text.replace(_GAP, " ")
    # The marks of a block become ends of statements. The text stays as long as it is.
    text = _BLOCK.sub(lambda b: f"{b[1]}{_ends(b[2])}{b[3]}{_ends(b[4])}", text)

    found: list[_Token] = []
    begun, end = 0, -1  # the part we are in; where the last word ended
    for match in _TOKEN.finditer(text):
        kind = match.lastgroup if match.lastgroup != "tag" else "TEXT"
        if kind == "space" or kind is None:
            continue
        start = match.start()
        while begun + 1 < len(starts) and starts[begun + 1][0] <= start:
            begun += 1
        offset, line = starts[begun]
        line += text.count("\n", offset, start)
        name: Name = ()
        if kind in ("WORD", "NUMBER"):
            name = (match[0],)
        elif kind == "GAP":
            name = (gaps.get(start, Gap(None, line)),)
        elif kind == "QUOTED":
            name = _in_quotes(match[0], start, gaps)
        found.append(_Token(_Kind[kind], match[0], line, start == end, name))
        end = match.end()
    return found


def _ends(mark: str) -> str:
    return ";".ljust(len(mark))


def _in_quotes(text: str, start: int, gaps: dict[int, Gap]) -> Name:
    """The name in quotes, which can have gaps: `"{schema}.users"`."""
    inner = text[1:-1]
    if _IN_QUOTES.fullmatch(inner) is None:
        return ()
    last = inner.rfind(".") + 1
    made: list[str | Gap] = []
    for match in re.finditer(rf"{_GAP}|[^{_GAP}]+", inner[last:]):
        at = start + 1 + last + match.start()
        made.append(gaps[at] if at in gaps else match[0])
    return tuple(made)


# --- statements -----------------------------------------------------------------------------------

# Words that cannot be the name of a table, or the other name a table is given.
_CLAUSES = frozenset(
    "ALLOW AND ANY AS ASC BETWEEN BY CASE CONNECT CONTINUE CASCADE CROSS DEFAULT DELETE DESC "
    "DUPLICATE ELSE END EXCEPT EXISTS FETCH FINAL FOR FORCE FROM FULL GROUP HAVING IF IGNORE IN "
    "INNER INSERT INTERSECT INTO IS JOIN KEY LATERAL LEFT LIKE LIMIT MINUS NATURAL NOT NULL OFFSET "
    "ON OPTION OR ORDER OUTER OVERRIDING PARTITION PIVOT PREWHERE QUALIFY RESTART RESTRICT "
    "RETURNING RIGHT SAMPLE SELECT SET START STRAIGHT_JOIN TABLESAMPLE THEN UNION UNPIVOT UPDATE "
    "USE USING VALUES WHEN WHERE WINDOW WITH".split()
)
# After these the tables of a FROM are all named.
_AFTER_TABLES = frozenset(
    "EXCEPT FETCH FOR GROUP HAVING INTERSECT LIMIT MINUS OFFSET ORDER PREWHERE QUALIFY RETURNING "
    "SET UNION VALUES WHERE WINDOW".split()
)
_BEFORE_A_TABLE = frozenset({"INTO", "LATERAL", "ONLY", "TABLE"})
_BETWEEN_SELECTS = frozenset({"EXCEPT", "INTERSECT", "MINUS", "UNION"})
_BEFORE_A_STATEMENT = _BETWEEN_SELECTS | {"ANALYZE", "EXPLAIN", "PLAN", "VERBOSE"}
_BEFORE_A_STATEMENT_IN_A_BLOCK = frozenset({"BEGIN", "ELSE", "FOR", "IN", "LOOP", "THEN"})
_INTO = frozenset({"INSERT", "MERGE", "REPLACE"})
_VERBS = _INTO | {"DELETE", "SELECT", "TRUNCATE", "UPDATE"}
# These use no rows of a table.
_OTHER_STATEMENTS = frozenset(
    "ALTER ANALYZE ATTACH CALL COMMENT CREATE DESC DESCRIBE DROP GRANT LOCK PRAGMA REFRESH REINDEX "
    "REVOKE SHOW USE VACUUM".split()
)
# In the list of a SELECT; two other words beside each other are rather a sentence.
_IN_A_LIST = frozenset(
    "ALL AND AS AT BETWEEN BY CASE CAST COLLATE DISTINCT DIV ELSE END ESCAPE FALSE FILTER ILIKE IN "
    "INTERVAL IS LIKE MOD NOT NULL ON OR OVER SEPARATOR SIMILAR THEN TOP TRUE WHEN WITHIN "
    "ZONE".split()
)
_NO_TABLES = frozenset(
    "a an any each every her his it its my one our that the their them these this those us which "
    "your".split()
)
_SIGNS = frozenset("=*<>")


@dataclass(slots=True)
class _Level:
    """What was read so far between two parentheses."""

    verb: str = ""
    begins: _Token | None = None  # the word of the verb
    by: _Token | None = None  # the word that brings a table: FROM, JOIN, ...
    expects: Operation | None = None  # the name of one comes next
    lists: Operation | None = None  # a comma brings another table
    has_from: bool = False
    is_sql: bool | None = None  # None: not known before the first table
    defines: str | None = None  # the WITH part that stands here
    seen: list[_Token] = field(default_factory=list)

    def begin(self, token: _Token) -> None:
        self.verb, self.begins = token.word, token
        self.by = self.expects = self.lists = self.is_sql = None
        self.has_from = False

    def bring(self, operation: Operation, by: _Token, more: bool = False) -> None:
        """A table comes next, or several with commas between them."""
        self.expects, self.by = operation, by
        if more or by.word != "JOIN":
            self.lists = operation if more else None


class _Statement:
    """The tables of one statement, or of a part of one."""

    def __init__(self, tokens: Sequence[_Token], in_block: bool = False) -> None:
        self._tokens = tokens
        self._in_block = in_block
        self._levels = [_Level()]
        self._found: dict[tuple, TableUse] = {}
        self.parts: set[str] = set()  # names of WITH parts
        self.hides_parts = False
        at = 0
        while at < len(tokens):
            at = self._step(at)

    @property
    def uses(self) -> Iterable[TableUse]:
        return self._found.values()

    def _at(self, at: int) -> _Token:
        return self._tokens[at] if at < len(self._tokens) else _END

    def _step(self, at: int) -> int:
        token, level = self._tokens[at], self._levels[-1]
        if token.text == "(":
            self._open(level)
            return at + 1
        if token.text == ")":
            self._close(token)
            return at + 1
        if level.expects is not None and token.word not in _BEFORE_A_TABLE:
            after = self._table(at, level)
            level.expects = None
            if after > at:
                level.seen += self._tokens[at:after]
                return after
            level.lists = None
        if token.text == ",":
            level.expects = level.lists
        elif token.word:
            self._read(at, token, level)
        level.seen.append(token)
        return at + 1

    # --- parentheses -----------------------------------------------------------------------------

    def _open(self, level: _Level) -> None:
        inner = _Level()
        if level.expects is Operation.READ and level.verb:  # a subquery, or tables that are joined
            inner.by, inner.begins, inner.is_sql = level.by, level.begins, level.is_sql
            inner.expects = inner.lists = Operation.READ
        level.expects = None
        words = [token.word for token in level.seen]
        if level.verb != "SELECT" and "AS" in words and words[-1] in ("AS", "MATERIALIZED"):
            named = len(words) - 1 - words[::-1].index("AS")
            before = next((one for one in reversed(level.seen[:named]) if one.text != ")"), _END)
            if before.name and isinstance(before.name[0], str):
                inner.defines = before.name[0].lower()
                if "RECURSIVE" in words:
                    self.parts.add(inner.defines)
        self._levels.append(inner)

    def _close(self, token: _Token) -> None:
        if len(self._levels) > 1:
            closed = self._levels.pop()
            if closed.defines is not None:
                self.parts.add(closed.defines)
        self._levels[-1].seen.append(token)

    # --- words -----------------------------------------------------------------------------------

    def _begins(self, level: _Level) -> bool:
        """Whether a statement can begin here."""
        if not level.seen:
            return True
        last = level.seen[-1]
        if last.word in ("ALL", "DISTINCT") and len(level.seen) > 1:
            return level.seen[-2].word in _BETWEEN_SELECTS
        if self._in_block and last.word in _BEFORE_A_STATEMENT_IN_A_BLOCK:
            return True  # FOR row IN SELECT ..., IF a THEN UPDATE ...
        return last.kind is _Kind.GAP or last.text == ")" or last.word in _BEFORE_A_STATEMENT

    def _read(self, at: int, token: _Token, level: _Level) -> None:
        word = token.word
        if word in _AFTER_TABLES:
            level.lists = None
        if word == "SELECT" and level.verb in _INTO or word in _VERBS and self._begins(level):
            level.begin(token)
            if word in ("MERGE", "UPDATE"):
                level.bring(Operation.WRITE, token)
            elif word == "TRUNCATE":
                level.bring(Operation.DELETE, token, more=True)
        elif word == "WITH" and self._begins(level):
            self.hides_parts |= self._at(at + 1).kind is _Kind.GAP
        elif word == "SET" and not level.seen and len(self._levels) == 1:
            level.verb, level.begins = "UPDATE", token  # the rest of an UPDATE
        elif level.is_sql is False:
            return
        elif word == "INTO" and level.verb in _INTO:
            level.bring(Operation.WRITE, token)
        elif word == "FROM":
            self._from(token, level)
        elif word == "JOIN":
            level.bring(Operation.READ, token)
        elif word == "USING" and level.verb in ("DELETE", "MERGE"):
            if level.verb == "MERGE" or self._at(at + 1).text != "(":  # JOIN b USING (id)
                level.bring(Operation.READ, token, more=True)

    def _from(self, token: _Token, level: _Level) -> None:
        if level.seen and level.seen[-1].word == "DISTINCT":  # a IS DISTINCT FROM b
            return
        if level.verb == "DELETE":
            if not level.has_from:
                level.bring(Operation.DELETE, token)
        elif level.verb in ("SELECT", "UPDATE"):
            level.bring(Operation.READ, token, more=True)
        elif not level.verb and len(self._levels) == 1:  # the rest of a SELECT
            if all(one.kind is _Kind.GAP for one in level.seen):
                level.bring(Operation.READ, token, more=True)
        level.has_from = True

    # --- tables ----------------------------------------------------------------------------------

    def _table(self, at: int, level: _Level) -> int:
        """Read the table that is named here. Where the text goes on: `at` when there is no name."""
        operation = level.expects
        assert operation is not None
        name, line, after, has_schema = self._name(at)
        if not name:
            return at
        if operation is Operation.READ and self._at(after).text == "(":
            return after  # a function that gives rows
        if isinstance(name[0], Gap) and not level.seen and len(self._levels) > 1:
            return after  # FROM ({query})
        if level.is_sql is None and level.by is not None:
            level.is_sql = self._is_sql(name, after, level, level.by)
        if level.is_sql is False:
            level.lists = None
            return after
        use = TableUse(operation, name, line, has_schema)
        if not _is_part(use, self.parts):
            key = [part.value if isinstance(part, Gap) else part.lower() for part in name]
            self._found.setdefault((operation, *key), use)
        return after

    def _name(self, at: int) -> tuple[Name, int, int, bool]:
        """(the table, its line, where the text goes on, whether its schema is named)."""
        made: list[str | Gap] = []
        line, has_schema = 0, False
        while True:
            token = self._at(at)
            if token.text == "." and made:
                made, has_schema = [], True
            elif not token.name or (made and not token.glued and self._at(at - 1).text != "."):
                break
            elif not made and (token.kind is _Kind.NUMBER or token.word in _CLAUSES):
                break
            elif made and token.kind is _Kind.GAP and _is_whole(made[-1]):
                break  # FROM orders{where}
            else:
                line = line if made else token.line
                made += token.name
            at += 1
        return tuple(made), line, at, has_schema

    # --- SQL or a sentence -----------------------------------------------------------------------

    def _is_sql(self, name: Name, after: int, level: _Level, by: _Token) -> bool:
        """Whether the first table of a statement is one: `select one from the list` is a sentence.
        Words in capitals are SQL unless what follows says something else."""
        follows = self._at(after)
        if follows.word == "AS":
            follows = self._at(after + 2)
        elif follows.kind in (_Kind.WORD, _Kind.QUOTED) and follows.word not in _CLAUSES:
            follows = self._at(after + 1)  # the other name of the table
        ends = follows is _END or follows.kind is _Kind.GAP or follows.text in (",", ")")
        goes_on = follows.word in _CLAUSES
        if by.word == "UPDATE":
            shaped = follows.word in ("SET", "JOIN", "INNER", "LEFT") or follows.kind is _Kind.GAP
        elif by.word == "MERGE":
            shaped = follows.word == "USING" or follows.kind is _Kind.GAP
        elif level.verb:
            shaped = True
        elif by.word == "JOIN":
            crossed = level.seen[-2:-1] and level.seen[-2].word in ("CROSS", "NATURAL")
            shaped = follows.word in ("ON", "USING") or bool(crossed)
        else:
            shaped = goes_on or (ends and isinstance(name[0], str))
        begins = level.begins or by
        if not shaped or (begins.text.isupper() and by.text.isupper()):
            return shaped
        if isinstance(name[0], str) and name[0].lower() in _NO_TABLES:
            return False
        if by.word == "INTO":
            return goes_on or follows.text == "("
        return (ends or goes_on) and self._is_quiet_sql(level, begins)

    def _is_quiet_sql(self, level: _Level, begins: _Token) -> bool:
        """The same for words that are not in capitals."""
        if not any(one.kind is _Kind.HOLDER or one.text in _SIGNS for one in self._tokens):
            if not (level.verb in ("SELECT", "DELETE") and begins.text.islower()):
                return False
        if level.verb != "SELECT":
            return True
        chosen: list[str] = []  # the words between SELECT and FROM
        for one in level.seen:
            chosen = [] if one is begins else [*chosen, one.word]
            if one is level.by:
                break
        pairs = zip(chosen[:-1], chosen[1:-1], strict=False)
        return not any(a and b and not {a, b} & _IN_A_LIST for a, b in pairs)


_END = _Token(_Kind.MARK, "", 0, False)


def _is_whole(part: str | Gap) -> bool:
    """Whether a part of a name is one by itself: `orders`, not `orders_`."""
    return isinstance(part, str) and not part.endswith("_")


def read_sql(parts: Sequence[Part]) -> SqlText:
    """The tables a text of SQL uses: one for each operation and table of a statement, at the first
    place. There are none in any other text."""
    if not any(isinstance(part, Piece) and LIKELY.search(part.text) for part in parts):
        return SqlText()
    uses: list[TableUse] = []
    names: set[str] = set()
    hides = in_trigger = in_block = False
    tokens = _tokens(parts)
    statement: list[_Token] = []
    for token in (*tokens, _Token(_Kind.MARK, ";", 0, False)):
        if token.text != ";":
            statement.append(token)
            continue
        words = [one.word for one in statement]
        in_block = words == ["DO"] or (in_block and words != ["END"])
        if in_trigger:
            in_trigger = "END" not in words
        elif words and words[0] in _OTHER_STATEMENTS:
            in_trigger = "TRIGGER" in words[:4] and "BEGIN" in words
        else:
            read = _Statement(statement, in_block)
            uses += read.uses
            names |= read.parts
            hides |= read.hides_parts
        statement = []
    begins_open = bool(tokens) and tokens[0].kind is _Kind.GAP
    return SqlText(tuple(uses), frozenset(names), begins_open, hides)


def _is_part(use: TableUse, parts: Collection[str]) -> bool:
    """Whether a name is the one of a WITH part."""
    if use.has_schema or len(use.name) != 1:
        return False
    return isinstance(use.name[0], str) and use.name[0].lower() in parts


def tables_of(texts: Sequence[tuple[Hashable, SqlText]]) -> Iterator[tuple[int, TableUse]]:
    """The tables of the texts of a file, each with the number of its text. A statement can be put
    together from several texts, with a WITH part in one and its name in another. What comes with a
    text is the function it stands in, None for a text outside of all functions."""
    in_file = frozenset(name for _, text in texts for name in text.parts)
    in_function: dict[Hashable, set[str]] = {None: set()}
    for function, text in texts:
        if function is not None:
            in_function.setdefault(function, set()).update(text.parts)
    for index, (function, text) in enumerate(texts):
        if text.hides_parts and not in_file:
            continue  # any of its names can be one of a part
        parts = in_file if text.hides_parts or text.begins_open else in_function[function]
        for use in text.uses:
            if not _is_part(use, parts - text.parts):
                yield index, use


def data_access(path: str, owner: str, use: TableUse, table: str | None) -> DataAccess:
    """The fact of one use. `table` is what its name stands for, None when that cannot be told."""
    return DataAccess(
        location=Location(path, use.line, use.line),
        framework=NAME,
        confidence=Confidence.LOW if table is None else Confidence.MEDIUM,
        owner=owner,
        derived_from=(owner,),
        operation=use.operation,
        collection=table,
        via=NAME,
        open=COMPUTED if table is None else None,
    )
