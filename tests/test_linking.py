"""The linker of calls and endpoints (S30): it knows the records of the contract, nothing else."""

import re
from pathlib import Path

import pytest

from coderag import linking
from coderag.adapters.basic.languages import SPECS
from coderag.adapters.contract import FileReading, Links, Project, ReadOptions, check_adapter
from coderag.adapters.records import (
    MODULE,
    Address,
    ApiCall,
    Concept,
    Confidence,
    Endpoint,
    Location,
    Proxy,
    Ref,
    Symbol,
    SymbolKind,
    UrlPath,
    number_facts,
    symbol_id,
)
from coderag.adapters.registry import ADAPTERS
from coderag.linking import Status, fit, is_elsewhere, link_calls, parts_of

# --- facts written by hand ------------------------------------------------------------------------

WEB, API = "web/src/page.x", "server/main.y"


class World:
    """The facts of a small repository, and what the linker says of its calls."""

    def __init__(self) -> None:
        self.facts: list = []
        self._line = 0

    def _common(self, path: str, given_id: str) -> dict:
        self._line += 1
        place = Location(path, self._line, self._line)
        return {
            "location": place,
            "framework": "any",
            "confidence": Confidence.MEDIUM,
            "id": given_id,
        }

    def serve(self, *lines: str, file: str = API, whole: bool = True, **more) -> "World":
        for line in lines:
            method, path = line.split()
            self.facts.append(
                Endpoint(
                    method=method,
                    path=UrlPath.of(path),
                    handler=Ref("h"),
                    prefix_complete=whole,
                    **self._common(file, more.pop("id", line)),
                    **more,
                )
            )
        return self

    def ask(self, *lines: str, file: str = WEB, whole: bool | None = True, **more) -> "World":
        for line in lines:
            method, path = line.split()
            others = tuple(
                Address(None if m == "?" else m, UrlPath.of(p), host, True)
                for m, p, host in more.get("others", ())
            )
            self.facts.append(
                ApiCall(
                    client="any",
                    method=None if method == "?" else method,
                    path=None if path == "?" else UrlPath.of(path),
                    host=more.get("host"),
                    base=Ref(more["base"]) if "base" in more else None,
                    prefix_complete=whole,
                    open="parameter" if path == "?" else None,
                    candidates=others,
                    **self._common(file, more.get("id", f"ask {line}")),
                )
            )
        return self

    def proxy(self, prefix: str, target: str | None, host: str | None = None, at: str = "web"):
        self.facts.append(
            Proxy(
                prefix=UrlPath.of(prefix),
                target=UrlPath.of(target) if target is not None else None,
                host=host,
                **self._common(f"{at}/settings.x", f"proxy {prefix}"),
            )
        )
        return self

    def said(self) -> dict[str, str]:
        """Each call with what is said of it, in one line."""
        told = {}
        for link in link_calls(self.facts, lambda path: "test" in path):
            what = ", ".join(link.endpoints) if link.endpoints else str(link.reason)
            sign = {Status.MATCHED: "=", Status.AMBIGUOUS: "?", Status.UNMATCHED: "-"}[link.status]
            told[link.call.removeprefix("ask ")] = f"{sign} {what}"
        return told


@pytest.mark.parametrize(
    ("asked", "served", "expected"),
    [
        ("/users", "/users", (0,)),
        ("/Users/7", "/users/{id}", (0, 3)),
        ("/users/{id}", "/users/me", (0, 5)),
        ("/users/{id}", "/users", None),
        ("/users", "/users/{id}", None),
        ("/files/a/b", "/files/{rest:path}", (0, 9)),
        ("/files", "/files/{rest:path}", (0, 9)),
        ("/a/{id}.json", "/a/{name}.json", (0, 0)),
        ("/v1/users", "/v{version}/users", (2, 0)),
        ("/v/users", "/v{version}/users", None),
        ("/users{query}", "/users", (1,)),
        ("/report-{kind}", "/report-daily", (4,)),
    ],
)
def test_a_path_is_compared_part_by_part(asked, served, expected):
    left, right = (parts_of(UrlPath.of(path).template) for path in (asked, served))
    assert fit(left, right) == expected


