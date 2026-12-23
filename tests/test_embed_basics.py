from coderag.embed.base import Embedder, EmbedStats
from coderag.embed.pricing import estimate_cost, format_cost
from coderag.embed.tokens import BYTES_PER_TOKEN, estimate_tokens


def test_stats_start_at_zero():
    assert EmbedStats() == EmbedStats(calls=0, requests=0, texts=0, tokens=0, retries=0)


def test_a_class_with_the_four_members_is_an_embedder():
    class Minimal:
        model = "m"
        dim = 3
        stats = EmbedStats()

        def embed_documents(self, texts):
            return [[0.0] * 3 for _ in texts]

        def embed_query(self, text):
            return [0.0] * 3

    assert isinstance(Minimal(), Embedder)
    assert not isinstance(object(), Embedder)


def test_token_estimate_is_the_utf8_size_over_a_fixed_number():
    assert estimate_tokens("") == 0
    assert estimate_tokens("a") == 1
    assert estimate_tokens("a" * 300) == int(300 / BYTES_PER_TOKEN)
    # Bytes, not characters: "é" is two bytes.
    assert estimate_tokens("é" * 300) == int(600 / BYTES_PER_TOKEN)


def test_token_estimate_rounds_up():
    assert estimate_tokens("a" * 301) == int(301 / BYTES_PER_TOKEN) + 1


def test_cost_is_the_list_price_of_the_tokens():
    assert estimate_cost("voyage-code-3", 1_000_000) == 0.18
    assert estimate_cost("voyage-code-3", 0) == 0
    assert estimate_cost("voyage-code-3", 500_000) == 0.09


def test_a_model_without_a_known_price_has_no_cost():
    assert estimate_cost("some-new-model", 1_000) is None
    assert format_cost(None) == "unknown price"
    assert format_cost(0.123456) == "$0.1235"
