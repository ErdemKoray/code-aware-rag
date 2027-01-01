"""Tie the calls of a front end to the endpoints that answer them (S30).

It reads records of the adapter contract, calls, endpoints and proxies, and nothing else: no
language, no framework and no client has a name here, so a new adapter is linked without a change.

A path is compared part by part. What a call asks for and what a server declares are often not the
same text: a proxy sends requests on under another address, a base comes from an environment
variable, a web server in front takes a prefix away. So a call is compared

1. with its address as it is, after the proxy that stands beside its front end;
2. when nothing answers there, or when the beginning of the path is not known on one side, with a
   beginning taken off or put before it. Such a *way* is not guessed for one call: it counts when it
   also explains other calls of the same client.

What is certain is `matched`. When several endpoints fit equally well, or only a guess leads to one,
the call is `ambiguous` and keeps them as candidates. Everything else is `unmatched`, with a reason.
"""

import posixpath
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import cache

from coderag.adapters.records import (
    ApiCall,
    Endpoint,
    Fact,
    Proxy,
    final_calls,
    final_endpoints,
)

# Raised when a call can get another answer: a graph made with another version is built again.
VERSION = 1

_VARIABLE, _REST, _ANY = "{}", "{**}", "ANY"
_LONGEST_WAY = 3  # parts of a path that are taken off or put before it
_ENOUGH = 2  # different paths a way has to explain
_MOST = 12  # candidates that are kept
# Another machine has a name with a dot; `localhost`, `backend:8000` and an address do not count.
_ELSEWHERE = re.compile(r"(?:[a-z][a-z0-9+.-]*:)?//(?=[^/:]*[a-z])[^/:]+\.[^/:]+", re.IGNORECASE)
_NEAR = re.compile(
    r"//(?:localhost|host\.docker\.internal|[^/:]+\.(?:local|internal|test))(?:[:/]|$)"
)