@pytest.mark.parametrize(
    ("host", "elsewhere"),
    [
        ("https://api.example.com", True),
        ("//cdn.example.com", True),
        ("http://localhost:8000", False),
        ("http://127.0.0.1:8000", False),
        ("http://backend:8000", False),
        ("http://host.docker.internal", False),
        (None, False),
    ],
)
def test_the_name_of_another_machine_is_told_from_this_one(host, elsewhere):
    assert is_elsewhere(host) is elsewhere


# --- one call -------------------------------------------------------------------------------------


def test_method_and_path_lead_to_one_endpoint():
    world = World().serve("GET /users", "POST /users", "GET /users/{id}", "ANY /health")
    world.ask("GET /users", "POST /users", "GET /users/{x}", "GET /health")
    assert world.said() == {
        "GET /users": "= GET /users",
        "POST /users": "= POST /users",
        "GET /users/{x}": "= GET /users/{id}",
        "GET /health": "= ANY /health",
    }


def test_a_fixed_path_goes_before_one_with_a_parameter():
    world = World().serve("GET /users/{id}", "GET /users/me", "GET /{rest:path}")
    world.ask("GET /users/me", "GET /users/7", "GET /nothing")
    assert world.said() == {
        "GET /users/me": "= GET /users/me",
        "GET /users/7": "= GET /users/{id}",
        "GET /nothing": "- missing",  # what takes every path shows the page of the front end
    }


def test_a_variable_that_can_be_several_names_is_ambiguous():
    world = World().serve("POST /auth/login", "POST /auth/register", "POST /jobs/run")
    world.ask("POST /auth/{action}", "POST /jobs/{what}")
    assert world.said() == {
        "POST /auth/{action}": "? POST /auth/login, POST /auth/register",
        "POST /jobs/{what}": "= POST /jobs/run",
    }


def test_a_method_that_cannot_be_read_is_known_when_the_path_has_one():
    world = World().serve("GET /users", "POST /users", "PUT /profile")
    world.ask("? /users", "? /profile")
    assert world.said() == {
        "? /users": "? GET /users, POST /users",
        "? /profile": "= PUT /profile",
    }


def test_the_reasons_why_there_is_no_endpoint():
    world = World().serve("GET /users")
    world.ask("GET ?", "DELETE /users", "GET /orders", "GET /{path}")
    world.ask("GET /users/7", host="https://api.example.com")
    assert world.said() == {
        "GET ?": "- open",
        "DELETE /users": "- method",
        "GET /orders": "- missing",
        "GET /{path}": "- open",
        "GET /users/7": "- external",
    }


def test_without_any_endpoint_the_reason_is_that_nothing_reads_them():
    world = World().ask("GET /users", "GET ?")
    world.ask("GET /x", host="https://api.example.com")
    assert world.said() == {
        "GET /users": "- no_endpoints",
        "GET ?": "- open",
        "GET /x": "- external",
    }


def test_an_endpoint_of_a_test_answers_only_calls_of_tests():
    world = World().serve("GET /users", file="server/test_app.y")
    world.ask("GET /users").ask("GET /users", file="web/test_page.x", id="ask in a test")
    assert world.said() == {"GET /users": "- no_endpoints", "in a test": "= GET /users"}


def test_an_address_registered_twice_in_a_file_is_the_first_one():
    world = World().serve("GET /users", id="first").serve("GET /users", id="second")
    world.serve("GET /orders", id="here").serve("GET /orders", id="there", file="other/main.y")
    world.ask("GET /users", "GET /orders")
    assert world.said() == {"GET /users": "= first", "GET /orders": "? here, there"}


def test_a_last_part_that_may_be_missing_answers_both_paths():
    world = World().serve("GET /users/{id?}").ask("GET /users", "GET /users/7")
    assert set(world.said().values()) == {"= GET /users/{id?}"}


def test_a_path_that_is_only_one_of_several_is_not_certain():
    world = World().serve("GET /a", candidates=(UrlPath.of("/b"),), open="computed")
    assert world.ask("GET /b").said() == {"GET /b": "? GET /a"}


# --- several addresses of one call ----------------------------------------------------------------


