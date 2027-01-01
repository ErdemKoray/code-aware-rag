"""The requests a call sends (S28): `fetch`, axios and its instances, other clients, and functions
of the project that send one for whoever calls them.

`Requests.of_site` answers for one call. When the call goes to a function of the project that sends
a request to an address it is given (`request(path)`, `api.get(path)`), the request is that of the
function with the arguments of this call. So the place that says which address it wants is found
however many functions lie between it and `fetch`.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from coderag.adapters.typescript.evaluate import (
    NULL,
    OPENAPI,
    SAYS_PATH,
    SPREAD,
    VERBS,
    Bool,
    Client,
    Context,
    Edge,
    Evaluator,
    External,
    Fn,
    Global,
    Null,
    Obj,
    Place,
    Str,
    Value,
    Var,
    Verb,
)
from coderag.adapters.typescript.expressions import Call, Expr, Function, New

PARAMETER = "parameter"  # the callers of the function say the address
COMPUTED = "computed"

_FETCHES = frozenset({"node-fetch", "cross-fetch", "isomorphic-fetch", "undici", "ofetch"})
_CLIENTS = frozenset({"ky", "got", "superagent", "needle", "wretch"})
_SERVERS = frozenset(  # app.get("/users", ...) registers a route there
    "express hono koa fastify @koa/router koa-router restify find-my-way itty-router polka "
    "@hono/node-server @hono/zod-openapi msw nock supertest global:Map global:Set "
    "global:URLSearchParams global:Headers global:FormData".split()
)
_IS_QUERY = re.compile(r"(?i)(?:query|search|param|params|qs|suffix|filter|filters)(?:\W|$)")
_HOST = re.compile(r"([a-z][a-z0-9+.-]*:)?//", re.IGNORECASE)
# What needs nothing more to be a host: `localhost`, `api.example.com`, `10.0.0.1`, `backend:8000`
_WHOLE_HOST = re.compile(r"(?:^localhost|\.[a-z]{2,}|\.\d+|:\d+)$", re.IGNORECASE)
# `/users/{id}`: braces around a name are of a variable that something fills in
_BRACES = re.compile(r"(\{\w+\})|[{}]")
_KEEPS = re.compile(r"caches?(?:\.|$)", re.IGNORECASE)  # `cache.put("/", copy)` asks nobody
_MAX_THROUGH = 8


@dataclass(frozen=True, slots=True)
class Address:
    """What a URL says."""

    path: str | None = None  # its variables in braces, no query; None: see `open`
    host: str | None = None
    prefix_complete: bool | None = None
    open: str | None = None
    given_to: frozenset[Place] = frozenset()  # the functions whose parameters decide it


@dataclass(frozen=True, slots=True)
class Request:
    client: str  # "fetch", "axios", ...
    method: str | None
    address: Address
    known: bool = True  # False: only the way it is written says that this is a request
    through: tuple[tuple[str, int], ...] = ()  # the calls (path, site) inside the functions it uses
    function: str | None = None  # the symbol of the function of the project that is called


def read_url(value: Value, base: Value | None = None) -> Address:
    """The host and the path of a URL. What stands before the path and is not known is left out."""
    parts = _list(value)
    if base is not None and not _is_whole(parts):
        before = _list(base)
        if before:
            slash = not (parts and isinstance(parts[0], str) and parts[0].startswith(("/", "?")))
            last = before[-1]
            if isinstance(last, str):
                before[-1] = last.rstrip("/")
            gap = ["/"] if slash and parts and not isinstance(parts[0], Var) else []
            parts = [*before, Edge(), *gap, *parts]
    parts = _before_query(parts)
    named = [part for part in parts if isinstance(part, str) and part]
    unknown = [part for part in parts if isinstance(part, Var)]
    given = frozenset(var.given_to for var in unknown if var.given_to is not None)
    if not named:
        if not unknown:  # fetch(""), or nothing at all
            return Address(open=COMPUTED)
        return Address(open=PARAMETER if given else COMPUTED, given_to=given)

    host: str | None = None
    complete = True
    leading = []
    while parts and not (isinstance(parts[0], str) and parts[0]):
        leading.append(parts.pop(0))
    if any(isinstance(part, Var) for part in leading):
        complete = False
    said = [part for part in leading if isinstance(part, Var) and part.given_to is not None]
    if said and SAYS_PATH.search(said[0].name) and not _has_words(parts):  # `${path}/${id}`
        assert said[0].given_to is not None
        return Address(None, None, complete, PARAMETER, frozenset({said[0].given_to}))
    first = parts[0]
    assert isinstance(first, str)
    match = _HOST.match(first)
    if match is not None and not any(isinstance(part, Var) for part in leading):
        parts[0] = first[match.end() :]
        name: list[str] = []
        known = match[1] is not None
        while parts:
            part = parts.pop(0)
            if isinstance(part, str):
                before, slash_, rest = part.partition("/")
                name.append(before)
                if slash_:
                    parts.insert(0, f"/{rest}")
                    break
            elif isinstance(part, Var):
                if _WHOLE_HOST.search("".join(name)) and not _goes_on(parts):
                    if not _has_words(parts):
                        parts[:0] = [Edge(), part]  # `http://localhost:8000${path}`
                        break
                    complete = False  # `http://localhost${x}/users`: a port, or a part of the path
                known = False
            else:  # the end of `${BASE}`, and of the host in it
                parts.insert(0, part)
                break
        host = f"{match[1]}//{''.join(name)}" if known and "".join(name) else None
    deciding = _says_the_path(parts)
    if deciding is not None:
        return Address(None, host, complete, PARAMETER, frozenset({deciding}))
    left = [part for part in parts if isinstance(part, Var)]
    if left and not any(isinstance(part, str) and part for part in parts):  # only the host is known
        given = frozenset(var.given_to for var in left if var.given_to is not None)
        return Address(None, host, complete, PARAMETER if given else COMPUTED, given)
    return Address(_template(parts), host, complete)


def _list(value: Value) -> list[str | Var | Edge]:
    if isinstance(value, Str):
        return list(value.parts)
    if isinstance(value, Var):
        return [value]
    return [] if isinstance(value, Null) else [Var("value", "other")]


def _is_whole(parts: Sequence[str | Var | Edge]) -> bool:
    return bool(parts) and isinstance(parts[0], str) and _HOST.match(parts[0]) is not None


def _before_query(parts: Sequence[str | Var | Edge]) -> list[str | Var | Edge]:
    kept: list[str | Var | Edge] = []
    for part in parts:
        if isinstance(part, str):
            before = re.split(r"[?#&]", part, maxsplit=1)[0]
            kept.append(before)
            if before != part:
                break
        else:
            kept.append(part)
    return kept


def _goes_on(parts: Sequence[str | Var | Edge]) -> bool:
    """Whether the name of a host goes on after an unknown part: `https://api${n}.example.com`."""
    behind = next((part for part in parts if part != ""), None)
    return isinstance(behind, str) and not behind.startswith("/")


def _has_words(parts: Sequence[str | Var | Edge]) -> bool:
    return any(isinstance(part, str) and part.strip("/") for part in parts)


def _says_the_path(parts: Sequence[str | Var | Edge]) -> Place | None:
    """The function whose parameter is the path itself, not a part of one: `${BASE}${path}`, and
    `/api${path}` or `${BASE}/${endpoint}` when its name says so. `${BASE}${path}/${id}` is the
    path of whoever calls too, with something behind it."""
    written = ""  # since the base
    for position, part in enumerate(parts):
        if isinstance(part, Edge):
            written = ""
        elif isinstance(part, str):
            written += part
        else:
            if part.given_to is None or _IS_QUERY.search(part.name):
                return None
            behind = parts[position + 1 :]
            if not all(isinstance(p, Edge) or p in ("", "/") for p in behind):
                begins = position > 0 and not written.strip("/") and not _has_words(behind)
                return part.given_to if begins and SAYS_PATH.search(part.name) else None
            if not written and position:
                return part.given_to
            return part.given_to if SAYS_PATH.search(part.name) else None
    return None


def _template(parts: Sequence[str | Var | Edge]) -> str:
    plain = [part for part in parts if not isinstance(part, Edge) and part != ""]
    made = ""
    for position, part in enumerate(plain):
        if isinstance(part, str):
            made += _BRACES.sub(r"\1", part)
            continue
        is_last = position == len(plain) - 1
        # `/users${query}`: what follows a word directly is the query, not a part of the path
        if is_last and re.search(r"[\w}]$", made) and part.given_to is None:
            break
        if is_last and re.search(r"[\w}]$", made) and _IS_QUERY.search(part.name):
            break
        name = re.sub(r"\W+", "_", part.name.rpartition(".")[2]).strip("_")
        made += f"{{{name or 'value'}}}"
    return "/" + made.strip("/")


class Requests:
    """What the calls of a project send."""

    def __init__(self, evaluator: Evaluator) -> None:
        self._eval = evaluator
        # function -> the sites its callers decide, each with what it asks for when they say nothing
        self._inside: dict[Place, dict[int, frozenset[str]]] = {}
        self._looking: set[Place] = set()
        self._cut: set[Place] = set()  # those that were asked for again while looking

    def of_site(self, path: str, index: int) -> list[tuple[Request, frozenset[str]]]:
        """The different requests a call can send, each with the symbols that say so."""
        site = self._eval.notes[path].sites[index]
        context = Context(path, site.scope)
        found: dict[tuple, tuple[Request, frozenset[str]]] = {}

        def once() -> tuple[list[Request], frozenset[str], bool]:
            sent = self._sent(site.call, context, 0)
            seen = frozenset(self._eval.seen)
            return sent, seen, bool(sent) and self._asks_nothing(site.call, context)

        ways = self._eval.each_way(once)
        # `useApi(ready ? "/users" : "")`: beside another address an empty one means no request.
        some = [way for way in ways if not way[2]]
        for requests, seen, _ in some or ways:
            for request in requests:
                address = request.address
                key = (request.client, request.method, address.path, address.open)
                found.setdefault(key, (request, seen))
        said = [request for request, _ in found.values() if request.address.path is not None]
        # One outcome names the path and another does not: the second adds nothing.
        return [entry for entry in found.values() if entry[0].address.path is not None or not said]

    def _asks_nothing(self, call: Call | New, context: Context) -> bool:
        if not call.arguments:
            return False
        first = self._eval.value(call.arguments[0], context)
        return isinstance(first, Null | Bool) or (isinstance(first, Str) and not first.parts)

    def _sent(self, call: Call | New, context: Context, depth: int) -> list[Request]:
        if isinstance(call, New):
            return []
        called = self._eval.value(call.function, context)
        direct = self._direct(called, call.arguments, context)
        if direct is not None:
            return [direct]
        if isinstance(called, Fn):
            if not self._decided_by_callers((called.path, called.scope)):
                return []  # nearly every call: what it is given need not be looked at
            return self._through(called, self._eval.given(call.arguments, context), depth)
        if (
            isinstance(called, External)
            and called.name.startswith("useSWR")
            or (isinstance(called, External) and called.package == "swr")
        ):  # useSWR("/users", fetcher)
            given = self._eval.given(call.arguments, context)
            handler = next((value for value in given[1:] if isinstance(value, Fn)), None)
            if handler is not None:
                return self._through(handler, given[:1], depth)
        return []

    # --- functions of the project ----------------------------------------------------------------

    def _through(self, function: Fn, given: tuple[Value, ...], depth: int) -> list[Request]:
        if depth > _MAX_THROUGH:
            return []
        place = (function.path, function.scope)
        inside = self._eval.inside(function, given)
        notes = self._eval.notes[function.path]
        found: dict[tuple, Request] = {}
        for index, unasked in self._decided_by_callers(place).items():
            site = notes.sites[index]
            within = Context(function.path, site.scope, inside.frame)
            for request in self._sent(site.call, within, depth + 1):
                if request.address.path in unasked:
                    continue  # the default of the function, which stands there
                made = replace(
                    request,
                    through=((function.path, index), *request.through),
                    function=notes.scopes[function.scope].symbol,
                )
                key = (made.client, made.method, made.address.path, made.address.open)
                found.setdefault(key, made)
        return list(found.values())

    def _decided_by_callers(self, place: Place) -> dict[int, frozenset[str]]:
        """The calls inside a function that send a request to an address the function is given."""
        if place in self._inside:
            return self._inside[place]
        if place in self._looking:
            self._cut.add(place)
            return {}
        self._looking.add(place)
        cut, self._cut = self._cut, set()
        path, scope = place
        notes = self._eval.notes[path]
        found = {}
        for index, site in enumerate(notes.sites):
            if not self._is_in(path, site.scope, scope):
                continue
            context = Context(path, site.scope)
            ways = self._eval.each_way(lambda s=site, c=context: self._sent(s.call, c, 1))
            addresses = [request.address for way in ways for request in way]
            if any(place in address.given_to for address in addresses):
                found[index] = frozenset(a.path for a in addresses if a.path is not None)
        self._looking.discard(place)
        self._cut.discard(place)
        if not self._cut:  # inside a circle the answer is not whole yet
            self._inside[place] = found
        self._cut |= cut
        return found

    def _is_in(self, path: str, scope: int | None, function: int) -> bool:
        scopes = self._eval.notes[path].scopes
        while scope is not None:
            if scope == function:
                return True
            scope = scopes[scope].parent
        return False

    # --- clients ---------------------------------------------------------------------------------

    def _direct(self, called: Value, written: Sequence[Expr], context: Context) -> Request | None:
        """The request of a call that goes to a client itself."""

        def argument(position: int) -> Value:
            if position < len(written):
                return self._eval.value(written[position], context)
            return NULL

        match called:
            case Global("fetch"):
                return self._fetch("fetch", argument(0), argument(1))
            case External(package, name) if package in _FETCHES and name in ("", "fetch", "ofetch"):
                return self._fetch("fetch", argument(0), argument(1))
            case Global("$.ajax" | "jQuery.ajax"):
                return self._ajax(argument(0), argument(1))
            case Global("$.get" | "$.getJSON" | "$.post" | "jQuery.get" | "jQuery.post") as short:
                verb = "POST" if short.name.endswith("post") else "GET"
                return Request("jquery", verb, read_url(argument(0)))
            case Global("navigator.sendBeacon"):
                return Request("beacon", "POST", read_url(argument(0)))
            case Client():
                first = argument(0)
                if isinstance(first, Obj):
                    return self._configured(called, first)
                return self._axios(called, first, argument(1), None)
            case Verb(Client(base, package), name) if package == OPENAPI:
                url = argument(1 if name == "request" else 0)
                verb = _method(argument(0)) if name == "request" else name or None
                return Request(OPENAPI, verb, read_url(url, base))
            case Verb(client, "request"):
                config = argument(0)
                if isinstance(config, Obj):
                    return self._configured(client, config)
                return Request("axios", None, read_url(config, client.base))
            case Verb(client, ""):
                return replace(self._axios(client, argument(0), NULL, "?"), method=None)
            case Verb(client, name) if name not in ("create", "getUri"):
                verb = name.removesuffix("Form")
                position = 1 if verb in ("get", "delete", "head", "options") else 2
                return self._axios(client, argument(0), argument(position), verb.upper())
            case External(package, name) if package in _CLIENTS:
                if name in VERBS:
                    return Request(package, name.upper(), read_url(argument(0)))
                if not name:
                    return self._fetch(package, argument(0), argument(1))
            case Var(name, _, _, "global:XMLHttpRequest") if name.endswith(".open"):
                return Request("xhr", _method(argument(0)), read_url(argument(1)))
        return self._by_spelling(called, written, context)

    def _fetch(self, client: str, url: Value, options: Value) -> Request:
        if isinstance(url, Obj):
            options, url = url, self._eval.member(url, "url")
        method = self._eval.member(options, "method") if isinstance(options, Obj) else NULL
        return Request(client, _method(method), read_url(url))

    def _ajax(self, first: Value, second: Value) -> Request:
        """`$.ajax({ url, type })` or `$.ajax(url, { type })`."""
        options, url = (first, None) if isinstance(first, Obj) else (second, first)
        if not isinstance(options, Obj):
            return Request("jquery", "GET", read_url(first))
        kinds = (self._eval.member(options, name) for name in ("method", "type"))
        method = next((kind for kind in kinds if not isinstance(kind, Null)), NULL)
        address = url if url is not None else self._eval.member(options, "url")
        return Request("jquery", _method(method), read_url(address))

    def _axios(self, client: Client, url: Value, config: Value, verb: str | None) -> Request:
        base = client.base
        method: Value = NULL
        if isinstance(config, Obj):
            own = self._eval.member(config, "baseURL")
            base = base if isinstance(own, Null) else own
            method = self._eval.member(config, "method")
        return Request("axios", verb or _method(method), read_url(url, base))

    def _configured(self, client: Client, config: Obj) -> Request:
        return self._axios(client, self._eval.member(config, "url"), config, None)

    def _by_spelling(
        self, called: Value, written: Sequence[Expr], context: Context
    ) -> Request | None:
        """`something.get("/users")`, where the code does not show what `something` is."""
        if not isinstance(called, Var | External) or not written:
            return None
        receiver, _, name = called.name.rpartition(".")
        if name not in VERBS or not receiver or _KEEPS.search(receiver):
            return None
        package = called.package or ""
        if package in _SERVERS or any(isinstance(one, Function) for one in written):
            return None
        if any(isinstance(self._eval.value(one, context), Fn) for one in written[1:]):
            return None  # what answers, not what asks
        url = self._eval.value(written[0], context)
        first = url.parts[0] if isinstance(url, Str) and url.parts else None
        if not isinstance(first, str) or not first.startswith(("/", "http://", "https://")):
            return None
        address = replace(read_url(url), prefix_complete=False)
        return Request("unknown", name.upper(), address, known=False)


def _method(value: Value) -> str | None:
    """GET when none is given, None when it cannot be read."""
    if isinstance(value, Null):
        return "GET"
    literal = value.literal if isinstance(value, Str) else None
    if literal is not None and re.fullmatch(r"[A-Za-z]+", literal):
        return literal.upper()
    # `...options` of the caller: whoever writes a method there writes it in the open
    return "GET" if isinstance(value, Var) and value.name.startswith(SPREAD) else None


def base_of(client: Client) -> Address | None:
    """The part of the path that a client puts before every request; None when it has none."""
    if client.base is None:
        return None
    address = read_url(client.base)
    return address if address.path is not None else None
