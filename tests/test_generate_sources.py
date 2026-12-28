from generate_helpers import hit, make_pack

from coderag.context.pack import Piece, pack
from coderag.generate.citations import check_citations
from coderag.generate.sources import source_blocks, source_citations


def test_each_block_says_whether_a_valid_citation_falls_inside_it():
    context = make_pack(("a.py", 10, 20), ("b.py", 1, 5))
    checked = check_citations("[a.py:L12-14] [b.py:L1-9] [c.py:L1]", context.parts)

    blocks = source_blocks(context, checked)

    assert [(b.path, b.start_line, b.end_line, b.cited) for b in blocks] == [
        ("a.py", 10, 20, True),
        ("b.py", 1, 5, False),  # its only citation runs past the block: invalid
    ]
    assert blocks[0].reasons == ("search result 1",) and blocks[0].names == ("f",)


def test_the_score_of_a_block_is_the_best_of_its_chunks_and_zero_for_what_the_graph_added():
    from dataclasses import replace

    seed = replace(hit("a.py", 1, 5), score=0.031)
    other = replace(hit("a.py", 6, 9), score=0.0)  # touches the seed: one block
    alone = hit("b.py", 1, 3)
    context = pack(
        [Piece(seed, "r1", 0), Piece(other, "callee", 1), Piece(alone, "callee", 2)], 9999
    )

    scores = {b.path: b.score for b in source_blocks(context, [])}

    assert scores == {"a.py": 0.031, "b.py": 0.0}


def test_every_citation_is_reported_with_the_verdict_and_its_reason():
    context = make_pack(("a.py", 10, 20))
    checked = check_citations("[a.py:L12-14] [x.py:L1-2] a.py:30", context.parts)

    cites = source_citations(checked)

    assert [(c.path, c.start_line, c.end_line, c.valid) for c in cites] == [
        ("a.py", 12, 14, True),
        ("x.py", 1, 2, False),
        ("a.py", 30, 30, False),
    ]
    assert cites[0].reason == "" and "not in the context" in cites[1].reason
    assert "without the L" in cites[2].reason