def test_every_address_of_a_call_has_its_endpoint():
    world = World().serve("PUT /users/{id}", "POST /users", "GET /jobs")
    world.ask("PUT /users/{id}", others=[("POST", "/users", None)])
    world.ask("GET /api/jobs", others=[("GET", "/jobs", "http://backend:8000")])
    world.proxy("/api", "/")
    assert world.said() == {
        "PUT /users/{id}": "= PUT /users/{id}, POST /users",
        "GET /api/jobs": "= GET /jobs",  # the browser and the server ask for the same one
    }


def test_an_endpoint_behind_another_address_alone_is_a_candidate():
    world = World().serve("GET /jobs").ask("GET /gone", others=[("GET", "/jobs", None)])
    assert world.said() == {"GET /gone": "? GET /jobs"}


# --- proxies and beginnings -----------------------------------------------------------------------


def test_the_proxy_beside_the_front_end_changes_the_path():
    world = World().serve("GET /users", "GET /api/v2/orders")
    world.proxy("/api", "/", "http://localhost:8000").proxy("/api/new", "/api/v2")
    world.proxy("/api", "/wrong", at="admin")
    world.ask("GET /api/users", "GET /api/new/orders", "GET /users")
    assert world.said() == {
        "GET /api/users": "= GET /users",
        "GET /api/new/orders": "= GET /api/v2/orders",
        "GET /users": "= GET /users",
    }


def test_a_proxy_whose_target_is_not_known_leaves_the_beginning_open():
    world = World().serve("GET /v1/users", "GET /v1/orders").proxy("/api", None)
    world.ask("GET /api/users", "GET /api/orders")
    assert set(world.said().values()) == {"= GET /v1/users", "= GET /v1/orders"}


def test_a_beginning_that_is_not_written_is_learned_from_several_calls():
    world = World().serve("GET /api/users", "GET /api/orders", "GET /admin/users")
    world.ask("GET /users", "GET /orders", whole=False, base="api")
    assert world.said() == {"GET /users": "= GET /api/users", "GET /orders": "= GET /api/orders"}


def test_a_beginning_only_one_call_needs_is_a_guess():
    world = World().serve("GET /api/users", "GET /health")
    world.ask("GET /users", "GET /health", whole=False, base="api")
    assert world.said() == {"GET /users": "? GET /api/users", "GET /health": "= GET /health"}


def test_a_web_server_that_takes_the_prefix_away_is_learned_too():
    world = World().serve("GET /users", "POST /users", "GET /orders", "GET /admin/orders")
    world.ask("GET /api/users", "POST /api/users", "GET /api/orders", "GET /api/gone")
    assert world.said() == {
        "GET /api/users": "= GET /users",
        "POST /api/users": "= POST /users",
        "GET /api/orders": "= GET /orders",
        "GET /api/gone": "- missing",
    }


def test_a_call_that_fits_as_it_is_says_nothing_for_another_beginning():
    """/v1 and /v2 have the same names. The calls of /v1 are explained, so that one name is only in
    /v2 does not become a link."""
    names = ("users", "orders", "items")
    world = World().serve(*(f"GET /v{v}/{name}" for v in (1, 2) for name in names), "GET /v2/new")
    world.ask(*(f"GET /v1/{name}" for name in names), "GET /v1/new")
    said = world.said()
    assert said.pop("GET /v1/new") == "? GET /v2/new"
    assert said == {f"GET /v1/{name}": f"= GET /v1/{name}" for name in names}


def test_two_beginnings_that_explain_as_much_stay_open():
    world = World().serve("GET /a/users", "GET /b/users", "GET /a/orders", "GET /b/orders")
    world.ask("GET /users", "GET /orders", whole=False, base="api")
    assert set(world.said().values()) == {
        "? GET /a/users, GET /b/users",
        "? GET /a/orders, GET /b/orders",
    }


def test_an_endpoint_whose_beginning_is_not_known_is_found_by_its_end():
    world = World().serve("GET /users", "GET /users/{id}", whole=False)
    world.ask("GET /api/users", "GET /api/users/{x}")
    assert world.said() == {
        "GET /api/users": "= GET /users",
        "GET /api/users/{x}": "= GET /users/{id}",
    }