class Status(StrEnum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    UNMATCHED = "unmatched"


class Reason(StrEnum):
    """Why a call has no endpoint."""

    OPEN = "open"  # its path is not known; the call says why
    EXTERNAL = "external"  # it goes to another server
    NO_ENDPOINTS = "no_endpoints"  # no adapter gives an endpoint of this repository
    METHOD = "method"  # the path is there, for other methods
    MISSING = "missing"  # no endpoint has the path


class Through(StrEnum):
    """What brought the two paths together."""

    PATH = "path"  # they are the same
    PROXY = "proxy"  # a proxy of the front end
    PREFIX = "prefix"  # a beginning that other calls need too


@dataclass(frozen=True, slots=True)
class CallLink:
    """What is known of the other end of a call."""

    call: str  # the id of the call
    status: Status
    endpoints: tuple[str, ...] = ()  # ids: what answers a matched call, what may an ambiguous one
    reason: Reason | None = None
    through: Through | None = None


# --- paths ----------------------------------------------------------------------------------------

Parts = tuple[str, ...]


def parts_of(template: str) -> Parts:
    return tuple(part for part in template.lower().split("/") if part)


@cache
def _pattern(part: str, variable: str) -> re.Pattern[str]:
    return re.compile(variable.join(re.escape(text) for text in part.split(_VARIABLE)))


def _part_fits(asked: str, served: str) -> int | None:
    """How well a part of a call fits that of an endpoint: 0 is best, None is not at all."""
    if asked == served:
        return 0
    if asked == f"{served}{_VARIABLE}":  # what follows a word can be a query, or nothing
        return 1
    if served == _VARIABLE:
        return 3
    if asked == _VARIABLE:
        return 5
    if _VARIABLE in served:
        shown = asked.replace(_VARIABLE, "x")
        return 2 if _pattern(served, "[^/]+").fullmatch(shown) else None
    if _VARIABLE in asked:
        return 4 if _pattern(asked, "[^/]*").fullmatch(served) else None
    return None


def fit(asked: Parts, served: Parts) -> tuple[int, ...] | None:
    """How well a path that is asked for fits one that is served, part by part; the smaller the
    better. A fixed part goes before a variable one, as it does in the servers."""
    costs = []
    for position, wanted in enumerate(served):
        if wanted == _REST:
            return (*costs, 9)
        if position >= len(asked):
            return None
        cost = _part_fits(asked[position], wanted)
        if cost is None:
            return None
        costs.append(cost)
    return tuple(costs) if len(asked) == len(served) else None


def _is_fixed(part: str) -> bool:
    return _VARIABLE not in part and part != _REST


def _says_something(parts: Parts) -> bool:
    """A path made of variables alone can be any path."""
    return not parts or any(map(_is_fixed, parts))


@dataclass(frozen=True, slots=True)
class _Served:
    """A path an endpoint answers."""

    id: str
    method: str
    parts: Parts
    whole: bool  # its beginning is known
    sure: bool  # False: only one of several paths it may have
    path: str  # of the file
    line: int
    is_test: bool


@dataclass(frozen=True, slots=True)
class _Way:
    """What makes the path a server knows out of the one that is asked for."""

    off: Parts = ()
    on: Parts = ()


_AS_IT_IS = _Way()


@dataclass(frozen=True, slots=True)
class _Asked:
    """An address a call can have, as it arrives at the server."""

    method: str | None
    parts: Parts
    host: str | None
    whole: bool  # its beginning is known
    through: Through
    client: str  # calls that share a client share the beginning of their paths
    is_test: bool

    @property
    def is_elsewhere(self) -> bool:
        return is_elsewhere(self.host)


@dataclass(frozen=True, slots=True)
class _Answer:
    found: tuple[_Served, ...] = ()
    sure: bool = False
    reason: Reason | None = None
    through: Through | None = None


def _best(fitting: Iterable[tuple[tuple[int, ...], _Served]]) -> tuple[_Served, ...]:
    """The endpoints that fit best, each once, in the order they came."""
    best: dict[str, tuple[tuple[int, ...], _Served]] = {}
    for cost, served in fitting:
        whole = (*cost, 1 if served.method == _ANY else 0, 0 if served.sure else 1)
        if served.id not in best or whole < best[served.id][0]:
            best[served.id] = whole, served
    if not best:
        return ()
    lowest = min(cost for cost, _ in best.values())
    # The same address twice in one file: the server takes the one that comes first.
    first: dict[tuple[str, str, Parts], _Served] = {}
    for cost, served in best.values():
        key = served.path, served.method, served.parts
        if cost == lowest and (key not in first or served.line < first[key].line):
            first[key] = served
    return tuple(first.values())


def is_elsewhere(host: str | None) -> bool:
    """Whether a host is the name of another machine."""
    return host is not None and bool(_ELSEWHERE.match(host)) and not _NEAR.search(host.lower())


# --- linking --------------------------------------------------------------------------------------


def link_calls(
    facts: Iterable[Fact], is_test: Callable[[str], bool] = lambda path: False
) -> list[CallLink]:
    """The other end of every call among the facts of a repository, in their order. An endpoint in a
    file that is a test answers only calls of tests."""
    return _CallLinker(list(facts), is_test).run()


class _CallLinker:
    def __init__(self, facts: Sequence[Fact], is_test: Callable[[str], bool]) -> None:
        self._is_test = is_test
        self._calls = final_calls(facts)
        self._served = [one for e in final_endpoints(facts) for one in self._paths_of(e)]
        self._by_length: dict[int, list[_Served]] = defaultdict(list)
        self._open_ended: list[_Served] = []
        for one in self._served:
            if one.parts[-1:] == (_REST,):
                self._open_ended.append(one)
            else:
                self._by_length[len(one.parts)].append(one)
        self._proxies: dict[str, list[Proxy]] = defaultdict(list)
        for fact in facts:
            if isinstance(fact, Proxy):
                self._proxies[posixpath.dirname(fact.location.path)].append(fact)
        self._ways: dict[_Asked, dict[_Way, tuple[_Served, ...]]] = {}
        self._explains: dict[tuple[str, _Way], set[Parts]] = defaultdict(set)
        self._explains_all: dict[_Way, set[Parts]] = defaultdict(set)
        self._asked_of: dict[str, set[Parts]] = defaultdict(set)  # host -> the paths asked for

    def run(self) -> list[CallLink]:
        addresses = [(call, self._addresses(call)) for call in self._calls]
        for _, asked in addresses:
            for one in asked:
                self._learn(one)
        return [self._link(call, asked) for call, asked in addresses]

    # --- the two ends ----------------------------------------------------------------------------

    def _paths_of(self, endpoint: Endpoint) -> Iterable[_Served]:
        """The paths of an endpoint. One that takes whatever is asked for says nothing: it shows the
        page of the front end."""
        if endpoint.path.template == f"/{_REST}" or endpoint.open == "conventional":
            return
        place = endpoint.location
        own = _Served(
            endpoint.id,
            endpoint.method,
            parts_of(endpoint.path.template),
            endpoint.prefix_complete,
            endpoint.open is None or not endpoint.candidates,
            place.path,
            place.start_line,
            self._is_test(place.path),
        )
        yield own
        if endpoint.path.shorter is not None:
            yield replace(own, parts=parts_of(endpoint.path.shorter))
        for path in endpoint.candidates:
            yield replace(own, parts=parts_of(path.template), sure=False)

    def _addresses(self, call: ApiCall) -> list[_Asked]:
        """What a call can ask for, its own address first."""
        if call.path is None:
            return []
        file = call.location.path
        base = (call.base.target or call.base.name) if call.base is not None else ""
        own = (call.method, call.path, call.host, call.prefix_complete)
        others = [(a.method, a.path, a.host, a.prefix_complete) for a in call.candidates]
        found: dict[_Asked, None] = {}
        for method, path, host, whole in (own, *others):
            parts, through = parts_of(path.template), Through.PATH
            known = bool(whole)
            if host is None:
                sent = self._sent_on(file, parts)
                if sent is not None:
                    parts, host, known, through = *sent, Through.PROXY
            client = f"{base or file.partition('/')[0]}|{host or ''}|{known}"
            one = _Asked(method, parts, host, known, through, client, self._is_test(file))
            found.setdefault(one)
        return list(found)

    def _sent_on(self, file: str, parts: Parts) -> tuple[Parts, str | None, bool] | None:
        """The address a proxy makes of a path: the one with the longest prefix, of those that stand
        in the nearest folder above the file."""
        folder = posixpath.dirname(file)
        while folder and folder not in self._proxies:
            folder = posixpath.dirname(folder)
        best: tuple[int, Proxy] | None = None
        for proxy in self._proxies.get(folder, ()):
            prefix = parts_of(proxy.prefix.template)
            if len(prefix) <= len(parts) and fit(parts[: len(prefix)], prefix) is not None:
                if best is None or len(prefix) > best[0]:
                    best = len(prefix), proxy
        if best is None:
            return None
        length, proxy = best
        rest = parts[length:]
        if proxy.target is None:
            return rest, proxy.host, False
        return (*parts_of(proxy.target.template), *rest), proxy.host, True

    # --- what fits -------------------------------------------------------------------------------

    def _takes(self, served: _Served, one: _Asked, any_method: bool = False) -> bool:
        """Whether an endpoint can be meant at all, whatever its path is."""
        if served.method == "WEBSOCKET" or (served.is_test and not one.is_test):
            return False
        return any_method or one.method is None or served.method in (one.method, _ANY)

    def _fitting(self, one: _Asked, parts: Parts, any_method: bool = False) -> tuple[_Served, ...]:
        """The endpoints that fit a path best."""
        return _best(
            (cost, served)
            for served in (*self._by_length.get(len(parts), ()), *self._open_ended)
            if self._takes(served, one, any_method)
            and (cost := fit(parts, served.parts)) is not None
        )

    def _learn(self, one: _Asked) -> None:
        """Note which ways would explain an address that nothing answers as it is."""
        if one in self._ways or not _says_something(one.parts):
            return
        self._asked_of[one.host or ""].add(one.parts)
        as_it_is = self._fitting(one, one.parts)
        ways: dict[_Way, tuple[_Served, ...]] = {}
        if as_it_is:
            ways[_AS_IT_IS] = as_it_is
        if not (as_it_is and one.whole and all(served.whole for served in as_it_is)):
            ways |= self._other_ways(one)
        self._ways[one] = ways
        for way in ways:
            self._explains[one.client, way].add(one.parts)
            if not one.is_elsewhere:
                self._explains_all[way].add(one.parts)

    def _other_ways(self, one: _Asked) -> dict[_Way, tuple[_Served, ...]]:
        """The endpoints that fit when a beginning is taken off the path or put before it."""
        found: dict[_Way, list[tuple[tuple[int, ...], _Served]]] = defaultdict(list)
        for length in range(min(_LONGEST_WAY, len(one.parts) - 1) + 1):
            off, rest = one.parts[:length], one.parts[length:]
            if not all(map(_is_fixed, off)):
                break
            for served in self._served:
                more = len(served.parts) - len(rest)
                if not 0 <= more <= _LONGEST_WAY or not self._takes(served, one):
                    continue
                before, after = served.parts[:more], served.parts[more:]
                if not (off or before) or not all(map(_is_fixed, before)):
                    continue
                if off and before and off[-1] == before[-1]:
                    continue  # taken off and put back: a shorter way does the same
                cost = fit(rest, after)
                if cost is None:
                    continue
                if any(c == 0 and _is_fixed(p) for c, p in zip(cost, rest, strict=False)):
                    found[_Way(off, before)].append((cost, served))
        return {way: _best(fitting) for way, fitting in found.items()}

    # --- the answer ------------------------------------------------------------------------------

    def _answer(self, one: _Asked) -> _Answer:
        """What answers one address."""
        if not _says_something(one.parts):
            return _Answer(reason=Reason.OPEN)
        ways = self._ways.get(one, {})
        direct = ways.get(_AS_IT_IS, ())
        if one.is_elsewhere and not self._is_ours(one.host):
            # A name on the internet can be this server where it runs; one call does not prove it.
            fixed = sum(map(_is_fixed, one.parts))
            if direct and fixed > 1:
                return _Answer(direct, False, None, one.through)
            return _Answer(reason=Reason.EXTERNAL)
        if not self._served_for(one):
            return _Answer(reason=Reason.NO_ENDPOINTS)
        if direct and one.whole and all(served.whole for served in direct):
            return _Answer(direct, len(direct) == 1 and direct[0].sure, None, one.through)
        return self._by_way(one, ways) or self._no_answer(one)

    def _served_for(self, one: _Asked) -> bool:
        return any(one.is_test or not served.is_test for served in self._served)

    def _is_ours(self, host: str | None) -> bool:
        """Whether the paths asked of a host are mostly those this repository serves."""
        asked = self._asked_of[host or ""]
        known = {
            one.parts for one, ways in self._ways.items() if one.host == host and _AS_IT_IS in ways
        }
        return len(known) >= _ENOUGH and 2 * len(known) >= len(asked)

    def _by_way(self, one: _Asked, ways: dict[_Way, tuple[_Served, ...]]) -> _Answer | None:
        """The endpoint behind the way that explains most calls."""
        if not ways:
            return None

        def weight(way: _Way) -> tuple[int, int, bool]:
            own = len(self._explains[one.client, way])
            every = len(self._explains_all[way] | self._explains[one.client, way])
            return own, every, way == _AS_IT_IS

        order = sorted(ways, key=weight, reverse=True)
        best = order[0]
        own, every, _ = weight(best)
        rivals = [w for w in order[1:] if weight(w)[:2] == (own, every)]
        if best == _AS_IT_IS:  # a base that is only a host needs no other call to believe it
            enough, rivals = True, []
        else:
            enough = every >= _ENOUGH
        found = ways[best]
        for rival in rivals:
            found += tuple(served for served in ways[rival] if served not in found)
        sure = enough and not rivals and len(found) == 1 and found[0].sure
        through = one.through if best == _AS_IT_IS else Through.PREFIX
        return _Answer(found, sure, None, through)

    def _no_answer(self, one: _Asked) -> _Answer:
        """Why nothing answers: the path is there for another method, or it is not there."""
        ways = {way for client, way in self._explains if client == one.client} | {_AS_IT_IS}
        for way in ways:
            if one.parts[: len(way.off)] != way.off:
                continue
            path = (*way.on, *one.parts[len(way.off) :])
            if self._fitting(one, path, any_method=True):
                return _Answer(reason=Reason.METHOD)
        return _Answer(reason=Reason.MISSING)

    def _link(self, call: ApiCall, asked: Sequence[_Asked]) -> CallLink:
        """Put together what is known of all the addresses of a call."""
        if not asked:
            return CallLink(call.id, Status.UNMATCHED, reason=Reason.OPEN)
        own, *others = [self._answer(one) for one in asked]
        found = [served.id for answer in (own, *others) for served in answer.found]
        ids = tuple(dict.fromkeys(found))[:_MOST]
        if own.sure and all(other.sure or not other.found for other in others):
            return CallLink(call.id, Status.MATCHED, ids, through=own.through)
        if ids:
            through = next((a.through for a in (own, *others) if a.found), None)
            return CallLink(call.id, Status.AMBIGUOUS, ids, through=through)
        return CallLink(call.id, Status.UNMATCHED, reason=own.reason)
