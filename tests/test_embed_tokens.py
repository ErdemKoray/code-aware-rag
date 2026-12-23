import json
import math
from pathlib import Path

import pytest

from coderag.config import Settings
from coderag.embed.text import embedding_text
from coderag.embed.tokens import (
    BUDGET_PIECES_PER_TOKEN,
    PIECES_PER_TOKEN,
    budget_tokens,
    count_pieces,
    estimate_tokens,
)
from coderag.graph.build import read_repository

CALIBRATION = Path(__file__).resolve().parents[1] / "eval" / "token_calibration.json"

# --- the pieces --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "pieces"),
    [
        ("", 0),
        ("   \n\t ", 0),  # white space costs nothing
        ("x", 1),
        ("abcd", 1),
        ("abcde", 2),  # a run counts a piece for every four characters
        ("a" * 4000, 1000),
        ("12345678", 2),
        ("def f(x):", 6),  # def, f, (, x, ), :
        ("include_router", 5),  # include (7 letters: 2), _ (1), router (6 letters: 2)
    ],
)
def test_pieces(text, pieces):
    assert count_pieces(text) == pieces


def test_indentation_costs_no_pieces():
    assert count_pieces("return x") == count_pieces("            return x")


def test_a_non_ascii_letter_is_a_piece_of_its_own():
    # Cautious: such characters may be several tokens, they are never counted as less than one.
    assert count_pieces("é") == 1
    assert count_pieces("ééé") == 3


# --- the estimates ---------------------------------------------------------------------------


def test_the_estimate_is_the_pieces_over_a_fixed_number_rounded_up():
    text = "def f(x):\n    return x + 1\n"  # 6, then return (2), x, +, 1: 11 pieces

    assert count_pieces(text) == 11
    assert estimate_tokens(text) == math.ceil(11 / PIECES_PER_TOKEN)
    assert budget_tokens(text) == math.ceil(11 / BUDGET_PIECES_PER_TOKEN)
    assert estimate_tokens("") == 0
    assert estimate_tokens("x") == 1


def test_the_budget_count_is_never_below_the_estimate():
    for text in ["", "x", "def f(x):\n    return x + 1\n", "a" * 4000, "é" * 50, "{}[]()" * 30]:
        assert budget_tokens(text) >= estimate_tokens(text)
    assert BUDGET_PIECES_PER_TOKEN < PIECES_PER_TOKEN


def test_a_long_run_of_letters_is_not_counted_as_one_token():
    # The chunk limit is 4 000 bytes; a blob like that is hundreds of tokens, not one.
    assert estimate_tokens("a" * 4000) > 500
    assert budget_tokens("a" * 4000) > 800


# --- against the counts of the service --------------------------------------------------------


def calibration_requests():
    """(texts of a request, tokens the service counted) for every measured request."""
    settings = Settings(_env_file=None)
    root = settings.fastapi_repo_path
    if not root.is_dir():
        pytest.skip(f"FastAPI clone not found at {root}")
    files = read_repository(root, settings.max_file_size_bytes, settings.max_chunk_bytes)
    texts = [embedding_text(c) for f in files for c in f.chunks]
    data = json.loads(CALIBRATION.read_text(encoding="utf-8"))
    requests = []
    for sample in data["samples"]:
        chosen = texts[sample["offset"] :: len(texts) // sample["size"]][: sample["size"]]
        for i, row in enumerate(sample["requests"]):
            group = chosen[i * 4 : i * 4 + 4]
            assert sum(len(t.encode()) for t in group) == row["bytes"], (
                "the embedding texts changed since the tokens were counted: run a live "
                "calibration again and update eval/token_calibration.json"
            )
            requests.append((group, row["tokens"]))
    return data, requests


def test_the_calibration_file_says_what_it_measured():
    data = json.loads(CALIBRATION.read_text(encoding="utf-8"))

    assert data["model"] == "voyage-code-3"
    assert [(s["size"], s["offset"], len(s["requests"])) for s in data["samples"]] == [
        (40, 0, 10),
        (80, 35, 20),
    ]
    assert all(r["tokens"] > 0 for s in data["samples"] for r in s["requests"])


def test_the_estimate_is_within_two_percent_of_the_service_in_total():
    _, requests = calibration_requests()

    real = sum(tokens for _, tokens in requests)
    estimated = sum(estimate_tokens(t) for group, _ in requests for t in group)

    assert abs(estimated - real) / real < 0.02


def test_the_second_sample_is_predicted_from_the_first_within_three_percent():
    data, requests = calibration_requests()
    first = len(data["samples"][0]["requests"])

    def ratio(part):
        pieces = sum(count_pieces(t) for group, _ in part for t in group)
        return pieces / sum(tokens for _, tokens in part)

    fitted = ratio(requests[:first])
    second = requests[first:]
    predicted = sum(count_pieces(t) for group, _ in second for t in group) / fitted

    assert abs(predicted - sum(tokens for _, tokens in second)) / predicted < 0.03


def test_no_single_request_is_off_by_more_than_forty_percent():
    _, requests = calibration_requests()

    for group, tokens in requests:
        guess = sum(estimate_tokens(t) for t in group)
        assert abs(guess - tokens) / tokens < 0.40


def test_the_cautious_count_is_at_least_the_real_count_of_every_measured_request():
    _, requests = calibration_requests()

    for group, tokens in requests:
        assert sum(budget_tokens(t) for t in group) >= tokens
