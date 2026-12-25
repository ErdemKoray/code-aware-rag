from fractions import Fraction

import pytest

from coderag.index.fusion import FusionParams, fuse
from coderag.index.store import Hit


def hit(name: str, score: float = 1.0, is_test: bool = False) -> Hit:
    path = f"tests/{name}.py" if is_test else f"src/{name}.py"
    return Hit(score, name, path, name, "function", 1, 5, is_test, "")


# Two lists, worked out by hand with k = 60 and equal weights:
#
#   dense  : A B C          sparse : B D A
#   A = 1/(60+1) + 1/(60+3) = 1/61 + 1/63 = 0.032266
#   B = 1/(60+2) + 1/(60+1) = 1/62 + 1/61 = 0.032522
#   C = 1/(60+3)                           = 0.015873
#   D = 1/(60+2)                           = 0.016129
# so the fused order is B, A, D, C.
DENSE = [hit("A", 0.9), hit("B", 0.8), hit("C", 0.7)]
SPARSE = [hit("B", 30.0), hit("D", 20.0), hit("A", 10.0)]


def test_the_scores_and_the_order_are_the_hand_worked_ones():
    fused = fuse(DENSE, SPARSE)

    assert [f.hit.chunk_id for f in fused] == ["B", "A", "D", "C"]
    expected = {
        "A": Fraction(1, 61) + Fraction(1, 63),
        "B": Fraction(1, 62) + Fraction(1, 61),
        "C": Fraction(1, 63),
        "D": Fraction(1, 62),
    }
    for f in fused:
        assert f.score == pytest.approx(float(expected[f.hit.chunk_id]), abs=1e-15)
    assert [round(f.score, 6) for f in fused] == [0.032522, 0.032266, 0.016129, 0.015873]


def test_every_result_says_what_each_channel_made_of_it():
    by_id = {f.hit.chunk_id: f for f in fuse(DENSE, SPARSE)}

    assert (by_id["A"].dense_rank, by_id["A"].sparse_rank) == (1, 3)
    assert (by_id["A"].dense_score, by_id["A"].sparse_score) == (0.9, 10.0)
    assert (by_id["C"].dense_rank, by_id["C"].sparse_rank) == (3, None)
    assert (by_id["D"].dense_rank, by_id["D"].sparse_rank, by_id["D"].dense_score) == (
        None,
        2,
        None,
    )


def test_a_smaller_k_lets_the_top_ranks_count_more():
    # E is first in dense only; F is third in both channels.
    dense = [hit("E"), hit("X"), hit("F")]
    sparse = [hit("Y"), hit("Z"), hit("F")]

    large = fuse(dense, sparse, FusionParams(k=60))
    small = fuse(dense, sparse, FusionParams(k=0))

    # k=60: F = 2/63 = 0.0317 beats E = 1/61 = 0.0164. k=0: E = 1 beats F = 2/3.
    assert large[0].hit.chunk_id == "F" and large[0].score == pytest.approx(2 / 63)
    assert small[0].hit.chunk_id in {"E", "Y"} and small[0].score == pytest.approx(1.0)
    assert {f.hit.chunk_id for f in small[:2]} == {"E", "Y"}  # F (2/3) is third


def test_the_weights_of_the_channels_scale_their_share():
    dense, sparse = [hit("A")], [hit("B")]

    heavy_dense = fuse(dense, sparse, FusionParams(dense_weight=2.0, sparse_weight=1.0))
    heavy_sparse = fuse(dense, sparse, FusionParams(dense_weight=1.0, sparse_weight=3.0))
    silent = fuse(dense, sparse, FusionParams(dense_weight=0.0))

    assert [f.hit.chunk_id for f in heavy_dense] == ["A", "B"]
    assert heavy_dense[0].score == pytest.approx(2 / 61)
    assert [f.hit.chunk_id for f in heavy_sparse] == ["B", "A"]
    assert [f.hit.chunk_id for f in silent] == ["B"]  # a channel with weight 0 is not asked
    assert [
        f.hit.chunk_id
        for f in fuse([hit("t", is_test=True), hit("s")], [], FusionParams(test_weight=0.0))
    ] == ["s"]


def test_the_test_weight_multiplies_the_score_of_test_chunks_only():
    dense = [hit("t", is_test=True), hit("s")]  # the test chunk is first in dense
    sparse: list[Hit] = []

    even = fuse(dense, sparse)
    lowered = fuse(dense, sparse, FusionParams(test_weight=0.5))

    assert [f.hit.chunk_id for f in even] == ["t", "s"]
    assert [f.hit.chunk_id for f in lowered] == ["s", "t"]  # 0.5/61 = 0.0082 < 1/62 = 0.0161
    by_id = {f.hit.chunk_id: f for f in lowered}
    assert by_id["t"].score == pytest.approx(0.5 / 61) and by_id["s"].score == pytest.approx(1 / 62)


def test_equal_fused_scores_are_ordered_by_path_line_and_chunk_id():
    dense = [hit("b"), hit("a")]  # b: 1/61, a: 1/62
    sparse = [hit("a"), hit("b")]  # a: 1/61, b: 1/62 -> both 1/61 + 1/62

    assert [f.hit.chunk_id for f in fuse(dense, sparse)] == ["a", "b"]
    assert [f.hit.chunk_id for f in fuse(sparse, dense)] == ["a", "b"]


def test_an_empty_channel_leaves_the_other_one_in_order():
    only = fuse([hit("A"), hit("B")], [])

    assert [f.hit.chunk_id for f in only] == ["A", "B"]
    assert all(f.sparse_rank is None for f in only)
    assert fuse([], []) == []


def test_the_parameters_are_checked():
    with pytest.raises(ValueError, match="k must not be negative"):
        FusionParams(k=-1)
    with pytest.raises(ValueError, match="depth must be at least 1"):
        FusionParams(depth=0)
    with pytest.raises(ValueError, match="weights must not be negative"):
        FusionParams(test_weight=-0.1)
