"""The whole paths of the routes of FastAPI (S30).

A route says only the end of its path. Before it come the prefix of its router, the prefix the
router is included with, and the same again for every router and mounted application on the way to
the application that is served. They are written in several files, so they are put together when a
project is linked, out of what each file says about its values (`expressions`, `evaluate`).

A router that is included twice has its routes at both places. One that is included nowhere, or
only under a prefix that cannot be read, keeps an incomplete path (`prefix_complete` is False).
"""

import ast
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace

from coderag.adapters.python.evaluate import UNSET, Context, Evaluator, Tail, Thing, Value
from coderag.adapters.python.expressions import (
    Expr,
    FileValues,
    Member,
    Site,
    read_values,
    shown,
)
from coderag.adapters.python.link import PythonLinker
from coderag.adapters.python.syntax import PythonFile
from coderag.adapters.records import (
    MODULE,
    Confidence,
    Endpoint,
    Fact,
    Location,
    Mount,
    Ref,
    Symbol,
    UrlPath,
)
from coderag.chunking.builtin_names import BUILTIN_NAMES
from coderag.scan import is_test_path

HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})
ROUTE_DECORATORS = HTTP_METHODS | {"websocket", "api_route"}
_ROUTE_CALLS = frozenset({"add_api_route", "add_api_websocket_route"})
_INCLUDE, _MOUNT = "include_router", "mount"
# A file without any of these has no router; only what its names are set to is kept.
_SIGNS = (b"fastapi", b"APIRouter", b"include_router")
_MOST_PATHS = 16  # of one route


# --- reading --------------------------------------------------------------------------------------


def _wanted(call: ast.Call, decorates: bool) -> bool:
    """Calls that make or join routes, and those that hand something to a function: a router can be
    made in one function and included in another."""
    function = call.func
    if isinstance(function, ast.Attribute):
        if function.attr in HTTP_METHODS or function.attr in ROUTE_DECORATORS:
            return decorates
        if function.attr in _ROUTE_CALLS or function.attr in (_INCLUDE, _MOUNT):
            return True
    elif not isinstance(function, ast.Name) or function.id in BUILTIN_NAMES:
        return False
    return not decorates and bool(call.args or call.keywords)


def router_values(file: PythonFile) -> FileValues:
    if file.tree is None:
        return FileValues()
    has_routers = any(sign in file.source for sign in _SIGNS)
    return read_values(file.tree, _wanted if has_routers else None)


# --- linking --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Path:
    """The beginning of a path, or all of it."""

    text: str = ""
    whole: bool = True  # it starts at the application, and nothing on the way is unknown
    through: tuple[str, ...] = ()  # the ids of the symbols that put it together

    def then(self, value: Value, through: tuple[str, ...] = ()) -> "_Path":
        """This path with what follows it."""
        by = (*self.through, *through)
        if isinstance(value, str):
            return _Path(self.text + value, self.whole, by)
        return _Path(value.text if isinstance(value, Tail) else "", False, by)


@dataclass(frozen=True, slots=True)
class _Included:
    """A router or an application that is put on another one."""

    parent: Thing | None  # None: that is not known
    prefix: Value
    symbol: str  # where that is written


