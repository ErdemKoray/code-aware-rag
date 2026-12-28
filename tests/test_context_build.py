import pytest
from context_fixture import World, make_world

from coderag.config import Settings
from coderag.context.build import ContextParams, build_context
from coderag.context.expand import ExpandParams
from coderag.embed.tokens import budget_tokens


@pytest.fixture
def world(tmp_path) -> World:
    yield from make_world(tmp_path)


def test_the_context_has_the_results_and_what_the_graph_adds_under_headers(world):
    results = [world.hit("read_items")]

    params = ContextParams(ExpandParams(per_result=3), budget=5000)  # room for every relation

    pack = build_context(results, world.graph, world.store, params)

    text = pack.render()
    assert "### app/main.py:" in text and "read_items" in text
    assert "### app/deps.py:" in text and "get_session" in text  # its dependency
    assert "dependency of app/main.py::read_items (result 1)" in text
    assert set(pack.files) >= {"app/main.py", "app/deps.py", "tests/test_main.py"}


def test_without_the_graph_only_the_results_are_there(world):
    results = [world.hit("read_items")]
    params = ContextParams(ExpandParams(per_result=0), budget=5000)

    pack = build_context(results, world.graph, world.store, params)

    assert pack.files == ("app/main.py",)


def test_the_budget_is_kept_and_the_results_are_the_last_to_go(world):
    results = [world.hit("read_items"), world.hit("Base.run")]
    full = build_context(results, world.graph, world.store, ContextParams(budget=5000))

    for budget in (1, 40, 80, 120, 200, 400):
        pack = build_context(results, world.graph, world.store, ContextParams(budget=budget))

        assert pack.tokens <= budget and budget_tokens(pack.render()) <= budget
    tight = build_context(results, world.graph, world.store, ContextParams(budget=full.tokens - 1))
    assert "search result 1" in tight.render()  # what is dropped is an addition, not a result


def test_the_expansion_limit_is_applied_through_the_settings(world, monkeypatch):
    monkeypatch.setenv("CONTEXT_EXPAND_PER_RESULT", "1")
    monkeypatch.setenv("CONTEXT_SEED_RESULTS", "1")
    monkeypatch.setenv("CONTEXT_TOKEN_BUDGET", "5000")
    monkeypatch.setenv("CONTEXT_FILL_RESULTS", "0")
    results = [world.hit("read_items"), world.hit("Base.run")]

    pack = build_context(
        results, world.graph, world.store, ContextParams.from_settings(Settings(_env_file=None))
    )

    reasons = [reason for part in pack.parts for reason in part.reasons]
    assert sum("search result" in r for r in reasons) == 1  # one seed
    assert sum("(result 1)" in r for r in reasons) == 1  # one chunk added for it


def test_the_defaults_of_the_context_settings(monkeypatch):
    names = ("SEED_RESULTS", "EXPAND_PER_RESULT", "TOKEN_BUDGET", "FILL_RESULTS")
    for name in names:
        monkeypatch.delenv(f"CONTEXT_{name}", raising=False)

    params = ContextParams.from_settings(Settings(_env_file=None))

    assert (params.expand.seeds, params.expand.per_result, params.budget) == (10, 2, 8000)
    assert params.expand.fill_to == 50  # chosen on the held-out set (sprint 19)


def test_the_fill_setting_reaches_the_expansion(monkeypatch):
    monkeypatch.setenv("CONTEXT_FILL_RESULTS", "30")

    params = ContextParams.from_settings(Settings(_env_file=None))

    assert params.expand.fill_to == params.expand.wanted_results == 30


def test_a_budget_below_one_is_refused():
    with pytest.raises(ValueError, match="at least 1"):
        ContextParams(budget=0)
