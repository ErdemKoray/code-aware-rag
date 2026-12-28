from generate_helpers import make_pack

from coderag.generate.base import GenerationRequest, Generator
from coderag.generate.fake import FakeGenerator


def request(context: str) -> GenerationRequest:
    return GenerationRequest("system", context, "How?", 100, "low")


def test_it_is_a_generator_and_always_writes_the_same_answer_to_the_same_input():
    fake = FakeGenerator()
    context = make_pack(("a.py", 3, 6)).render(numbered=True)

    first = fake.generate(request(context))
    second = fake.generate(request(context))

    assert isinstance(fake, Generator)
    assert first == second
    assert first.text == ("STATUS: ANSWERED\nThe code is in `a.py` [a.py:L3-6].")
    assert first.usage.output_tokens > 0 and first.usage.input_tokens > 0
    assert len(fake.requests) == 2


def test_the_pieces_it_streams_make_the_text():
    pieces: list[str] = []

    result = FakeGenerator().generate(request(make_pack(("a.py", 3, 6)).render()), pieces.append)

    assert len(pieces) > 3 and "".join(pieces) == result.text


def test_a_context_without_blocks_gets_the_not_found_answer():
    result = FakeGenerator().generate(request(""))

    assert result.text.startswith("STATUS: NOT_FOUND\n")


def test_it_can_cite_a_file_that_is_not_there_and_can_say_anything_else():
    context = make_pack(("a.py", 3, 6)).render()

    assert "no/such_file.py" in FakeGenerator(bad_citation=True).generate(request(context)).text
    fixed = FakeGenerator(reply="just text", stop_reason="max_tokens").generate(request(context))
    assert (fixed.text, fixed.stop_reason) == ("just text", "max_tokens")
