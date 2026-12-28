import pytest
from generate_helpers import make_pack

from coderag.generate.citations import (
    check_citation,
    check_citations,
    invalid,
    parse_citations,
)

BLOCKS = make_pack(
    ("fastapi/routing.py", 100, 150), ("app/main.py", 5, 9), ("app/main.py", 20, 30)
).parts


def spans(text: str) -> list[tuple[str, int, int]]:
    return [(c.path, c.start, c.end) for c in parse_citations(text)]


def test_the_ways_a_model_writes_a_citation_are_all_read():
    text = (
        "A [fastapi/routing.py:L120-135], B (app/main.py:L7), C `app/main.py:L20-L25`, "
        "D [app/main.py:L5 - L9] and E app/main.py:L22\u201328."
    )

    assert spans(text) == [
        ("fastapi/routing.py", 120, 135),
        ("app/main.py", 7, 7),
        ("app/main.py", 20, 25),
        ("app/main.py", 5, 9),
        ("app/main.py", 22, 28),
    ]


def test_several_citations_in_one_bracket_and_text_without_any():
    assert len(parse_citations("[app/main.py:L5-6, app/main.py:L7-8]")) == 2
    assert parse_citations("Nothing is cited here, only talk about main.py and line 5.") == []
    assert parse_citations("see http://example.com:L5") == []  # a host is not a file


def test_a_citation_is_valid_inside_a_block_even_at_its_edges():
    for text in ("fastapi/routing.py:L100-150", "fastapi/routing.py:L100", "app/main.py:L9"):
        (checked,) = check_citations(text, BLOCKS)
        assert checked.valid and checked.reason == ""


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("other/file.py:L1-5", "not in the context"),
        ("fastapi/routing.py:L99-120", "not inside one block"),
        ("fastapi/routing.py:L140-151", "not inside one block"),
        ("app/main.py:L8-22", "not inside one block"),  # spans the gap between two blocks
        ("app/main.py:L40-41", "not inside one block"),
        ("app/main.py:L9-5", "ends before it starts"),
        ("app/main.py:L0-5", "start at 1"),
        ("routing.py:L100-110", "not in the context"),  # the path must be the whole path
    ],
)
def test_an_invalid_citation_is_reported_with_its_reason(text, reason):
    (checked,) = check_citations(text, BLOCKS)

    assert not checked.valid and reason in checked.reason


def test_more_ranges_of_the_same_file_after_a_citation_are_citations_too():
    text = "[fastapi/routing.py:L541; L417-420] and [app/main.py:L5-6, L20-L25, L999]"

    assert spans(text) == [
        ("fastapi/routing.py", 541, 541),
        ("fastapi/routing.py", 417, 420),
        ("app/main.py", 5, 6),
        ("app/main.py", 20, 25),
        ("app/main.py", 999, 999),
    ]
    checked = check_citations(text, BLOCKS)
    assert [c.valid for c in checked] == [False, False, True, True, False]
    # a line after plain words is not a range of the citation before it
    assert spans("see app/main.py:L5 then L7") == [("app/main.py", 5, 5)]


def test_a_citation_that_lost_its_l_is_read_and_reported_not_missed():
    checked = check_citations("see [fastapi/routing.py:100-120] and `app/main.py:7`", BLOCKS)

    assert [c.citation.text for c in checked] == ["fastapi/routing.py:100-120", "app/main.py:7"]
    assert all(not c.valid and "without the L" in c.reason for c in checked)
    assert parse_citations("host example.com:8000 and 127.0.0.1:8000") == []  # not source files


def test_the_invalid_ones_are_picked_out_in_order_of_appearance():
    checked = check_citations(
        "[app/main.py:L5-6] [x.py:L1-2] [app/main.py:L7-8] [app/main.py:L1]", BLOCKS
    )

    assert [c.citation.text for c in invalid(checked)] == ["x.py:L1-2", "app/main.py:L1"]


def test_check_citation_on_a_parsed_one():
    (citation,) = parse_citations("x [app/main.py:L21-29] y")

    assert check_citation(citation, BLOCKS).valid and citation.position == 3
