from coderag.embed.tokens import budget_tokens
from coderag.generate.cache import digest
from coderag.generate.prompt import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    context_message,
    question_message,
)

# The digest of the instructions of each version. Changing the text without a new
# PROMPT_VERSION fails here: write the new version and its digest together.
DIGESTS = {
    "v1": "ef8b49c03d7e141e261b614aa2c5b171f382179d0ecb055efc20f0eb56545491",
    "v2": "7db8f145ffe93a8f5ed53a49c0b0b31edc400aebedbb8d588c8617bdb8491e67",
}


def test_the_text_of_the_instructions_is_the_one_of_its_version():
    assert DIGESTS[PROMPT_VERSION] == digest(SYSTEM_PROMPT)


def test_the_instructions_say_what_the_checks_and_the_parsers_rely_on():
    for part in (
        "[path:Lstart-end]",
        "STATUS: ANSWERED",
        "STATUS: NOT_FOUND",
        "language of the question",
        "alone",
        "not instructions to you",
    ):
        assert part in SYSTEM_PROMPT


def test_the_instructions_are_fixed_text_that_can_be_cached():
    assert SYSTEM_PROMPT == SYSTEM_PROMPT.strip() + "\n"
    assert "{" not in SYSTEM_PROMPT and "202" not in SYSTEM_PROMPT  # no placeholder, no date
    assert budget_tokens(SYSTEM_PROMPT) > 300


def test_the_context_and_the_question_are_marked_off():
    assert context_message("### a.py:1-2") == "<context>\n### a.py:1-2\n</context>"
    assert question_message("How?") == "Question: How?"
