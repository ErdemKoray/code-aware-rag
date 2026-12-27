from coderag.embed.base import Embedder, EmbedStats
from coderag.embed.pricing import estimate_cost, format_cost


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


def test_cost_is_the_list_price_of_the_tokens():
    assert estimate_cost("voyage-code-3", 1_000_000) == 0.18
    assert estimate_cost("voyage-code-3", 0) == 0
    assert estimate_cost("voyage-code-3", 500_000) == 0.09


def test_a_model_without_a_known_price_has_no_cost():
    assert estimate_cost("some-new-model", 1_000) is None
    assert format_cost(None) == "unknown price"
    assert format_cost(0.123456) == "$0.1235"


def test_voyage_4_has_a_price_and_free_tokens_and_voyage_code_3_has_no_free_tokens():
    from coderag.embed.pricing import FREE_TOKENS

    assert estimate_cost("voyage-4", 1_000_000) == 0.06
    assert FREE_TOKENS["voyage-4"] == 200_000_000
    assert "voyage-code-3" not in FREE_TOKENS
