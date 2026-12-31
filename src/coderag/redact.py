"""Take secrets out of a file before anything is made of it (S26).

`mask` works on the bytes of a file, before a reader sees them, so no chunk, symbol, embedding text
or payload can hold what it took out. Lines stay where they are: a value becomes `MASKED_SECRET`,
one per line it covers, and a citation still names the right lines.

What is looked for:

- keys in a known format (AWS, GitHub, Stripe, ...), private key blocks, bearer tokens;
- the password in a URL and in a connection string;
- the value of a name that says it is secret (`password`, `client_secret`, `API_KEY`, ...). In code
  only a string literal counts; in a configuration file any value does, also below such a name.

A value that only refers to a secret (`${DB_PASSWORD}`, `{{ .Values.token }}`) stays. When something
secret is there and its end cannot be told, the result is not `safe` and the file must be left out.
A secret under a harmless name and in no known format is not recognised.

Nothing here logs, and no exception carries a value.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath

import tree_sitter_json
import tree_sitter_yaml
from tree_sitter import Language, Node, Parser

VERSION = 1  # goes up when the same file is masked differently than before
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
_DEFAULT = re.compile(r"\$\{\w+:?[-?=](?P<value>.*)\}")  # ${VAR:-default}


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
_KEY_BODY = re.compile(r"\\[nrt]|(?P<run>[A-Za-z0-9+/=]{2,})")
_KEY_FOLLOWS = re.compile(r"(?:\s|\\[nrt]|[\"'+,.\\])*[A-Za-z0-9+/=]{24,}")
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


def _private_keys(text: str) -> tuple[list[Span], bool]:
    spans: list[Span] = []
    safe = True
    for begin in _KEY_BEGIN.finditer(text):
        end = text.find(f"-----END {begin['label']}-----", begin.end())
        following = _KEY_BEGIN.search(text, begin.end())
        if end < 0 or (following is not None and following.start() < end):
            # The header alone, as code that looks for one has it, gives nothing away.
            safe = safe and _KEY_FOLLOWS.match(text, begin.end()) is None
            continue
        spans += [
            found.span("run")
            for found in _KEY_BODY.finditer(text, begin.end(), end)
            if found["run"] and found["run"] not in MASK.split("_")
        ]
    return spans, safe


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
    for found in _FORMATS.finditer(text):
        yield found.span()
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
    spans, safe = _private_keys(text)
    spans += _everywhere(text, ticks=suffix in _TICKED)
    spans += _assigned(text)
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
    return spans, safe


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
