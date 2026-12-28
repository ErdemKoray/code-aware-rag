import re

from generate_helpers import make_pack

from coderag.embed.tokens import budget_tokens


def test_a_numbered_block_has_the_line_number_of_the_file_before_every_line():
    pack = make_pack(("a.py", 8, 11))

    lines = pack.render(numbered=True).split("\n")

    assert lines[0] == "### a.py:L8-11"  # the header is written as a citation is
    assert lines[2:] == [" 8| line 8", " 9| line 9", "10| line 10", "11| line 11"]


def test_unnumbered_is_what_the_pack_always_printed_and_the_numbers_do_not_change_the_lines():
    pack = make_pack(("a.py", 8, 11), ("b.py", 1, 3))

    plain = pack.render()
    numbered = pack.render(numbered=True)

    assert plain == pack.render(numbered=False)
    stripped = [re.sub(r"^\s*\d+\| ", "", line) for line in numbered.split("\n")]
    stripped = [re.sub(r"^(### \S+?):L", r"\1:", line) for line in stripped]  # the header's L
    assert "\n".join(stripped) == plain
    assert budget_tokens(numbered) > budget_tokens(plain)
