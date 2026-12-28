"""Smoke test against the real Anthropic API: `uv run python -m pytest -m live`.

It asks the development model two tiny questions (a tenth of a cent in all). It is not selected
by a plain `pytest` run, is skipped without a key and never runs in CI (see `live_guard`); the
autouse guard of `conftest.py` lets a live test send requests.
"""

import os

import pytest
from generate_helpers import make_pack
from live_guard import live_skip_reason

from coderag.config import Settings
from coderag.generate.answer import AnswerParams, answer_question
from coderag.generate.claude import AnthropicGenerator
from coderag.generate.ledger import Ledger, SpendLog
from coderag.generate.pricing import cost_usd

pytestmark = [pytest.mark.live, pytest.mark.timeout(300)]


@pytest.fixture(scope="module")
def generator() -> AnthropicGenerator:
    settings = Settings()
    key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
    reason = live_skip_reason(os.environ, key, "ANTHROPIC_API_KEY")
    if reason:
        pytest.skip(reason)
    return AnthropicGenerator.from_settings(settings, settings.answer_model)


def spent_log() -> SpendLog:
    """What a live test spends is in the ledger, like any other answer."""
    return Ledger.from_settings(Settings()).log("eval")  # a test is not use


PACK = make_pack(("app/math.py", 10, 14))


def test_a_real_answer_is_cited_inside_the_context_and_the_second_call_reads_the_cache(generator):
    params = AnswerParams(max_tokens=400)
    first = answer_question(
        "What lines does the block hold?", PACK, generator, params=params, log=spent_log()
    )
    second = answer_question(
        "Which file is the block from?", PACK, generator, params=params, log=spent_log()
    )

    for answer in (first, second):
        assert answer.stop_reason == "end_turn" and answer.status in ("ANSWERED", "NOT_FOUND")
        assert answer.usage.output_tokens > 0 and not answer.invalid_citations
        assert answer.cost_usd == cost_usd(generator.model, answer.usage) > 0
    assert first.usage.cache_write_tokens + first.usage.cache_read_tokens > 0
    assert second.usage.cache_read_tokens > 0  # the instructions are read from the prompt cache


def test_a_question_the_context_cannot_answer_gets_the_not_found_status(generator):
    answer = answer_question("How does the Django ORM work?", PACK, generator, log=spent_log())

    assert answer.status == "NOT_FOUND" and not answer.citations