class Routing:
    """The routers of a project and the routes on them."""

    def __init__(self, linker: PythonLinker, files: dict[str, FileValues], framework: str) -> None:
        self._linker = linker
        self._files = files
        self._framework = framework
        self._symbols = {reading.path: reading.symbols for reading in linker.readings}
        self._evaluator = Evaluator(files, linker.modules, linker.imports)
        self._starts: dict[Thing, tuple[_Path, ...]] = {}
        self._included: dict[Thing, dict[_Included, None]] = defaultdict(dict)
        self._mounts: dict[tuple, Fact] = {}
        for path, site in self._sites((_INCLUDE, _MOUNT)):
            self._include(path, site)

    def facts(self) -> Iterator[Fact]:
        """The prefixes that are given to routers, and every route with each whole path it has."""
        yield from self._mounts.values()
        written: dict[tuple[str, int], list[Endpoint]] = defaultdict(list)
        for fact in self._linker.facts:
            if isinstance(fact, Endpoint) and fact.framework == self._framework:
                written[fact.location.path, fact.location.start_line].append(fact)
        for path, site in self._sites(ROUTE_DECORATORS | _ROUTE_CALLS):
            if (site.decorates is None) == (_name_of(site) in _ROUTE_CALLS):
                yield from self._route(path, site, written.get((path, site.line), ()))

    def _sites(self, names: frozenset[str] | tuple[str, ...]) -> Iterator[tuple[str, Site]]:
        for path, values in self._files.items():
            for site in values.sites:
                if isinstance(site.call.function, Member) and _name_of(site) in names:
                    yield path, site

    # --- routers ---------------------------------------------------------------------------------

    def _group(self, expr: Expr | None, context: Context) -> Thing | None:
        """The router or the application an expression stands for."""
        if isinstance(expr, Member) and expr.name == "router":  # `app.router` is the application
            of = self._evaluator.value(expr.of, context)
            if isinstance(of, Thing) and self._is(of, "FastAPI"):
                return of
        value = self._evaluator.value(expr, context)
        return value if isinstance(value, Thing) else None

    def _is(self, thing: Thing, name: str) -> bool:
        family = self._evaluator.family(thing)
        return any(of.rpartition(".")[2] == name for of in family)

    def _own_prefix(self, group: Thing) -> Value:
        given = dict(group.named)
        if "prefix" not in given or given["prefix"] == UNSET or self._is(group, "FastAPI"):
            return ""
        return given["prefix"]

    def _include(self, path: str, site: Site) -> None:
        """Note what an `include_router` or a `mount` puts on what."""
        call, symbol = site.call, self._symbol_at(path, site.line, site.end_line)
        assert isinstance(call.function, Member)
        is_mount = call.function.name == _MOUNT
        what = call.argument(1, "app") if is_mount else call.argument(0, "router")
        before = call.argument(0, "path") if is_mount else dict(call.named).get("prefix")
        for context in self._evaluator.contexts(path, site):
            child = self._group(what, context)
            if child is None or not (self._is(child, "APIRouter") or self._is(child, "FastAPI")):
                continue
            if is_test_path(path) and not is_test_path(child.path):
                continue  # a test puts a router on an application of its own
            parent = self._group(call.function.of, context)
            prefix = "" if before is None else self._evaluator.value(before, context)
            prefix = "" if prefix == UNSET else prefix
            self._included[child][_Included(parent, prefix, symbol.id)] = None
            if isinstance(prefix, str) and prefix.strip("/"):
                mount = Mount(
                    location=Location(path, site.line, site.end_line),
                    framework=self._framework,
                    confidence=Confidence.HIGH if parent is not None else Confidence.MEDIUM,
                    owner=symbol.id,
                    derived_from=(symbol.id,),
                    prefix=UrlPath.of(prefix),
                    target=Ref(shown(what) if what is not None else "..."),
                    group=Ref(shown(call.function.of)),
                )
                self._mounts.setdefault((path, site.line, site.call.column, prefix), mount)

    def _starts_of(self, group: Thing) -> tuple[_Path, ...]:
        """What comes before the prefix of a router: one beginning for each way to it."""
        if group not in self._starts:
            self._starts[group] = ()  # a router that is included in itself has no beginning
            found: dict[_Path, None] = {}
            for included in self._included.get(group, ()):
                parent = included.parent
                before = [_Path(whole=False)] if parent is None else self._starts_of(parent)
                own = "" if parent is None else self._own_prefix(parent)
                for start in before:
                    found[start.then(own).then(included.prefix, (included.symbol,))] = None
            whole = [start for start in found if start.whole]
            if not found:
                whole = [_Path(whole=self._is(group, "FastAPI"))]
            self._starts[group] = tuple(whole or found)[:_MOST_PATHS]
        return self._starts[group]

    # --- routes ----------------------------------------------------------------------------------

    def _route(self, path: str, site: Site, written: list[Endpoint] | tuple) -> Iterator[Endpoint]:
        """The whole paths of a route. `written` is what its file alone shows of it."""
        call = site.call
        assert isinstance(call.function, Member)
        found: dict[tuple[str, str], _Path] = {}
        known = False
        for context in self._evaluator.contexts(path, site):
            group = self._group(call.function.of, context)
            if group is None:
                continue
            known = known or self._is(group, "FastAPI") or self._is(group, "APIRouter")
            own = self._evaluator.value(call.argument(0, "path"), context)
            if not written and not (isinstance(own, str) or (isinstance(own, Tail) and own.text)):
                continue
            methods = [e.method for e in written] or self._methods(site, context)
            for start in self._starts_of(group):
                whole = start.then(self._own_prefix(group)).then(own)
                for method in methods:
                    found.setdefault((method, whole.text or "/"), whole)
        for (method, text), whole in list(found.items())[: _MOST_PATHS * 8]:
            confidence = Confidence.HIGH if whole.whole and known else Confidence.MEDIUM
            url = UrlPath.of(text)
            fact = next((e for e in written if e.method == method), None)
            if fact is not None:
                if (fact.path.raw, fact.prefix_complete) == (text, whole.whole):
                    continue
                source, made = fact.id, replace(fact, id="", confidence=confidence, path=url)
            else:
                if not known:
                    continue  # `add_api_route` of something that is no router
                symbol = self._symbol_at(path, site.line, site.end_line)
                handler = site.decorates or shown(call.argument(1, "endpoint") or call.function)
                source = symbol.id
                made = Endpoint(
                    location=Location(path, site.line, site.end_line),
                    framework=self._framework,
                    confidence=confidence,
                    owner=symbol.id,
                    method=method,
                    path=url,
                    handler=Ref(handler),
                    group=Ref(shown(call.function.of)),
                )
            sources = tuple(dict.fromkeys((source, *whole.through)))
            yield replace(made, prefix_complete=whole.whole, derived_from=sources)

    def _methods(self, site: Site, context: Context) -> list[str]:
        name = _name_of(site)
        if name in HTTP_METHODS:
            return [name.upper()]
        if name in ("websocket", "add_api_websocket_route"):
            return ["WEBSOCKET"]
        given = dict(site.call.named).get("methods")
        if given is None:
            return ["GET"]
        value = self._evaluator.value(given, context)
        named = value if isinstance(value, tuple) else ()
        return list(dict.fromkeys(m.upper() for m in named if isinstance(m, str) and m))

    def _symbol_at(self, path: str, line: int, end_line: int) -> Symbol:
        """The innermost definition that holds some lines, else the file."""
        around = [s for s in self._symbols[path] if s.start_line <= line <= end_line <= s.end_line]
        module = self._linker.named(path, MODULE)[0]
        inside = [symbol for symbol in around if symbol.id != module.id]
        return min(inside, key=lambda s: s.end_line - s.start_line, default=module)


def _name_of(site: Site) -> str:
    return site.call.function.name if isinstance(site.call.function, Member) else ""
