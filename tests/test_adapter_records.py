from dataclasses import FrozenInstanceError, replace

import pytest

from coderag.adapters.records import (
    Address,
    ApiCall,
    Binding,
    Concept,
    Confidence,
    DataAccess,
    Endpoint,
    Location,
    Mount,
    Operation,
    Proxy,
    Ref,
    Role,
    Symbol,
    SymbolKind,
    UiRole,
    UiRoute,
    UiUnit,
    UrlPath,
    final_calls,
    final_endpoints,
    number_facts,
    symbol_id,
)

COMMON = {
    "location": Location("app/main.py", 3, 3),
    "framework": "test",
    "confidence": Confidence.HIGH,
    "owner": "app/main.py::read",
}


def endpoint(**changes) -> Endpoint:
    values = {"method": "GET", "path": UrlPath.of("/items"), "handler": Ref("read"), **COMMON}
    return Endpoint(**{**values, **changes})


# --- names and places ----------------------------------------------------------------------------


def test_only_a_name_resolved_as_a_symbol_has_a_target():
    assert Ref("get_db").resolution is None
    assert Ref("get_db", "symbol", "a.py::get_db").target == "a.py::get_db"
    for arguments in (("x", "symbol"), ("x", "unknown", "a.py::x"), ("x", None, "a.py::x")):
        with pytest.raises(ValueError, match="target"):
            Ref(*arguments)
    with pytest.raises(ValueError, match="unknown resolution"):
        Ref("x", "somewhere")
    with pytest.raises(ValueError, match="name"):
        Ref("")


def test_a_location_is_a_range_of_lines():
    with pytest.raises(ValueError, match="invalid line range"):
        Location("a.py", 0, 1)
    with pytest.raises(ValueError, match="invalid line range"):
        Location("a.py", 3, 2)


def test_symbol_ids_number_further_definitions_of_a_name():
    assert symbol_id("a.py", "A.run") == "a.py::A.run"
    assert symbol_id("a.py", "A.run", 2) == "a.py::A.run#2"
    symbol = Symbol(
        id="a.py::A.run", path="a.py", qualname="A.run", kind=SymbolKind.METHOD,
        start_line=1, end_line=2,
    )  # fmt: skip
    assert symbol.name == "run"


# --- URL paths -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "template", "params"),
    [
        ("/users", "/users", ()),
        ("", "/", ()),
        ("/", "/", ()),
        ("items/", "/items", ()),
        ("/users/{user_id}", "/users/{}", ("user_id",)),
        ("/users/{id:int}/posts/{post}", "/users/{}/posts/{}", ("id", "post")),
        ("/files/{path:path}", "/files/{**}", ("path",)),
        ("/files/{**rest}", "/files/{**}", ("rest",)),
        ("/files/{*rest}", "/files/{**}", ("rest",)),
        ("/files/{name}.json", "/files/{}.json", ("name",)),
        ("/x/{id:[0-9]{3}}/y", "/x/{}/y", ("id",)),
        ("/x/{id?}", "/x/{}", ("id",)),
        ("/x/{open", "/x/{open", ()),
    ],
)
def test_paths_of_different_frameworks_share_one_template(raw, template, params):
    path = UrlPath.of(raw)
    assert (path.raw, path.template, path.params) == (raw, template, params)


# --- facts ---------------------------------------------------------------------------------------


def test_facts_are_frozen_hashable_and_know_their_concept():
    fact = endpoint()
    assert fact.concept is Concept.ENDPOINT and hash(fact) == hash(endpoint())
    with pytest.raises(FrozenInstanceError):
        fact.method = "POST"  # type: ignore[misc]
    with pytest.raises(ValueError, match="upper case"):
        endpoint(method="get")
    with pytest.raises(ValueError, match="upper case"):
        ApiCall(client="fetch", method="get", **COMMON)


def test_what_may_be_unknown_may_be_left_out():
    assert ApiCall(client="fetch", **COMMON).path is None
    assert DataAccess(operation=Operation.WRITE, **COMMON).entity is None
    assert Binding(role=Role.REQUIRE, mechanism="constructor", **COMMON).provider is None
    fact = endpoint()
    assert (fact.request_type, fact.response_type, fact.prefix_complete) == (None, None, False)


def test_a_fact_lists_the_names_in_it():
    fact = endpoint(group=Ref("router"), request_type=Ref("Item"))
    assert {name: ref.name for name, ref in fact.refs().items()} == {
        "handler": "read",
        "group": "router",
        "request_type": "Item",
    }
    mount = Mount(prefix=UrlPath.of("/api"), target=Ref("router"), **COMMON)
    assert set(mount.refs()) == {"target"}


def test_an_id_does_not_depend_on_lines_or_on_what_names_were_resolved_to():
    (first,) = number_facts([endpoint()])
    (moved,) = number_facts([endpoint(location=Location("app/main.py", 90, 92))])
    (linked,) = number_facts([endpoint(handler=Ref("read", "symbol", "app/main.py::read"))])
    assert first.id == moved.id == linked.id
    assert first.id.startswith("endpoint:") and len(first.id) == len("endpoint:") + 16


