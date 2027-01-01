"""The extractors of API calls: `fetch`, `axios`, and `http-client` for everything else, which is
other clients and functions of the project that send a request (S28).

One call is one record. Where it can ask for several addresses (a condition, a base for the server
and one for the browser), its own is the one of the browser, else the one that is written first; the
others are its candidates.

A file alone shows the calls of `fetch` and axios written in it. What it cannot show, the base of a
client made in another file or the address a caller gives, is found when the project is linked, and
given as a fact derived from what is written. A call that is seen to be a request and whose address
cannot be told stays, without a path and with the reason. A component that is told the path,
`<Form path="/users" />`, is a function like any other.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import replace

from coderag.adapters.contract import Extraction
from coderag.adapters.records import (
    Address,
    ApiCall,
    Concept,
    Confidence,
    Extracted,
    Fact,
    Location,
    Mount,
    Ref,
    UrlPath,
    symbol_id,
)
from coderag.adapters.typescript.evaluate import Client, Context, Evaluator
from coderag.adapters.typescript.expressions import From, ScriptNotes, Site
from coderag.adapters.typescript.link import ScriptLinker
from coderag.adapters.typescript.modules import Modules
from coderag.adapters.typescript.requests import Request, Requests, base_of
from coderag.adapters.typescript.syntax import ScriptFile

FETCH, AXIOS, CLIENT = "fetch", "axios", "http-client"
_NAMED = re.compile(r"(?<=/):([A-Za-z_]\w*)")


def _framework(request: Request) -> str:
    if request.known and not request.through and request.client in (FETCH, AXIOS):
        return request.client
    return CLIENT


def _receiver(site: Site, notes: ScriptNotes) -> str | None:
    """The object a method is called on, unless it is axios itself."""
    receiver = site.text.rpartition(".")[0]
    imported = notes.scopes[0].values.get(receiver or site.text)
    if isinstance(imported, From) and imported.module == "axios":
        return None
    return receiver or None


def _path(written: str) -> UrlPath:
    """A path with its variables in braces: `/users/:id` of `build("/users/:id", { id })` too."""
    return UrlPath.of(_NAMED.sub(r"{\1}", written))


def _fact(path: str, site: Site, requests: Sequence[Request], notes: ScriptNotes) -> ApiCall:
    """The record of a call out of the requests it can send."""
    request = requests[0]
    address = request.address
    base = site.text if request.through else _receiver(site, notes)
    if request.client in (FETCH, "beacon", "xhr") and not request.through:
        base = None
    sure = request.known and address.path is not None
    return ApiCall(
        location=Location(path, site.first_line, site.last_line),
        framework=_framework(request),
        confidence=Confidence.MEDIUM if sure else Confidence.LOW,
        client=request.client,
        method=request.method,
        path=_path(address.path) if address.path is not None else None,
        host=address.host,
        base=Ref(base) if base else None,
        prefix_complete=address.prefix_complete if address.path is not None else None,
        open=address.open,
        candidates=_others(requests),
    )


def _others(requests: Sequence[Request]) -> tuple[Address, ...]:
    """The addresses after the first; one that says the same or less is none."""
    made: dict[tuple[str, str | None], dict[str | None, Address]] = defaultdict(dict)
    for request in requests:
        address = request.address
        if address.path is not None:
            path = _path(address.path)
            one = Address(request.method, path, address.host, address.prefix_complete)
            made[path.template, address.host].setdefault(request.method, one)
    found = [
        one
        for methods in made.values()
        for method, one in methods.items()
        if method is not None or len(methods) == 1
    ]
    first, path = requests[0], requests[0].address.path
    said = (first.method, _path(path) if path is not None else None, first.address.host)
    return tuple(one for one in found if (one.method, one.path, one.host) != said)


def _in_file(file: ScriptFile) -> list[tuple[str, Extracted]]:
    """The requests a file shows by itself."""
    if file.found_calls is None:
        evaluator = Evaluator({file.path: file.notes}, Modules((file.path,), {}))
        requests = Requests(evaluator)
        file.found_calls = []
        for index, site in enumerate(file.notes.sites):
            found = [one for one, _ in requests.of_site(file.path, index) if not one.through]
            if found:
                fact = _fact(file.path, site, found, file.notes)
                file.found_calls.append((fact.framework, Extracted(fact, site.start)))
    return file.found_calls


class _Calls:
    """The part of `extract` and `link` the three share: each gives the facts of its own name."""

    name: str
    version = 2  # 2: one record for a call, its other addresses are candidates (S30)
    capabilities = frozenset({Concept.API_CALL})

    def extract(self, file: ScriptFile) -> Extraction:
        return Extraction(tuple(one for name, one in _in_file(file) if name == self.name))

    def link(self, linker: ScriptLinker) -> Iterable[Fact]:
        if linker.derived_calls is None:
            linker.derived_calls = list(_derived(linker))
        return [fact for fact in linker.derived_calls if fact.framework == self.name]


class FetchExtractor(_Calls):
    name = FETCH


class ClientExtractor(_Calls):
    name = CLIENT


class AxiosExtractor(_Calls):
    """axios also has the clients that put a prefix before their requests: a `Mount` each."""

    name = AXIOS
    capabilities = frozenset({Concept.API_CALL, Concept.MOUNT})

    def extract(self, file: ScriptFile) -> Extraction:
        facts = [one for name, one in _in_file(file) if name == self.name]
        evaluator = Evaluator({file.path: file.notes}, Modules((file.path,), {}))
        for mount, site in _mounts(evaluator, file.path):
            facts.append(Extracted(mount, site.start))
        return Extraction(tuple(facts))

    def link(self, linker: ScriptLinker) -> Iterable[Fact]:
        yield from super().link(linker)
        for path in linker.evaluator.notes:
            here = {f.target.name: f for f in linker.facts_in(path) if isinstance(f, Mount)}
            for mount, site in _mounts(linker.evaluator, path):
                written = here.get(mount.target.name)
                if written is None or written.prefix != mount.prefix:
                    target = linker.dotted(path, 0, mount.target.name)
                    sources = [written.id] if written is not None else []
                    sources += [target.target or symbol_id(path, "<module>")]
                    yield replace(
                        mount, owner=site.owner, target=target, derived_from=tuple(sources)
                    )


def _mounts(evaluator: Evaluator, path: str) -> Iterator[tuple[Mount, Site]]:
    """The clients made at the top of a file whose base has a path."""
    notes = evaluator.notes[path]
    for name, written in notes.scopes[0].values.items():
        site = next((s for s in notes.sites if s.scope == 0 and s.call == written), None)
        if site is None or not site.text.endswith(".create"):
            continue
        client = evaluator.name(name, Context(path))
        base = base_of(client) if isinstance(client, Client) else None
        if base is None or base.path in (None, "/"):
            continue
        yield (
            Mount(
                location=Location(path, site.first_line, site.last_line),
                framework=AXIOS,
                confidence=Confidence.MEDIUM,
                prefix=UrlPath.of(base.path or "/"),
                target=Ref(name),
            ),
            site,
        )


def _derived(linker: ScriptLinker) -> Iterator[ApiCall]:
    """What the whole project says of each call beyond what its file says."""
    requests = Requests(linker.evaluator)
    written: dict[Location, list[ApiCall]] = defaultdict(list)
    for fact in linker.facts:
        if isinstance(fact, ApiCall):
            written[fact.location].append(fact)
    for path, notes in linker.evaluator.notes.items():
        alone = Requests(Evaluator({path: notes}, Modules((path,), {})))
        for index, site in enumerate(notes.sites):
            found = requests.of_site(path, index)
            if not found:
                continue
            fact = _fact(path, site, [request for request, _ in found], notes)
            own = [request for request, _ in alone.of_site(path, index) if not request.through]
            shown = _said(_fact(path, site, own, notes)) if own else None
            if _said(fact) == shown:
                continue
            place = Location(path, site.first_line, site.last_line)
            here = [other for other in written.get(place, ()) if _said(other) == shown]
            request, seen = found[0]
            sources = [other.id for other in here]
            for inner_path, inner in request.through[-1:]:
                inner_site = linker.evaluator.notes[inner_path].sites[inner]
                spot = Location(inner_path, inner_site.first_line, inner_site.last_line)
                sources += [f.id for f in written.get(spot, ()) if f.path is None]
            sources += [request.function] if request.function is not None else []
            sources += sorted(seen - {request.function, symbol_id(path, "<module>")})
            base = linker.dotted(path, site.scope, fact.base.name) if fact.base else None
            yield replace(
                fact,
                owner=site.owner,
                base=base,
                derived_from=tuple(dict.fromkeys(sources)) or (site.owner,),
            )


def _said(call: ApiCall) -> tuple:
    path = call.path.raw if call.path is not None else None
    return (call.client, call.method, path, call.host, call.open, call.candidates)
