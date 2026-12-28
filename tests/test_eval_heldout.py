"""The rule that chooses the defaults from the held-out measurement (S19)."""

import pytest

from coderag.eval.heldout import BASE, CANDIDATES, HELDOUT_CONFIGS, decide, render_heldout

IDS = [f"h{n:02d}" for n in range(1, 26)]


def flat(score: float) -> dict[str, float]:
    return dict.fromkeys(IDS, score)


def noisy() -> dict[str, float]:
    """One point up on seven questions, one down on seven: no difference to tell."""
    return {key: 3 + (1 if n < 7 else -1 if n < 14 else 0) for n, key in enumerate(IDS)}


def scores(**candidates) -> dict[str, dict[str, float]]:
    return {BASE: flat(3), "B": flat(3), "C": flat(3), "D": flat(3), **candidates}


def compared(decision) -> list[tuple[str, str]]:
    return [(item.new, item.old) for item in decision.comparisons]


def test_the_four_settings_differ_in_the_reranker_and_the_filling_only():
    settings = [(c.key, c.rerank, c.top_up) for c in HELDOUT_CONFIGS]

    assert settings == [
        ("A", False, False),
        ("B", False, True),
        ("C", True, False),
        ("D", True, True),
    ]
    assert {(c.chunks, c.mode, c.graph, c.fill) for c in HELDOUT_CONFIGS} == {
        ("ast", "hybrid", True, False)
    }
    assert BASE == "A" and CANDIDATES == ("B", "C", "D")


@pytest.mark.parametrize("candidates", [{}, {"B": noisy(), "C": noisy()}, {"B": flat(2)}])
def test_without_a_candidate_above_the_default_the_defaults_stay(candidates):
    decision = decide(scores(**candidates))

    assert decision.chosen == "A"
    assert compared(decision) == [("B", "A"), ("C", "A"), ("D", "A")]
    assert not any(item.passes for item in decision.comparisons)


@pytest.mark.parametrize("key", CANDIDATES)
def test_the_only_candidate_that_passes_is_chosen(key):
    assert decide(scores(**{key: flat(4)})).chosen == key


def test_of_two_that_pass_the_cheaper_is_kept_unless_the_dearer_beats_it():
    same = decide(scores(B=flat(4), C=flat(4)))
    better = decide(scores(B=flat(4), C=flat(5)))

    assert same.chosen == "B" and compared(same)[-1] == ("C", "B")
    assert better.chosen == "C"


def test_the_dearer_one_is_compared_with_the_one_held():
    decision = decide(scores(B=flat(3.5), C=flat(4), D=flat(4)))

    assert decision.chosen == "C"
    assert compared(decision)[3:] == [("C", "B"), ("D", "C")]


def test_a_question_without_a_score_is_left_out_of_its_pairs():
    half = {key: 4 for key in IDS[:10]}

    (first, *_) = decide(scores(B=half)).comparisons

    assert first.difference is not None and first.difference.pairs == 10 and first.passes


def test_the_report_needs_all_four_configurations():
    with pytest.raises(ValueError, match="all four"):
        render_heldout([])
