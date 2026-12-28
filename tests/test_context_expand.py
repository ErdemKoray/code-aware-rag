import pytest
from context_fixture import World, make_world

from coderag.context.expand import ExpandParams, expand
from coderag.index.store import Hit


@pytest.fixture
def world(tmp_path) -> World:
    yield from make_world(tmp_path)


def names(pieces) -> list[str]:
    return [p.hit.qualified_name or "<module>" for p in pieces]


def test_the_results_come_first_in_their_order_with_their_rank_as_the_reason(world):
    results = [world.hit("read_items"), world.hit("shout")]

    pieces = expand(results, world.graph, world.store, ExpandParams(per_result=0))

    assert names(pieces) == ["read_items", "shout"]
    assert [p.reason for p in pieces] == ["search result 1", "search result 2"]
    assert [p.priority for p in pieces] == [0, 1]


def test_an_endpoint_gets_its_dependency_its_callee_and_its_caller_in_turn(world):
    pieces = expand([world.hit("read_items")], world.graph, world.store, ExpandParams(per_result=3))

    added = pieces[1:]
    assert names(added) == ["get_session", "local_helper", "test_read"]
    assert [p.reason.split(" of ")[0] for p in added] == ["dependency", "callee", "caller"]
    assert all("app/main.py::read_items (result 1)" in p.reason for p in added)
    assert [p.priority for p in added] == [1, 2, 3]  # after the one result, in order


def test_a_method_gets_the_header_of_its_class_first(world):
    pieces = expand([world.hit("Base.run")], world.graph, world.store, ExpandParams(per_result=2))

    assert names(pieces)[1] == "Base"
    assert pieces[1].reason.startswith("class of pkg/core.py::Base.run")


def test_the_limit_per_result_is_applied_to_every_result(world):
    results = [world.hit("read_items"), world.hit("shout"), world.hit("Base.run")]

    for limit in (0, 1, 2, 5):
        pieces = expand(results, world.graph, world.store, ExpandParams(per_result=limit))
        added = pieces[len(results) :]
        for rank in (1, 2, 3):
            count = sum(f"(result {rank})" in p.reason for p in added)
            assert count <= limit


def test_the_limit_takes_one_of_each_relation_before_a_second_of_any(world):
    # shout has two callers and no class, dependencies or callees of interest to the repository
    pieces = expand([world.hit("shout")], world.graph, world.store, ExpandParams(per_result=1))

    assert [p.reason.split(" of ")[0] for p in pieces[1:]] == ["caller"]
    assert names(pieces[1:]) == ["Base.prepare"]


def test_the_chunks_of_the_results_are_not_added_again(world):
    results = [world.hit("read_items"), world.hit("local_helper")]

    pieces = expand(results, world.graph, world.store, ExpandParams(per_result=4))

    added = pieces[len(results) :]
    result_ids = {hit.chunk_id for hit in results}
    assert not result_ids & {p.hit.chunk_id for p in added}  # local_helper is a callee of the first


def test_only_the_first_seeds_results_are_used(world):
    results = [world.hit("read_items"), world.hit("shout"), world.hit("Base.run")]

    pieces = expand(results, world.graph, world.store, ExpandParams(seeds=1, per_result=1))

    assert [p.reason for p in pieces if p.reason.startswith("search")] == ["search result 1"]
    assert all("(result 1)" in p.reason for p in pieces[1:])


def test_a_module_chunk_has_no_symbol_and_adds_nothing(world):
    module = Hit(0.0, "module-chunk", "app/main.py", None, "module", 1, 3, False, "import os")

    pieces = expand([module], world.graph, world.store, ExpandParams(per_result=4))

    assert [p.reason for p in pieces] == ["search result 1"]


def test_the_better_result_adds_first(world):
    results = [world.hit("read_items"), world.hit("Base.run")]

    pieces = expand(results, world.graph, world.store, ExpandParams(per_result=2))

    priorities = [p.priority for p in pieces]
    assert priorities == sorted(priorities) and len(set(priorities)) == len(priorities)
    assert "(result 1)" in pieces[2].reason


def test_further_results_come_after_everything_the_graph_added(world):
    results = [world.hit("read_items"), world.hit("shout"), world.hit("Base.run")]
    default = expand(results, world.graph, world.store, ExpandParams(seeds=1, per_result=2))

    filled = expand(results, world.graph, world.store, ExpandParams(1, 2, fill_to=10))

    assert filled[: len(default)] == default  # the context without the filler is untouched
    further = filled[len(default) :]
    assert names(further) == ["shout", "Base.run"]
    assert [p.reason for p in further] == ["search result 2", "search result 3"]
    assert min(p.priority for p in further) > max(p.priority for p in default)


def test_filling_stops_at_the_place_asked_for_and_works_without_the_graph(world):
    results = [world.hit("read_items"), world.hit("shout"), world.hit("Base.run")]

    pieces = expand(results, world.graph, world.store, ExpandParams(1, 0, fill_to=2))

    assert names(pieces) == ["read_items", "shout"]
    assert [p.priority for p in pieces] == [0, 1]


@pytest.mark.parametrize("fill_to", [0, 1, 2])
def test_a_fill_that_does_not_reach_past_the_seeds_changes_nothing(world, fill_to):
    results = [world.hit("read_items"), world.hit("shout"), world.hit("Base.run")]
    params = ExpandParams(seeds=2, per_result=1, fill_to=fill_to)

    assert expand(results, world.graph, world.store, params) == expand(
        results, world.graph, world.store, ExpandParams(seeds=2, per_result=1)
    )
    assert params.wanted_results == 2


def test_wrong_parameters_are_refused():
    with pytest.raises(ValueError):
        ExpandParams(per_result=-1)
    with pytest.raises(ValueError):
        ExpandParams(fill_to=-1)
    with pytest.raises(ValueError, match="unknown relations: friend"):
        ExpandParams(relations=("friend",))


def test_the_answer_is_the_same_every_time(world):
    results = [world.hit("read_items"), world.hit("Base.run")]

    assert expand(results, world.graph, world.store) == expand(results, world.graph, world.store)