@pytest.mark.parametrize(
    "changes",
    [
        {"method": "POST"},
        {"path": UrlPath.of("/items/")},
        {"handler": Ref("other")},
        {"group": Ref("router")},
        {"response_type": Ref("Item")},
        {"owner": "app/main.py::other"},
        {"framework": "another"},
        {"location": Location("app/other.py", 3, 3)},
    ],
)
def test_an_id_depends_on_everything_the_fact_says(changes):
    (first,), (second,) = number_facts([endpoint()]), number_facts([endpoint(**changes)])
    assert first.id != second.id


def test_equal_facts_are_numbered_in_order_and_past_the_ids_that_are_taken():
    first, second = number_facts([endpoint(), endpoint()])
    assert second.id == f"{first.id}-2"
    (third,) = number_facts([endpoint()], taken=[first.id, second.id])
    assert third.id == f"{first.id}-3"
    assert replace(third, id="") == endpoint()


def call(line: int, path: str | None, **more) -> ApiCall:
    written = {"framework": "axios", "confidence": Confidence.MEDIUM, "client": "axios"}
    url = UrlPath.of(path) if path is not None else None
    return ApiCall(location=Location("a.ts", line, line), path=url, **written, **more)


def test_a_call_completed_from_another_file_stands_for_the_one_that_is_written():
    written = call(4, "/users", id="api_call:1", base=Ref("api"))
    whole = call(4, "/api/users", id="api_call:2", derived_from=("api_call:1", "mount:1"))
    wrapper = call(9, None, id="api_call:3", open="parameter")
    through = call(20, "/debts", id="api_call:4", derived_from=("api_call:3",))

    assert final_calls([endpoint(), written, whole, wrapper, through]) == [whole, wrapper, through]


def test_what_a_front_end_makes_has_concepts_of_its_own():
    place = {"location": Location("a.tsx", 1, 5), "framework": "react"}
    card = UiUnit(**place, confidence=Confidence.HIGH, name="Card", role=UiRole.COMPONENT)
    route = UiRoute(**place, confidence=Confidence.HIGH, path=UrlPath.of("/u/{id}"))

    assert [fact.concept for fact in (card, route)] == ["ui_unit", "ui_route"]
    assert card.says() == ("react", "name=Card", "role=component")
    assert route.says() == ("react", "path=/u/{id}")  # no component, so it says nothing of one


def test_candidates_say_how_they_were_found_and_are_no_part_of_an_id():
    with pytest.raises(ValueError):
        Ref("a", candidates=("x",))
    with pytest.raises(ValueError):
        Ref("a", through="di")
    interface = Ref("IUsers.Get", "symbol", "I.cs::IUsers.Get")
    both = replace(interface, candidates=("A.cs::A.Get", "B.cs::B.Get"), through="di")
    assert both.target == interface.target
    (one,), (other,) = (
        number_facts([endpoint()]),
        number_facts([endpoint(candidates=(UrlPath.of("/other"),))]),
    )
    assert one.id == other.id


def test_the_other_addresses_of_a_call_are_candidates_and_no_part_of_its_id():
    server = Address("GET", UrlPath.of("/jobs"), "http://localhost:8000", True)
    one, other = call(4, "/api/jobs"), call(4, "/api/jobs", candidates=(server,))

    assert number_facts([one])[0].id == number_facts([other])[0].id
    with pytest.raises(ValueError):
        Address("get", UrlPath.of("/jobs"))


def test_a_route_with_its_whole_paths_stands_for_the_one_that_is_written():
    written = endpoint(id="endpoint:1")
    whole = [
        endpoint(id=f"endpoint:{n}", path=UrlPath.of(f"/v{n}/items"), derived_from=("endpoint:1",))
        for n in (2, 3)
    ]
    elsewhere = endpoint(id="endpoint:4", location=Location("app/other.py", 3, 3))

    assert final_endpoints([written, call(4, "/x"), *whole, elsewhere]) == [*whole, elsewhere]


def test_a_proxy_says_what_it_takes_and_where_to():
    place = {"location": Location("vite.config.ts", 4, 9), "framework": "proxy"}
    rule = Proxy(
        **place,
        confidence=Confidence.HIGH,
        prefix=UrlPath.of("/api"),
        target=UrlPath.of("/"),
        host="http://localhost:8000",
    )

    assert rule.concept == "proxy"
    assert rule.says() == ("proxy", "prefix=/api", "target=/", "host=http://localhost:8000")


@pytest.mark.parametrize(
    ("raw", "shorter"),
    [
        ("/users/{id?}", "/users"),
        ("/users/{id:int?}", "/users"),
        ("/pages/{page=1}/", "/pages"),
        ("{id?}", "/"),
        ("/users/{id}", None),
        ("/users/{id?}/orders", None),
        ("/files/{name?}.json", None),
    ],
)
def test_a_last_variable_that_may_be_missing_gives_a_shorter_path(raw, shorter):
    assert UrlPath.of(raw).shorter == shorter
