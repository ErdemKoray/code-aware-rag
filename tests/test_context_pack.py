import random

from coderag.context.pack import Piece, build_parts, pack
from coderag.embed.tokens import budget_tokens
from coderag.index.store import Hit


def hit(path: str, start: int, end: int, name: str | None = None, text: str | None = None) -> Hit:
    lines = text if text is not None else "\n".join(f"line {n}" for n in range(start, end + 1))
    return Hit(
        score=0.0,
        chunk_id=f"{path}:{start}-{end}",
        path=path,
        qualified_name=name,
        kind="function",
        start_line=start,
        end_line=end,
        is_test=path.startswith("tests/"),
        text=lines,
    )


def piece(path: str, start: int, end: int, priority: int = 0, reason: str = "r", name=None):
    return Piece(hit(path, start, end, name), reason, priority)


# --- merging -----------------------------------------------------------------------------------


def test_overlapping_ranges_of_a_file_become_one_part_with_every_line_once():
    parts = build_parts([piece("a.py", 1, 5), piece("a.py", 4, 8)])

    (part,) = parts
    assert (part.start_line, part.end_line) == (1, 8)
    assert part.text.split("\n") == [f"line {n}" for n in range(1, 9)]


def test_touching_ranges_are_one_part_and_a_gap_keeps_two():
    touching = build_parts([piece("a.py", 1, 5), piece("a.py", 6, 9)])
    apart = build_parts([piece("a.py", 1, 5), piece("a.py", 7, 9)])

    assert [(p.start_line, p.end_line) for p in touching] == [(1, 9)]
    assert [(p.start_line, p.end_line) for p in apart] == [(1, 5), (7, 9)]


def test_a_range_inside_another_is_swallowed_and_ranges_of_other_files_stay_apart():
    parts = build_parts([piece("a.py", 1, 10), piece("a.py", 3, 4), piece("b.py", 1, 10)])

    assert sorted((p.path, p.start_line, p.end_line) for p in parts) == [
        ("a.py", 1, 10),
        ("b.py", 1, 10),
    ]


def test_a_merged_part_names_what_it_holds_and_why_in_order():
    parts = build_parts(
        [
            Piece(hit("a.py", 1, 5, "first"), "search result 2", 1),
            Piece(hit("a.py", 4, 8, "second"), "callee of x", 0),
        ]
    )

    (part,) = parts
    assert part.names == ("first", "second")  # by line
    assert part.reasons == ("callee of x", "search result 2")  # most important first
    assert part.priority == 0


def test_the_same_chunk_named_twice_is_one_piece_with_both_reasons():
    result = pack(
        [
            Piece(hit("a.py", 1, 3), "search result 4", 3),
            Piece(hit("a.py", 1, 3), "callee of b", 6),
        ],
        budget=1000,
    )

    (part,) = result.parts
    assert part.reasons == ("search result 4; callee of b",) and part.priority == 3
    assert part.text.count("line 1") == 1


# --- the budget --------------------------------------------------------------------------------


def test_what_does_not_fit_is_left_out_and_the_next_smaller_piece_is_tried():
    big = Piece(hit("a.py", 1, 200), "big", 1)
    small = Piece(hit("b.py", 1, 2), "small", 2)
    budget = budget_tokens(pack([small], 10_000).parts[0].render()) + 5

    result = pack([big, small], budget)

    assert [part.path for part in result.parts] == ["b.py"]
    assert [p.reason for p in result.left_out] == ["big"]


def test_the_more_important_piece_wins_the_room():
    first = Piece(hit("a.py", 1, 30), "first", 0)
    second = Piece(hit("b.py", 1, 30), "second", 1)
    budget = pack([first], 10_000).tokens + 3  # room for one

    result = pack([second, first], budget)

    assert [part.path for part in result.parts] == ["a.py"]


def test_a_budget_of_zero_or_less_gives_an_empty_pack():
    result = pack([piece("a.py", 1, 3)], budget=0)

    assert result.parts == () and result.tokens == 0 and result.render() == ""
    assert len(result.left_out) == 1


def test_the_budget_is_never_exceeded_whatever_the_pieces():
    rng = random.Random(14)
    for _ in range(200):
        pieces = []
        for _ in range(rng.randint(0, 25)):
            path = rng.choice(["a.py", "b.py", "tests/c.py"])
            start = rng.randint(1, 120)
            pieces.append(
                piece(path, start, start + rng.randint(0, 40), priority=rng.randint(0, 9))
            )
        budget = rng.randint(0, 900)

        result = pack(pieces, budget)

        assert result.tokens <= budget
        assert budget_tokens(result.render()) <= budget  # the whole text, as it is printed
        printed = [line for part in result.parts for line in part.text.split("\n")]
        assert sum(part.render().count("line ") for part in result.parts) >= len(printed) - 1


def test_the_pack_has_no_line_twice_whatever_the_overlaps():
    rng = random.Random(7)
    for _ in range(100):
        pieces = [
            piece("a.py", s, s + rng.randint(0, 15), priority=rng.randint(0, 5))
            for s in (rng.randint(1, 60) for _ in range(rng.randint(1, 12)))
        ]

        result = pack(pieces, budget=10_000)

        numbers = []
        for part in result.parts:
            numbers += range(part.start_line, part.end_line + 1)
        assert len(numbers) == len(set(numbers))
        assert result.left_out == ()


# --- order and form ----------------------------------------------------------------------------


def test_the_parts_are_in_a_fixed_order_whatever_the_order_given():
    pieces = [
        piece("b.py", 40, 45, priority=1),
        piece("a.py", 10, 12, priority=2),
        piece("b.py", 5, 8, priority=3),
        piece("c.py", 1, 3, priority=0),
    ]

    forwards = pack(pieces, 10_000)
    backwards = pack(list(reversed(pieces)), 10_000)

    assert forwards == backwards
    assert [(p.path, p.start_line) for p in forwards.parts] == [
        ("c.py", 1),  # the file of the most important piece first
        ("b.py", 5),  # then its parts from the top
        ("b.py", 40),
        ("a.py", 10),
    ]
    assert forwards.files == ("c.py", "b.py", "a.py")


def test_every_part_has_a_header_with_file_and_lines_and_then_its_text():
    result = pack([Piece(hit("a/b.py", 3, 4, "f"), "search result 1", 0)], 1000)

    assert result.render() == ("### a/b.py:3-4\n# f | search result 1\nline 3\nline 4")


def test_a_module_chunk_is_named_module():
    result = pack([Piece(hit("a.py", 1, 2, None), "search result 1", 0)], 1000)

    assert "# <module> |" in result.render()