def test_a_name_on_the_internet_is_this_server_when_its_paths_are():
    world = World().serve("GET /api/users", "POST /api/orders", "GET /api/items")
    world.ask(
        "GET /api/users", "POST /api/orders", "GET /api/gone", host="https://shop.example.com"
    )
    world.ask("GET /api/items", host="https://other.example.com")
    world.ask("GET /items", host="https://third.example.com")
    assert world.said() == {
        "GET /api/users": "= GET /api/users",
        "POST /api/orders": "= POST /api/orders",
        "GET /api/gone": "- missing",
        "GET /api/items": "? GET /api/items",  # one call does not prove it
        "GET /items": "- external",
    }


# --- an adapter nobody has heard of ---------------------------------------------------------------


class QuillAdapter:
    """Reads a language made up for this test: `answers GET /users/<id>`, `wants GET /users/<x>` and
    `forwards /api to /`."""

    name = "quill"
    version = 1
    contract = "1.4"
    language = "quill"
    extractors = ()

    def claims(self, path: str) -> bool:
        return path.endswith(".quill")

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        text = source.decode()
        end = text.count("\n") + 1
        owner = symbol_id(path, MODULE)
        module = Symbol(
            id=owner,
            path=path,
            qualname=MODULE,
            kind=SymbolKind.MODULE,
            start_line=1,
            end_line=end,
        )
        facts = []
        for number, line in enumerate(text.splitlines(), 1):
            word, *rest = line.split()
            common = {
                "location": Location(path, number, number),
                "framework": "quill-http",
                "confidence": Confidence.HIGH,
                "owner": owner,
            }
            path_of = [UrlPath.of(re.sub(r"<(\w+)>", r"{\1}", x)) for x in rest if x[0] == "/"]
            if word == "answers":
                facts.append(
                    Endpoint(
                        method=rest[0],
                        path=path_of[0],
                        handler=Ref("it"),
                        prefix_complete=True,
                        **common,
                    )
                )
            elif word == "wants":
                facts.append(
                    ApiCall(
                        client="quill",
                        method=rest[0],
                        path=path_of[0],
                        prefix_complete=True,
                        **common,
                    )
                )
            elif word == "forwards":
                facts.append(Proxy(prefix=path_of[0], target=path_of[1], **common))
        return FileReading(
            path=path,
            adapter=self.name,
            chunks=(),
            symbols=(module,),
            facts=tuple(number_facts(facts)),
        )

    def link(self, project: Project) -> Links:
        return Links(facts=tuple(fact for reading in project.readings for fact in reading.facts))


def test_an_adapter_of_an_invented_language_is_linked_without_a_change():
    adapter = QuillAdapter()
    check_adapter(adapter)
    files = {
        "site/page.quill": "wants GET /api/users/<x>\nwants POST /api/users\nwants GET /api/gone",
        "site/settings.quill": "forwards /api to /",
        "server/users.quill": "answers GET /users/<id>\nanswers POST /users",
    }
    readings = [
        adapter.read(text.encode(), path, ReadOptions(2_000)) for path, text in files.items()
    ]
    facts = adapter.link(Project(readings)).facts
    by_id = {fact.id: fact for fact in facts}

    links = link_calls(facts)

    assert [(link.status, link.reason) for link in links] == [
        ("matched", None),
        ("matched", None),
        ("unmatched", "missing"),
    ]
    ends = [
        (by_id[link.call].path.raw, by_id[one].path.raw) for link in links for one in link.endpoints
    ]
    assert ends == [("/api/users/{x}", "/users/{id}"), ("/api/users", "/users")]
    assert {by_id[link.call].concept for link in links} == {Concept.API_CALL}


def test_the_linker_names_no_language_no_framework_and_no_client():
    source = Path(linking.__file__).read_text(encoding="utf-8").lower()
    names = {a.name for a in ADAPTERS} | {a.language for a in ADAPTERS}
    names |= {e.name for a in ADAPTERS for e in a.extractors if e.name != "proxy"}
    names |= {spec.language for spec in SPECS} | {"axios", "fetch(", "next", "vite", "fastapi"}
    found = {name for name in names if re.search(rf"\b{re.escape(name)}\b", source)}
    assert not found - {"go", "next"}  # words of English and of Python here
