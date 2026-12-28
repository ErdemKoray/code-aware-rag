import pytest
from context_fixture import DIM, MODEL, World, make_world
from service_helpers import index_it, make_engine, service_env

from coderag.config import Settings
from coderag.context.build import ContextParams
from coderag.context.expand import ExpandParams
from coderag.context.pack import Piece, pack
from coderag.embed.fake import FakeEmbedder
from coderag.index.fusion import FusedHit, FusionParams
from coderag.index.store import Hit
from coderag.service.retrieval import retrieve_context
from coderag.service.stream import Traced
from coderag.service.trace import NO_PIECES, trace_of


def hit(name: str, start: int, path: str = "app/main.py") -> Hit:
    return Hit(
        chunk_id=f"{path}::{name}",
        score=0.1,
        path=path,
        qualified_name=name,
        kind="function",
        start_line=start,
        end_line=start,
        is_test=False,
        text="pass",
    )


def test_a_block_says_where_the_channels_ranked_it_and_what_the_graph_reached_it_from():
    first, added, both, filler = hit("a", 1), hit("b", 10), hit("c", 20), hit("d", 30)
    found = [FusedHit(first, 2, None, 0.5, None), FusedHit(both, None, 7, None, 3.0)]
    found.append(FusedHit(filler, 9, 4, 0.2, 1.0))
    made = pack(
        [
            Piece(first, "search result 1", 0),
            Piece(added, "callee of app/main.py::Item (old) (result 1)", 1),
            Piece(both, "caller of app/main.py::a (result 1)", 2),
            Piece(both, "search result 2", 3),
            Piece(filler, "search result 3", 4),
        ],
        budget=10_000,
    )

    trace = trace_of(made, found, seeds=1)

    a, b, c, d = trace.blocks
    assert (a.origin, a.result, a.dense_rank, a.sparse_rank) == ("search", 1, 2, None)
    assert (b.origin, b.result, b.dense_rank, b.sparse_rank) == ("graph", None, None, None)
    assert (b.links[0].relation, b.links[0].of) == ("callee", "app/main.py::Item (old)")
    assert b.links[0].result == 1
    assert (c.origin, c.result, c.sparse_rank, c.links[0].relation) == ("graph", 2, 7, "caller")
    assert (d.origin, d.result, d.dense_rank, d.sparse_rank) == ("fill", 3, 9, 4)
    assert trace.pieces == 0 and a.pieces == ()  # no manifest: not known, not an error


@pytest.fixture
def world(tmp_path) -> World:
    yield from make_world(tmp_path)


def test_every_reason_the_context_gives_is_understood(world):
    """The trace reads the sentences `context.expand` writes: a new wording must fail here."""
    chosen = ContextParams(ExpandParams(seeds=3, per_result=2, fill_to=10), budget=5000)
    found = retrieve_context(
        world.store,
        FakeEmbedder(dim=DIM, model=MODEL),
        world.graph,
        "read_items",
        chosen,
        FusionParams.from_settings(Settings(_env_file=None)),
    )
    assert found is not None

    trace = trace_of(found.pack, found.hits, chosen.expand.seeds, NO_PIECES)

    assert {block.origin for block in trace.blocks} >= {"search", "graph"}
    for part, block in zip(found.pack.parts, trace.blocks, strict=True):
        reasons = [r for joined in part.reasons for r in joined.split("; ")]
        results = [r for r in reasons if r.startswith("search result")]
        assert len(block.links) == len(reasons) - len(results)
        assert (block.result is not None) == bool(results)


def test_the_pieces_are_places_in_the_list_of_the_index(monkeypatch, tmp_path):
    engine = make_engine(service_env(monkeypatch, tmp_path))
    try:
        index_it(engine)
        points = engine.health().points
        trace = next(e.trace for e in engine.ask("read_items") if isinstance(e, Traced))
        engine.settings.manifest_path.unlink()
        without = next(e.trace for e in engine.ask("read_items") if isinstance(e, Traced))
    finally:
        engine.close()

    assert trace.pieces == points and 0 < trace.source_pieces < trace.pieces
    for block in trace.blocks:
        assert block.pieces
        is_test = block.path.startswith("tests/")
        assert all((place >= trace.source_pieces) == is_test for place in block.pieces)
    assert without.pieces == 0 and len(without.blocks) == len(trace.blocks)
