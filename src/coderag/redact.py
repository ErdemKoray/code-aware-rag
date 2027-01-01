"""Take secrets out of a file before anything is made of it (S26).

`mask` works on the bytes of a file, before a reader sees them, so no chunk, symbol, embedding text
or payload can hold what it took out. Lines stay where they are: a value becomes `MASKED_SECRET`,
one per line it covers, and a citation still names the right lines.

What is looked for:

- keys in a known format (AWS, GitHub, Stripe, ...), private key blocks, bearer tokens;
- the password in a URL and in a connection string;
- the value of a name that says it is secret (`password`, `client_secret`, `API_KEY`, ...). In code
  only a string literal counts; in a configuration file any value does, also below such a name.

A value that only refers to a secret (`${DB_PASSWORD}`, `{{ .Values.token }}`) stays, and so does
the code inside a text: in `f"token={quote(x)}"` nothing is a secret, in `f"token=abc{x}"` the `abc`
is, and so is a string that the code itself holds. Of a private key only the key is taken out, also
when its last line is missing. When something secret is there and its end cannot be told, the result
is not `safe` and the file must be left out. A secret under a harmless name and in no known format
is not recognised.

Nothing here logs, and no exception carries a value.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath

import tree_sitter_json
import tree_sitter_yaml
from tree_sitter import Language, Node, Parser

VERSION = 2  # goes up when the same file is masked differently than before
MASK = "MASKED_SECRET"

_YAML = Language(tree_sitter_yaml.language())
_JSON = Language(tree_sitter_json.language())

Span = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Masked:
    source: bytes
    count: int  # values taken out
    safe: bool  # False: something secret is there that could not be taken out


# --- files that hold nothing but secrets ----------------------------------------------------------

_SECRET_SUFFIXES = frozenset(
    ".pem .key .p12 .pfx .jks .keystore .kdbx .ppk .asc .gpg .tfstate".split()
)
_SECRET_NAMES = frozenset(
    (
        "id_rsa id_dsa id_ecdsa id_ed25519 .netrc .npmrc .pypirc .pgpass .htpasswd "
        ".git-credentials .dockercfg secrets.toml credentials"
    ).split()
)
_ENV_EXAMPLE = re.compile(r"\.(?:example|sample|template|dist)$")


def is_secret_file(path: str) -> bool:
    """A file that is known by its name to keep secrets; it is never to be opened."""
    file = PurePosixPath(path)
    name, suffix = file.name.lower(), file.suffix.lower()
    if name in _SECRET_NAMES or suffix in _SECRET_SUFFIXES:
        return True
    return (name.startswith(".env") or suffix == ".env") and not _ENV_EXAMPLE.search(name)


# --- names ----------------------------------------------------------------------------------------

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_LAST = frozenset("password passwd passcode passphrase pwd pass secret token apikey pat".split())
_LAST_TWO = frozenset(
    "api key;access key;private key;secret key;signing key;encryption key;auth key;account key;"
    "master key;shared key;license key;pass word;pass phrase;key id".split(";")
)
_PLURAL = frozenset("passwords secrets tokens credentials credential apikeys".split())
# Words after the one that counts: PASSWORD_BASE64, token_value, secret2.
_TAIL = frozenset("value base b plain text hash default prod dev test staging old new".split())


def _words(name: str) -> list[str]:
    words = [word.lower() for word in _WORDS.findall(name)]
    while len(words) > 1 and (words[-1] in _TAIL or words[-1].isdigit()):
        words.pop()
    return words


def is_secret_name(name: str) -> bool:
    """Whether a name says that its value is a secret: its last words do."""
    words = _words(name)
    if not words:
        return False
    if words[-1] in _LAST:
        return True
    two = " ".join(words[-2:])
    if two == "key id":  # AWS_ACCESS_KEY_ID, not every key id
        return words[-3:-2] == ["access"]
    return two in _LAST_TWO


def _is_group_name(name: str) -> bool:
    """A name whose value is a group of secrets: `secrets`, `credentials`."""
    words = _words(name)
    return bool(words) and (words[-1] in _PLURAL or " ".join(words[-2:]) == "api keys")


# --- values ---------------------------------------------------------------------------------------

_REFERENCE = re.compile(
    r"""\$\{\{.*\}\}            # ${{ secrets.X }}
    |   \$\{[^}:?-]*\}          # ${VAR}
    |   \$\([^)]*\)             # $(VAR)
    |   \$[A-Z_][A-Z0-9_]*      # $VAR
    |   \{\{.*\}\} | \#\{.*\} | \{[A-Za-z_][\w.\[\]]*\}
    |   <[^<>]*> | %[^%\s]+% | %[sdvq] | \?
    |   @Microsoft\.KeyVault\(.*\)
    |   read | write | inherit   # id-token: write, of a workflow
    |   \*+ | null | none | nil | true | false | undefined | ~
    """,
    re.VERBOSE | re.IGNORECASE,
)
_DEFAULT = re.compile(r"\$\{\w+:?[-=+](?P<value>.*)\}")  # ${VAR:-default}


def _value_span(text: str, start: int, end: int) -> Span | None:
    """The part of a value to take out; None when it only refers to a secret."""
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    value = text[start:end]
    if not value or value == MASK or _refers(value):
        return None
    default = _DEFAULT.fullmatch(value)
    if default is not None:
        inner = default["value"]
        if not inner or inner == MASK:
            return None
        return start + default.start("value"), start + default.end("value")
    return start, end


def _refers(value: str) -> bool:
    found = _REFERENCE.fullmatch(value)
    if found is None:
        return False
    # `$VAR` is a variable only in capitals; `$ecret1` may be a password.
    return not (value.startswith("$") and value[1:2].isalpha() and value != value.upper())


# --- what is found everywhere ---------------------------------------------------------------------

_FORMATS = re.compile(
    r"""(?<![A-Za-z0-9_])(?:
        (?:AKIA|ASIA|AROA|AIDA)[A-Z0-9]{16}            # AWS
    |   gh[pousr]_[A-Za-z0-9]{30,} | github_pat_[A-Za-z0-9_]{30,}
    |   gl(?:pat|ptt|rt)-[A-Za-z0-9_-]{16,}            # GitLab
    |   (?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{10,} | whsec_[A-Za-z0-9+/=]{16,}   # Stripe
    |   xox[abeoprs]-[A-Za-z0-9-]{10,} | xapp-[A-Za-z0-9-]{10,}                   # Slack
    |   AIza[A-Za-z0-9_-]{30,} | ya29\.[A-Za-z0-9_-]{20,}                         # Google
    |   sk-[A-Za-z0-9_-]{20,}                          # Anthropic, OpenAI
    |   pa-[A-Za-z0-9_-]{30,}                          # Voyage
    |   SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}     # SendGrid
    |   (?:npm|hf|dckr_pat|dop_v1|pypi|shpat|lin_api)[_-][A-Za-z0-9_-]{20,}
    |   eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}             # JWT
    )""",
    re.VERBOSE,
)
_BEARER = re.compile(r"\b(?:Bearer|Basic|bearer|basic)\s+(?P<value>[A-Za-z0-9+/_.=-]{16,})")
_KEY_BEGIN = re.compile(r"-----BEGIN (?P<label>[A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?)-----")
_KEY_GAP = re.compile(r"""(?:\s|\\[nrt]|[\\"'`+,;()#*>|]|//|MASKED_SECRET)*""")
_KEY_RUN = re.compile(r"[A-Za-z0-9+/]{2,}={0,2}|[A-Za-z0-9+/]={1,2}")
_KEY_HEADER = re.compile(  # of an encrypted key, and of an armoured one
    r"(?:Proc-Type|DEK-Info|Version|Comment|Charset|Hash|MessageID):[^\r\n\\\"'`]*"
)
_KEY_LINE = 20  # a line of a key has more; what is shorter is its last line, or a word of code
_KEY_ENDS = re.compile(r"""[\s\\"'`+,;()<>|…]|-----|\.\.\.|$""")
_BREAK = re.compile(r"\n|\\[nr]")
_URL_PASSWORD = re.compile(
    r"[A-Za-z][A-Za-z0-9+.-]{0,30}://[^\s:/@\"'`<>]{0,200}:(?!\d{1,5}[/?])"
    r"(?P<value>[^\s\"'`<>,]{1,300})@(?=[^\s\"'`<>,@]+)"
)
_URL_TOKEN = re.compile(
    r"[A-Za-z][A-Za-z0-9+.-]{0,30}://(?P<value>[A-Za-z0-9_-]{16,200})@(?=[\w.])"
)
_SQL_PASSWORD = re.compile(
    r"\b(?:IDENTIFIED\s+BY|PASSWORD)(?:\s*=\s*|\s+)N?'(?P<value>[^'\n]+)'", re.IGNORECASE
)
_USER_FLAG = re.compile(r"(?:\s-u|--user)[ =]\s*[\"']?[^\s:\"'$]+:(?P<value>[^\s\"']+)")
_STRING = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'")
_TICKS = re.compile(r"`(?:[^`\\]|\\.)*`")  # a string in some languages, and code in a text
_PART = re.compile(  # Password=...; in a connection string, api_key=...& in a query
    r"(?P<name>[A-Za-z][\w .-]{0,40}?)\s*=(?!=)\s*(?P<value>'[^']*'|[^;&\"'\n]+)"
)


def _key_lines(text: str, start: int, end: int) -> tuple[list[Span], int]:
    """The lines of a key from `start` on, and where they stop. The code around a header (one that
    looks for it, or takes it away) has no such line."""
    spans: list[Span] = []
    position = start
    long = False
    while True:
        gap = _KEY_GAP.match(text, position, end)
        at = gap.end() if gap else position
        header = _KEY_HEADER.match(text, at, end)
        if header is not None:
            spans.append(header.span())
            position = header.end()
            continue
        run = _KEY_RUN.match(text, at, end)
        if run is None:
            return spans, position
        if len(run[0]) < _KEY_LINE:
            # Only the last line is short; before a long one it is a word.
            if long and _KEY_ENDS.match(text, run.end()):
                spans.append(run.span())
                position = run.end()
            return spans, position
        long = True
        spans.append(run.span())
        position = run.end()


def _private_keys(text: str) -> tuple[list[Span], bool]:
    spans: list[Span] = []
    safe = True
    for begin in _KEY_BEGIN.finditer(text):
        close = text.find(f"-----END {begin['label']}-----", begin.end())
        following = _KEY_BEGIN.search(text, begin.end())
        if close >= 0 and following is not None and following.start() < close:
            close = -1
        end = close if close >= 0 else len(text)
        found, stop = _key_lines(text, begin.end(), end)
        if close >= 0:
            # Short lines, or something between the lines: with its end there it is a key when
            # nothing else is in it.
            inside = [line.strip(" \t\r\"'`+,;#*>|\\") for line in _BREAK.split(text[stop:close])]
            inside = [line for line in inside if line and line != MASK]
            if inside and all(_KEY_RUN.fullmatch(line) for line in inside):
                found += [run.span() for run in _KEY_RUN.finditer(text, stop, close)]
            elif found or any(_KEY_RUN.fullmatch(x) and len(x) >= _KEY_LINE for x in inside):
                found += [
                    run.span()
                    for run in _KEY_RUN.finditer(text, stop, close)
                    if len(run[0]) >= _KEY_LINE
                ]
        elif found and not _KEY_ENDS.match(text, stop):
            safe = False  # the key goes on in a way that is not known
        spans += found
    return spans, safe


# --- code inside a text ---------------------------------------------------------------------------

_PYTHON = frozenset({".py", ".pyi"})
_CSHARP = frozenset({".cs", ".razor", ".cshtml"})
_TEMPLATES = frozenset(".js .jsx .mjs .cjs .ts .tsx .mts .cts .vue .svelte".split())
_F_STRING = re.compile(r"(?<!\w)(?:[fF][rR]?|[rR][fF])(?P<quote>\"\"\"|\'\'\'|\"|\')")
_DOLLAR_STRING = re.compile(r"(?:\$@?|@\$)(?P<quote>\")")
_VARIABLE = re.compile(  # ${VAR}, ${VAR:-default}, ${VAR:?what to do when it is missing}
    r"\$\{[A-Za-z_]\w*(?::?(?P<op>[-=+?])(?P<value>(?:[^{}\n]|\$\{[^{}\n]*\})*))?\}"
)
_INNER = re.compile(r"\"(?P<d>(?:[^\"\\\n]|\\.)*)\"|'(?P<s>(?:[^'\\\n]|\\.)*)'")
_KEY_NAME = re.compile(r"[A-Za-z_ ./:-]*")
_STOP = re.compile(r"[\s;&\"'`<>,)]")
_LONGEST = 500  # of the code in one pair of braces


def _closing(text: str, start: int, several_lines: bool) -> int | None:
    """The end of the code whose `{` stands right before `start`; None when it does not close."""
    depth, at, limit = 1, start, min(len(text), start + _LONGEST)
    while at < limit:
        char = text[at]
        if char in "\"'":
            literal = _INNER.match(text, at)
            if literal is None:
                return None
            at = literal.end()
            continue
        if char == "\n" and not several_lines:
            return None
        depth += (char in "{[(") - (char in "}])")
        at += 1
        if depth == 0:
            return at if char == "}" else None
    return None


def _in_strings(text: str, opening: re.Pattern[str]) -> Iterator[Span]:
    """The `{...}` of f-strings and of their like in C#."""
    position = 0
    while (found := opening.search(text, position)) is not None:
        quote = found["quote"]
        at = found.end()
        while at < len(text) and not text.startswith(quote, at):
            if text[at] == "\n" and len(quote) == 1:
                break
            if text[at] == "\\" or text.startswith("{{", at):
                at += 2
            elif text[at] == "{":
                end = _closing(text, at + 1, len(quote) == 3)
                if end is not None:
                    yield at, end
                at = end or at + 1
            else:
                at += 1
        position = max(at, found.end())


def _code_in(text: str, suffix: str) -> list[Span]:
    """Where a text holds code and not its own words, by the language of the file."""
    spans = [found.span() for found in _VARIABLE.finditer(text)]
    if suffix in _PYTHON:
        spans += _in_strings(text, _F_STRING)
    elif suffix in _CSHARP:
        spans += _in_strings(text, _DOLLAR_STRING)
    elif suffix in _TEMPLATES:
        for literal in _TICKS.finditer(text):
            at = literal.start()
            while (at := text.find("${", at, literal.end())) >= 0:
                end = _closing(text, at + 2, True)
                if end is not None and end <= literal.end():
                    spans.append((at, end))
                at = end or at + 2
    return _merged(spans)


def _held(text: str, code: Span) -> Iterator[Span]:
    """What is secret inside code that stands where a secret belongs: a string it gives back. The
    name of a key or a header (`env["DB_TOKEN"]`) is none."""
    variable = _VARIABLE.fullmatch(text, *code)
    if variable is not None:
        if variable["value"] and variable["op"] != "?":
            span = _value_span(text, *variable.span("value"))
            if span is not None:
                yield span
        return
    for literal in _INNER.finditer(text, *code):
        group = "d" if literal["d"] is not None else "s"
        value = literal[group]
        asked = text[: literal.start()].rstrip()[-1:] in ("[", "(")
        if len(value) < 6 or value == MASK:
            continue
        if asked and (_KEY_NAME.fullmatch(value) or is_secret_name(value)):
            continue
        yield literal.span(group)


def _without_code(text: str, span: Span, code: list[Span]) -> Iterator[Span]:
    """The parts of a value that are not code. A pattern may have stopped in the middle of the
    code: what follows it is a part of the value too."""
    at, end = span
    if not any(first < end and at < last for first, last in code):
        yield span
        return
    for first, last in code:
        if last <= at:
            continue
        if first >= end:
            break
        if first < at:  # the value begins inside code: only a string there can be one
            if _VARIABLE.fullmatch(text, first, last):  # in its default: a password in a URL, say
                yield at, min(end, last - 1)
            elif any(q.start() < at <= q.end() for q in _INNER.finditer(text, first, last)):
                yield at, min(end, last)
            at = last
            if at >= end:
                return
            continue
        if any(char.isalnum() for char in text[at:first]):
            yield at, first
        yield from _held(text, (first, last))
        at = last
        if last >= end:
            stop = _STOP.search(text, last)
            following = next((one for one, _ in code if one >= last), len(text))
            end = min(stop.start() if stop else len(text), len(text))
            if following < end:
                end = max(end, following + 1)
    if at < end and any(char.isalnum() for char in text[at:end]):
        yield at, end


# --- what is found everywhere, and by names -------------------------------------------------------


def _parts(text: str, start: int, end: int) -> Iterator[Span]:
    """The secret parts of `Server=x;User=y;Password=z` between two offsets."""
    several = ";" in text[start:end]
    for part in _PART.finditer(text, start, end):
        if not is_secret_name(part["name"]):
            continue
        first, last = part.span("value")
        if text[first] == "'":
            first, last = first + 1, last - 1
        elif not several:  # host=x password=y user=z
            words = text[first:last].split(maxsplit=1)
            if not words:
                continue  # "password= " and nothing after it
            last = first + len(words[0])
        span = _value_span(text, first, last)
        if span is not None:
            yield span


def _everywhere(text: str, ticks: bool) -> Iterator[Span]:
    for pattern in (_BEARER, _URL_PASSWORD, _URL_TOKEN, _SQL_PASSWORD, _USER_FLAG):
        for found in pattern.finditer(text):
            span = _value_span(text, *found.span("value"))
            if span is not None:
                yield span
    for pattern in (_STRING, _TICKS) if ticks else (_STRING,):
        for literal in pattern.finditer(text):
            if "=" in literal[0]:
                yield from _parts(text, literal.start() + 1, literal.end() - 1)


# --- names and values, by how a file writes them --------------------------------------------------

_TYPE = r"(?:[ \t]*\??:[ \t]*[^=\n\"'`(){}]{1,60}?|[ \t]+[\w.*\[\]<>?]{1,40})?"
_LITERAL = (  # only a backtick and three quotes go on over a line
    r"(?:[rbfuRBFU@$&]{0,2})(?:"
    r"(?P<three>\"\"\"|''')(?P<long>.*?)(?P=three)"
    r"|(?P<quote>[\"'])(?P<value>(?:\\.|(?!(?P=quote))[^\\\n])*)(?P=quote)"
    r"|`(?P<ticks>(?:\\.|[^`\\])*)`)"
)
_ASSIGNED = re.compile(
    r"(?<![\w-])[\[:]?(?P<q>[\"']?)(?P<name>[A-Za-z_$][\w$.-]{0,80})(?P=q)\]?"
    + _TYPE
    # an operator, or the bracket of set_password("..."), or the comma of getenv("X", "...")
    + r"\s*(?P<op>===?|!==?|=>|:=|=|:|\(|,)\s*"
    + _LITERAL,
    re.DOTALL,
)
_SETTERS = frozenset({"set", "with", "use", "add"})
_VALUE_ATTRIBUTES = frozenset({"value", "defaultvalue", "initialvalue", "default", "content"})
_LINE = re.compile(  # name: value, name = value, ENV name value
    r"^(?P<lead>[ \t]*(?:(?:[#;>*-]|//|export|set|SET|ENV|ARG|LABEL)[ \t]+)*)"
    r"(?P<q>[\"']?)(?P<name>[A-Za-z_][\w.-]{0,100})(?P=q)(?P<op>[ \t]*[:=][ \t]*|[ \t]+)"
    r"(?P<value>[^\r\n]*)$",
    re.MULTILINE,
)
_WORD = re.compile(  # NAME=value and --name value, anywhere in a line
    r"(?<![\w.-])(?:--?(?P<flag>[A-Za-z_][\w.-]{0,100})[= ]|(?P<name>[A-Za-z_][\w.-]{0,100})=)"
    r"(?P<value>\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|\"'`,)]+)"
)
_EXPRESSION = re.compile(r"[A-Za-z_][\w.]*\(.*")  # password = read_password(...)
_XML = re.compile(r"<(?P<name>[A-Za-z][\w.:-]{0,80})>(?P<value>[^<>\n]+)</(?P=name)>")
_XML_PAIR = re.compile(
    r"\b(?:key|name)\s*=\s*\"(?P<name>[^\"\n]+)\"\s+value\s*=\s*\"(?P<value>[^\"\n]*)\"",
    re.IGNORECASE,
)

_CODE = frozenset(
    ".py .pyi .js .jsx .mjs .cjs .ts .tsx .mts .cts .cs .java .go .rs .php .rb .kt .kts .swift "
    ".scala .c .h .cc .cpp .hpp .m .dart .ex .exs .lua .vue .svelte .html .htm .css .scss .r .jl "
    ".sql .proto .graphql .groovy .gradle .fs .vb .razor .cshtml .erb .clj .hs .zig".split()
)
_TICKED = frozenset(".js .jsx .mjs .cjs .ts .tsx .mts .cts .go .vue .svelte".split())
_PROSE = frozenset({".md", ".mdx", ".txt", ".rst", ".adoc", ""})


def _assigned(text: str) -> Iterator[Span]:
    """String literals given to a name that says it is a secret."""
    position = 0
    while (found := _ASSIGNED.search(text, position)) is not None:
        # An assignment can hide in the value of another: look again right after the name.
        position = found.end("name")
        group = next(g for g in ("long", "value", "ticks") if found[g] is not None)
        name, operator, value = found["name"], found["op"], found[group]
        if not is_secret_name(name):
            continue
        words = _words(name)
        if operator == "(" and not (words[0] in _SETTERS or text[found.start("name") - 1] == "."):
            continue
        if operator == "," and not (found["q"] and text[: found.start()].rstrip().endswith("(")):
            continue
        between = text[found.end("name") + len(found["q"]) : found.start("op")].strip(" \t]")
        if found["q"] and re.match(r"\w", between) and between.lower() not in _VALUE_ATTRIBUTES:
            continue  # type="password" autoComplete="off": another attribute, not its value
        if words[-1] == "token" and (len(value) < 8 or " " in value):
            continue  # the token of a parser: token == "("
        span = _value_span(text, *found.span(group))
        if span is not None:
            yield span


def _unquoted(text: str, start: int, end: int, comment: bool = True) -> Span:
    """The value from `start` to the end of its line, without quotes and a comment behind it."""
    value = text[start:end]
    if value[:1] in ("'", '"'):
        close = value.find(value[0], 1)
        while close > 0 and value[close - 1] == "\\":
            close = value.find(value[0], close + 1)
        return start + 1, (start + close if close > 0 else end)
    if comment:
        found = re.search(r"\s+#", value)
        if found is not None:
            end = start + found.start()
    return start, end


def _lines(text: str, prose: bool, docker: bool) -> Iterator[Span]:
    """Values of configuration written line by line, and of the examples in a text."""
    for found in _LINE.finditer(text):
        if not is_secret_name(found["name"]):
            continue
        if found["op"].isspace() and not (docker and "ENV" in found["lead"]):
            continue
        first, last = _unquoted(text, *found.span("value"))
        if text[first:last].rstrip(" ,") in ("{", "[", "|", ">", "|-", ">-", "|+", ">+", ""):
            continue
        if prose and (" " in text[first:last].strip() or _EXPRESSION.fullmatch(text, first, last)):
            continue  # a sentence: "Token: what you get from the service", or code
        span = _value_span(text, first, last)
        if span is not None:
            yield span
    for found in _WORD.finditer(text):
        if not is_secret_name(found["flag"] or found["name"]):
            continue
        first, last = _unquoted(text, *found.span("value"), comment=False)
        if prose and first == found.start("value") and is_secret_name(text[first:last]):
            continue  # code in a text: login(password=password)
        span = _value_span(text, first, last)
        if span is not None:
            yield span


def _xml(text: str) -> Iterator[Span]:
    for pattern in (_XML, _XML_PAIR):
        for found in pattern.finditer(text):
            if is_secret_name(found["name"]):
                span = _value_span(text, *found.span("value"))
                if span is not None:
                    yield span


# --- YAML and JSON, by their structure ------------------------------------------------------------

_SCALARS = frozenset(
    "plain_scalar double_quote_scalar single_quote_scalar block_scalar string number".split()
)
_COUNT = re.compile(r"[\d.,_]+")
_PAIRS = frozenset({"block_mapping_pair", "flow_pair", "pair"})
_MAPPINGS = frozenset({"block_mapping", "flow_mapping", "object"})
_NAMES = frozenset({"name", "key"})
_VALUES = frozenset({"value", "default", "example", "data"})
# Below `secrets:` these say where a secret is kept, not what it is.
_PLACES = frozenset(
    "file external name driver environment source target description required type mode uid gid "
    "secretname keyvaulturl provider username user".split()
)


class _Tree:
    """The scalars of a YAML or JSON file that hold secrets."""

    def __init__(self, data: bytes, language: Language) -> None:
        self._data = data
        self.root = Parser(language).parse(data).root_node
        self.spans: list[Span] = []  # in bytes

    def text(self, node: Node) -> str:
        return self._data[node.start_byte : node.end_byte].decode("utf-8", errors="replace")

    def find(self) -> list[Span]:
        # (node, all: every scalar below is secret, listed: so are those of a list or a `value`)
        stack: list[tuple[Node, bool, bool]] = [(self.root, False, False)]
        while stack:
            node, everything, listed = stack.pop()
            if node.type in _SCALARS:
                if everything or listed:
                    self._take(node)
            elif node.type in _MAPPINGS:
                pairs = [child for child in node.named_children if child.type in _PAIRS]
                stack += self._mapping(pairs, everything, listed)
            else:
                stack += [(child, everything, listed) for child in node.named_children]
        return self.spans

    def _mapping(
        self, pairs: list[Node], everything: bool, listed: bool
    ) -> Iterator[tuple[Node, bool, bool]]:
        named = [(self._scalar(p.child_by_field_name("key")), p) for p in pairs]
        plain = {
            key.lower(): self._scalar(pair.child_by_field_name("value")) for key, pair in named
        }
        kubernetes = plain.get("kind") == "Secret"
        # {name: DB_PASSWORD, value: ...}
        labelled = any(is_secret_name(plain.get(name, "")) for name in _NAMES)
        for key, pair in named:
            value = pair.child_by_field_name("value")
            if value is None:
                continue
            low = key.lower()
            if kubernetes and low in ("data", "stringdata"):
                yield value, True, False
            elif everything:
                yield value, low not in _PLACES, False
            elif _is_group_name(key):
                if not _COUNT.fullmatch(self._scalar(value)):  # max_tokens: 500
                    yield value, True, False
            elif is_secret_name(key):
                yield value, False, True
            else:
                yield value, False, low in _VALUES and (labelled or listed)

    def _scalar(self, node: Node | None) -> str:
        """The text of a key or a plain value; empty for anything that is not one scalar."""
        while node is not None and node.type not in _SCALARS:
            node = node.named_children[-1] if node.named_child_count else None
            if node is not None and node.type in _PAIRS | _MAPPINGS:
                return ""
        return self.text(node).strip("\"'") if node is not None else ""

    def _take(self, node: Node) -> None:
        start, end = node.start_byte, node.end_byte
        if node.type in ("double_quote_scalar", "single_quote_scalar", "string"):
            start, end = start + 1, end - 1
        elif node.type == "block_scalar":  # keep the line of the "|"
            newline = self._data.find(b"\n", start, end)
            if newline < 0:
                return
            start = newline + 1
        self.spans.append((start, end))


_OPEN = re.compile(
    r"^[ \t\"'-]*(?P<name>[A-Za-z_][\w.-]*)[\"']?[ \t]*:[ \t]*"
    r"(?:[\[{|>][^\r\n]*|[\"'][^\"'\r\n]*)?,?\r?$",
    re.MULTILINE,
)


def _structured(text: str, language: Language) -> tuple[list[Span], bool]:
    """Secrets by structure; not safe when the file does not parse and a secret name has a value
    that goes on over more than its line."""
    data = text.encode("utf-8", errors="surrogateescape")
    tree = _Tree(data, language)
    if tree.root.has_error:
        return [], not any(is_secret_name(found["name"]) for found in _OPEN.finditer(text))
    spans = []
    for start, end in tree.find():
        first = len(data[:start].decode("utf-8", errors="surrogateescape"))
        last = first + len(data[start:end].decode("utf-8", errors="surrogateescape"))
        span = _value_span(text, first, last)
        if span is not None:
            spans.append(span)
    return spans, True


# --- the whole ------------------------------------------------------------------------------------


def _find(text: str, path: str) -> tuple[list[Span], bool]:
    name = PurePosixPath(path).name.lower()
    suffix = PurePosixPath(name).suffix
    keys, safe = _private_keys(text)
    keys += [found.span() for found in _FORMATS.finditer(text)]  # wherever they stand
    spans = [*_everywhere(text, ticks=suffix in _TICKED), *_assigned(text)]
    if suffix not in _CODE:
        docker = name.startswith("dockerfile") or suffix == ".dockerfile"
        spans += _lines(text, suffix in _PROSE and not docker and name != "makefile", docker)
        spans += _xml(text)
    if suffix not in _CODE and suffix not in _PROSE:
        for line in re.finditer(r"[^\r\n]*;[^\r\n]*", text):  # a connection string without quotes
            if "=" in line[0] and '"' not in line[0]:
                spans += _parts(text, *line.span())
    if suffix in (".yaml", ".yml", ".json", ".jsonc", ".json5"):
        language = _YAML if suffix in (".yaml", ".yml") else _JSON
        found, whole = _structured(text, language)
        spans += found
        safe = safe and whole
    if spans:
        code = _code_in(text, suffix)
        spans = [part for span in spans for part in _without_code(text, span, code)]
    return keys + spans, safe


def _merged(spans: list[Span]) -> list[Span]:
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        elif start < end:
            merged.append((start, end))
    return merged


def _replaced(text: str, spans: list[Span], json: bool) -> str:
    out, position = [], 0
    for start, end in spans:
        out.append(text[position:start])
        bare = json and text[start - 1 : start] in (" ", ":", "\n") and text[end - 1].isdigit()
        for number, line in enumerate(text[start:end].split("\n")):
            body = line.strip()
            if number:
                out.append("\n")
            if body:
                mask = f'"{MASK}"' if bare else MASK
                out.append(line.replace(body, mask, 1))
            else:
                out.append(line)
        position = end
    return "".join([*out, text[position:]])


def mask(source: bytes, path: str) -> Masked:
    """The file with every secret that is recognised taken out. Never raises because of the
    content. The number and the order of the lines do not change."""
    text = source.decode("utf-8", errors="surrogateescape")
    spans, safe = _find(text, path)
    chosen = _merged(spans)
    if not chosen:
        return Masked(source, 0, safe)
    json = path.lower().endswith((".json", ".jsonc", ".json5"))
    result = _replaced(text, chosen, json)
    # Taking one value out can leave or uncover another: what is still found is not taken lightly.
    again, still_safe = _find(result, path)
    left = any(MASK not in result[start:end] for start, end in _merged(again))
    return Masked(
        result.encode("utf-8", errors="surrogateescape"),
        len(chosen),
        safe and still_safe and not left,
    )
