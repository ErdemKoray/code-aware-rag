import pytest
from context_fixture import DIM, MODEL, World, make_world

from coderag.config import Settings
from coderag.context.build import ContextParams
from coderag.context.expand import ExpandParams
from coderag.embed.fake import FakeEmbedder
from coderag.index.fusion import FusionParams
from coderag.service.retrieval import retrieve_hits, retrieve_pack

QUERY = "read_items"


@pytest.fixture
def world(tmp_path) -> World:
    yield from make_world(tmp_path)


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder(dim=DIM, model=MODEL)


@pytest.fixture
def fusion() -> FusionParams:
    return FusionParams.from_settings(Settings(_env_file=None))


def test_every_mode_returns_ranked_hits_with_the_channel_that_found_them(world, embedder, fusion):
    dense = retrieve_hits(world.store, embedder, QUERY, limit=3, fusion=fusion, mode="dense")
    sparse = retrieve_hits(world.store, embedder, QUERY, limit=3, fusion=fusion, mode="sparse")
    hybrid = retrieve_hits(world.store, embedder, QUERY, limit=3, fusion=fusion)

    assert [item.dense_rank for item in dense] == [1, 2, 3]
    assert all(item.sparse_rank is None for item in dense)
    assert [item.sparse_rank for item in sparse][0] == 1
    assert all(item.dense_rank is None for item in sparse)
    assert len(hybrid) == 3
    assert any(item.dense_rank is not None for item in hybrid)


def test_the_words_alone_need_no_embedder(world, fusion):
    found = retrieve_hits(world.store, None, QUERY, limit=5, fusion=fusion, mode="sparse")

    assert "read_items" in {item.hit.qualified_name for item in found}


def test_a_dense_search_without_an_embedder_is_refused(world, fusion):
    with pytest.raises(ValueError, match="needs an embedder"):
        retrieve_hits(world.store, None, QUERY, limit=2, fusion=fusion, mode="hybrid")


def test_tests_and_kinds_can_be_left_out(world, embedder, fusion):
    found = retrieve_hits(
        world.store, embedder, QUERY, limit=20, fusion=fusion, mode="dense", include_tests=False
    )

    assert found and not any(item.hit.is_test for item in found)
    functions = retrieve_hits(
        world.store, embedder, QUERY, limit=20, fusion=fusion, mode="sparse", kinds=["function"]
    )
    assert functions and {item.hit.kind for item in functions} == {"function"}


def test_the_pack_holds_what_the_graph_adds_to_the_results(world, embedder, fusion):
    chosen = ContextParams(ExpandParams(seeds=3, per_result=2), budget=5000)

    pack = retrieve_pack(world.store, embedder, world.graph, QUERY, chosen, fusion)

    assert pack is not None and pack.tokens <= 5000
    assert "app/main.py" in pack.files


def test_a_filled_pack_searches_further_than_the_seeds(world, embedder, fusion):
    small = ContextParams(ExpandParams(seeds=1, per_result=0), budget=5000)
    filled = ContextParams(ExpandParams(seeds=1, per_result=0, fill_to=20), budget=5000)

    before = retrieve_pack(world.store, embedder, world.graph, QUERY, small, fusion)
    after = retrieve_pack(world.store, embedder, world.graph, QUERY, filled, fusion)

    assert before is not None and after is not None
    ids = {chunk for part in before.parts for chunk in part.chunk_ids}
    assert ids < {chunk for part in after.parts for chunk in part.chunk_ids}
    assert after.tokens <= 5000


def test_a_budget_nothing_fits_gives_no_pack(world, embedder, fusion):
    chosen = ContextParams(ExpandParams(seeds=3, per_result=2), budget=1)

    assert retrieve_pack(world.store, embedder, world.graph, QUERY, chosen, fusion) is None
