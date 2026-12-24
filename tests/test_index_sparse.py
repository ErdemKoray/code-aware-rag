import math

import pytest

from coderag.index.sparse import (
    DEFAULT_AVERAGE_LENGTH,
    SparseEncoder,
    average_length,
    document_text,
    term_number,
    tokenize,
)


def test_the_example_of_the_task() -> None:
    assert tokenize("OAuth2PasswordBearer") == [
        "oauth2passwordbearer",
        "oauth2",
        "password",
        "bearer",
    ]


@pytest.mark.parametrize(
    ("text", "tokens"),
    [
        ("add_api_route", ["add_api_route", "add", "api", "route"]),
        ("getHTTPResponse", ["gethttpresponse", "get", "http", "response"]),
        ("parseHTML", ["parsehtml", "parse", "html"]),
        ("HTTP2Client", ["http2client", "http2", "client"]),
        ("APIRouter", ["apirouter", "api", "router"]),
        (
            "HTTP_422_UNPROCESSABLE_ENTITY",
            ["http_422_unprocessable_entity", "http", "422", "unprocessable", "entity"],
        ),
        ("__init__", ["__init__", "init"]),
        ("_private_name", ["_private_name", "private", "name"]),
        ("jsonable_encoder", ["jsonable_encoder", "jsonable", "encoder"]),
    ],
)
def test_identifiers_are_split_and_kept_whole(text: str, tokens: list[str]) -> None:
    assert tokenize(text) == tokens


def test_a_plain_word_is_one_token() -> None:
    assert tokenize("Depends") == ["depends"]
    assert tokenize("depends") == ["depends"]
    assert tokenize("422") == ["422"]
    assert tokenize("utf8") == ["utf8"]


def test_everything_is_lower_case() -> None:
    assert all(token == token.lower() for token in tokenize("Request RESPONSE fooBar BAZ_QUX"))


def test_punctuation_separates_words_and_one_letter_tokens_are_dropped() -> None:
    assert tokenize("a.b(c, x=1)[i]") == []
    assert tokenize("fastapi.routing.APIRouter(prefix='/x')") == [
        "fastapi",
        "routing",
        "apirouter",
        "api",
        "router",
        "prefix",
    ]


def test_repeats_stay_in_order_of_appearance() -> None:
    assert tokenize("go go stop") == ["go", "go", "stop"]


def test_nothing_in_nothing_out() -> None:
    assert tokenize("") == []
    assert tokenize("  \n\t ") == []
    assert tokenize("+-*/()") == []


def test_term_numbers_are_stable_and_32_bit() -> None:
    # Pinned: they are stored in the index, so a change would orphan every sparse vector.
    assert term_number("router") == term_number("router")
    assert 0 <= term_number("router") < 2**32
    assert term_number("router") != term_number("routers")
    assert term_number("router") == 4_046_336_492


def test_document_text_drops_the_line_range_of_the_header() -> None:
    text = "# fastapi/routing.py :: APIRouter.get [method] L120-180\nreturn self.get_x()"
    assert (
        document_text(text) == "# fastapi/routing.py :: APIRouter.get [method]\nreturn self.get_x()"
    )


def test_document_text_drops_the_part_marker_too() -> None:
    text = "# a.py :: f [function] L1-9 (part 2/3)\nL1-9 stays in the body"
    assert document_text(text) == "# a.py :: f [function]\nL1-9 stays in the body"


def test_document_text_leaves_a_text_without_a_header_alone() -> None:
    assert document_text("def f(): pass") == "def f(): pass"
    assert document_text("") == ""


def test_document_weights_saturate_with_the_term_frequency() -> None:
    encoder = SparseEncoder(average_length=4)
    once = encoder.document("alpha beta gamma delta")  # length 4 = average
    many = encoder.document("alpha alpha alpha alpha")
    weight_once = dict(zip(once.indices, once.values, strict=True))[term_number("alpha")]
    weight_many = dict(zip(many.indices, many.values, strict=True))[term_number("alpha")]
    assert weight_once == pytest.approx(1.0)  # tf 1 at the average length: (k1+1)/(1+k1)
    assert weight_once < weight_many < encoder.k1 + 1  # grows, but never past k1 + 1


def test_a_longer_document_weighs_each_term_less() -> None:
    encoder = SparseEncoder(average_length=10)
    short = encoder.document("alpha beta")
    long = encoder.document("alpha " + " ".join(f"word{i}" for i in range(40)))
    weight = lambda vec: dict(zip(vec.indices, vec.values, strict=True))[term_number("alpha")]  # noqa: E731
    assert weight(long) < weight(short)


def test_document_weights_follow_bm25() -> None:
    encoder = SparseEncoder(average_length=8, k1=1.2, b=0.75)
    vec = encoder.document("alpha alpha beta")  # three tokens
    norm = 1.2 * (1 - 0.75 + 0.75 * 3 / 8)
    expected = 2 * 2.2 / (2 + norm)
    assert dict(zip(vec.indices, vec.values, strict=True))[term_number("alpha")] == pytest.approx(
        expected
    )


def test_a_vector_has_ascending_distinct_indices_and_as_many_values() -> None:
    vec = SparseEncoder(10).document("zeta alpha mid alpha zeta")
    assert list(vec.indices) == sorted(set(vec.indices))
    assert len(vec.indices) == len(vec.values) == len(vec) == 3
    assert all(v > 0 and math.isfinite(v) for v in vec.values)


def test_a_colliding_pair_of_terms_shares_one_weight(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("coderag.index.sparse.term_number", lambda term: 7)
    vec = SparseEncoder(4).document("alpha beta")
    assert vec.indices == (7,)
    assert len(vec.values) == 1


def test_a_query_gives_every_distinct_term_the_weight_one() -> None:
    vec = SparseEncoder(10).query("OAuth2PasswordBearer password password")
    assert set(vec.values) == {1.0}
    assert set(vec.indices) == {
        term_number(t) for t in ("oauth2passwordbearer", "oauth2", "password", "bearer")
    }


def test_an_empty_query_is_an_empty_vector() -> None:
    assert len(SparseEncoder(10).query("?! a")) == 0
    assert len(SparseEncoder(10).document("")) == 0


def test_the_encoder_needs_a_positive_average_length() -> None:
    with pytest.raises(ValueError):
        SparseEncoder(0)


def test_average_length_is_the_mean_token_count() -> None:
    assert average_length(["alpha beta", "alpha beta gamma delta"]) == 3.0
    assert average_length([]) == DEFAULT_AVERAGE_LENGTH


def test_average_length_counts_the_document_not_the_line_range() -> None:
    assert average_length(["# a.py :: f [function] L10-20 (part 1/2)\nreturn value"]) == len(
        tokenize("# a.py :: f [function]\nreturn value")
    )
