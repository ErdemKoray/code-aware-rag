"""What stands between the browser and the server of a front end (S30): the `rewrites` of Next.js
and the `server.proxy` of Vite, a `Proxy` for each rule.

Both are values in a configuration file, so the evaluator reads them like any other value: through
`defineConfig(...)`, through functions that give the configuration, and for every way an open
condition can turn out. The facts are made when the project is linked.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import PurePosixPath

from coderag.adapters.contract import Extraction
from coderag.adapters.records import (
    MODULE,
    Concept,
    Confidence,
    Fact,
    Location,
    Proxy,
    UrlPath,
    symbol_id,
)
from coderag.adapters.typescript.evaluate import (
    NULL,
    Arr,
    Context,
    Evaluator,
    Fn,
    Null,
    Obj,
    Str,
    Value,
)
from coderag.adapters.typescript.expressions import Call, Expr, Member, Name, Other, Text
from coderag.adapters.typescript.link import ScriptLinker
from coderag.adapters.typescript.requests import COMPUTED, Address, read_url
from coderag.adapters.typescript.syntax import ScriptFile, key_of
from coderag.parsing.python import line_range

# (the prefix as it is written, the prefix, what takes its place)
Rule = tuple[str, str, Address]
Lines = dict[str, tuple[int, int]]

# What takes everything below, at the end of a source, `/api/:path*`, `/api/(.*)`; and the same at
# the end of a destination.
_TAKES_ALL = re.compile(r"/?(?::\w+(?:[*+]|\(.*\))|\(\.[*+]\))$")
_GIVES_ALL = re.compile(r"/?(?::\w+(?:[*+]|\(.*\))?|\$\d)$")
_VARIABLE = re.compile(r":(\w+)(?:\([^)]*\))?[?*+]?")
_ANY_END = re.compile(r"(?:/?\.\*|\(/\|\$\)|/)?\$?$")  # of a pattern: `^/api/.*`
_TRIED = "/<rest>"  # stands for what follows the prefix while a rewrite is tried
_MAX_AROUND = 5  # functions around a configuration


def is_config(path: str, tool: str) -> bool:
    """Whether a file is `next.config.ts`, `vite.config.js`, ..."""
    return PurePosixPath(path).name.startswith(f"{tool}.config.")


def lines_of(file: ScriptFile, tool: str) -> Lines | None:
    """Where each rule of a configuration stands, by its prefix as it is written."""
    if not is_config(file.path, tool):
        return None
    lines: Lines = {}
    for node in file.objects:
        for pair in node.named_children:
            if pair.type != "pair":
                continue
            key, value = key_of(pair.child_by_field_name("key")), pair.child_by_field_name("value")
            if key is not None and key.startswith(("/", "^")):
                lines.setdefault(key, line_range(pair))
            elif key == "source" and (source := key_of(value)) is not None:
                lines.setdefault(source, line_range(node))
    return lines or None


def proxies(
    linker: ScriptLinker, tool: str, rules: Callable[[Evaluator, Value], Iterable[Rule]]
) -> Iterator[Proxy]:
    """The rules in the configuration files of a tool, each once."""
    for reading in linker.readings:
        path = reading.path
        if not is_config(path, tool):
            continue
        found: dict[tuple[str, str | None], Rule] = {}
        for way in linker.evaluator.each_way(
            lambda p=path: list(rules(linker.evaluator, _exported(linker.evaluator, p)))
        ):
            for rule in way:  # another host in another environment is the same rule
                found.setdefault((rule[0], rule[2].path), rule)
        owner = linker.symbol(symbol_id(path, MODULE))
        lines = reading.notes.get(tool, {})
        for written, prefix, address in found.values():
            first, last = lines.get(written, (owner.start_line, owner.end_line))
            known = address.path is not None
            yield Proxy(
                location=Location(path, first, last),
                framework=tool,
                confidence=Confidence.HIGH if known else Confidence.LOW,
                owner=owner.id,
                derived_from=(owner.id,),
                prefix=UrlPath.of(prefix),
                target=UrlPath.of(address.path) if address.path is not None else None,
                host=address.host,
                open=None if known else address.open or COMPUTED,
            )


def _exported(evaluator: Evaluator, path: str) -> Value:
    """The object a configuration file exports."""
    written = evaluator.notes[path].exports.get("default")
    return _object(evaluator, written, Context(path), 0) if written is not None else NULL


def _object(evaluator: Evaluator, written: Expr, context: Context, depth: int) -> Value:
    """The object behind an expression, without the functions of tools that are around it."""
    if depth > _MAX_AROUND:
        return NULL
    if isinstance(written, Name):
        holder = evaluator.notes[context.path].scopes[0].values.get(written.name)
        if isinstance(holder, Call):
            return _object(evaluator, holder, Context(context.path), depth + 1)
    value = evaluator.value(written, context)
    if isinstance(value, Fn):  # ({ mode }) => ({ ... })
        scope = evaluator.notes[value.path].scopes[value.scope]
        if scope.returns is None:
            return NULL
        return _object(
            evaluator, scope.returns, Context(value.path, value.scope, value.frame), depth + 1
        )
    if not isinstance(value, Obj) and isinstance(written, Call):
        for argument in written.arguments:  # defineConfig({ ... }), withPlugins(config)
            found = _object(evaluator, argument, context, depth + 1)
            if isinstance(found, Obj):
                return found
    return value


def _braces(path: str) -> str:
    """`/:version/users` with its variables as the contract writes them."""
    return _VARIABLE.sub(r"{\1}", path)


# --- Next.js --------------------------------------------------------------------------------------


def next_rules(evaluator: Evaluator, config: Value) -> Iterator[Rule]:
    """`rewrites` gives a list of `{ source, destination }`, or up to three such lists."""
    given = evaluator.member(config, "rewrites") if isinstance(config, Obj) else NULL
    if isinstance(given, Fn):
        given = evaluator.returned(given, ())
    lists = [given]
    if isinstance(given, Obj):
        names = ("beforeFiles", "afterFiles", "fallback")
        lists = [evaluator.member(given, name) for name in names]
    for one in lists:
        for item in one.items if isinstance(one, Arr) else ():
            rule = evaluator.value(item, one.context) if isinstance(one, Arr) else NULL
            if isinstance(rule, Obj):
                source = evaluator.member(rule, "source")
                written = source.literal if isinstance(source, Str) else None
                if written:
                    yield from _rewrite(written, read_url(evaluator.member(rule, "destination")))


def _rewrite(source: str, sent: Address) -> Iterator[Rule]:
    before = _TAKES_ALL.sub("", source)
    if sent.path is None:
        yield source, _braces(before) or "/", sent
    elif before == source:  # one address, and nothing below it
        yield source, _braces(source), Address(_braces(sent.path), sent.host)
    elif (after := _GIVES_ALL.sub("", sent.path)) != sent.path:
        yield source, _braces(before) or "/", Address(_braces(after) or "/", sent.host)
    # else everything goes to one address: a page, and no way to the server


# --- Vite -----------------------------------------------------------------------------------------


def vite_rules(evaluator: Evaluator, config: Value) -> Iterator[Rule]:
    """`server.proxy` is an object: a prefix, and where it goes as a text or with options."""
    if isinstance(config, Obj):
        server = evaluator.member(config, "server")
        yield from _vite_entries(evaluator, evaluator.member(server, "proxy"))


def _vite_entries(evaluator: Evaluator, given: Value) -> Iterator[Rule]:
    if not isinstance(given, Obj):
        return
    for key, written in given.entries:
        value = evaluator.value(written, given.context)
        if key is None:
            yield from _vite_entries(evaluator, value)
            continue
        target, rewrite = value, NULL
        if isinstance(value, Obj):
            target = evaluator.member(value, "target")
            rewrite = evaluator.member(value, "rewrite")
        prefix = key
        if key.startswith("^"):
            prefix = re.sub(r"\\(.)", r"\1", _ANY_END.sub("", key[1:]))
        sent = read_url(target)
        after = prefix if isinstance(rewrite, Null) else _rewritten(evaluator, rewrite, prefix)
        if after is None:
            yield key, prefix, Address(None, sent.host, open=COMPUTED)
        else:
            parts = [part.strip("/") for part in (sent.path or "", after)]
            path = "/" + "/".join(part for part in parts if part)
            yield key, prefix, Address(path, sent.host)


def _rewritten(evaluator: Evaluator, function: Value, prefix: str) -> str | None:
    """What `(path) => path.replace(/^\\/api/, "")` makes of a prefix; None when that is not such a
    function."""
    if not isinstance(function, Fn):
        return None
    tried = prefix + _TRIED
    match evaluator.notes[function.path].scopes[function.scope].returns:
        case Call(Member(_, "replace"), (Other(pattern), Text(new))) if pattern.startswith("/"):
            by = re.sub(r"\$(\d)", r"\\\1", new)
            try:
                made = re.sub(pattern[1:].rpartition("/")[0], by, tried, count=1)
            except re.error:
                return None
        case Call(Member(_, "replace"), (Text(old), Text(new))):
            made = tried.replace(old, new, 1)
        case _:
            return None
    return made.removesuffix(_TRIED) if made.endswith(_TRIED) else None


class ViteExtractor:
    name = "vite"
    version = 1
    capabilities = frozenset({Concept.PROXY})

    def extract(self, file: ScriptFile) -> Extraction:
        """No facts, only where the rules are written: the facts are made when linking."""
        return Extraction(notes=lines_of(file, self.name))

    def link(self, linker: ScriptLinker) -> Iterable[Fact]:
        return proxies(linker, self.name, vite_rules)
