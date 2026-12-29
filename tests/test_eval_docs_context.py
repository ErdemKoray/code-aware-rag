"""The rule that chooses how documentation enters the context (S23), as eval/README.md states
it."""

from coderag.context.pack import Pack, Part
from coderag.eval.docs_context import (
    CANDIDATES,
    OFF,
    Candidate,
    Packs,
    Result,
    choose,
    result_of,
)
from coderag.eval.golden import GoldenQuestion, QuestionType


def result(mode, margin=0.0, *, losses=(), changed=0, files=13, sections=10) -> Result:
    return Result(Candidate(mode, margin), tuple(losses), changed, files, sections)


def test_the_candidates_are_off_every_margin_share_and_extra():
    labels = [c.label for c in CANDIDATES]

    assert labels[0] == "off" and labels[-2:] == ["share", "extra"]
    assert len(labels) == 1 + 21 + 2
    assert {"gate -0.10", "gate +0.00", "gate +0.10"} <= set(labels)


def test_a_candidate_that_loses_anything_on_a_code_question_is_dropped():
    lossy = result("share", losses=["g01"], files=16)
    clean = result("extra", files=14)

    assert choose([lossy, clean]) == Candidate("extra")
    assert choose([lossy]) == OFF


def test_too_few_file_hits_leave_the_documentation_out():
    assert choose([result("share", files=12)]) == OFF
    assert choose([result("share", files=13)]) == Candidate("share")


def test_ties_go_to_sections_then_fewer_changes_then_the_gate_then_the_larger_margin():
    assert choose([result("share", sections=9), result("extra", sections=11)]).mode == "extra"
    assert choose([result("share", changed=60), result("extra", changed=30)]).mode == "extra"
    tied = [result("extra"), result("share"), result("gate", 0.01), result("gate", 0.03)]
    assert choose(tied) == Candidate("gate", 0.03)
    assert choose([result("extra"), result("share")]) == Candidate("share")
    assert choose([result("gate", files=14), result("share", files=15)]).mode == "share"


def pack_of(*parts: tuple[str, int, int]) -> Pack:
    made = tuple(Part(path, start, end, "x", (), (), 0, ()) for path, start, end in parts)
    return Pack(made, 0, 8_000, ())


def test_a_gate_takes_the_share_only_when_the_documentation_is_nearer_than_its_margin():
    off, share, extra = pack_of(), pack_of(("a.py", 1, 2)), pack_of(("b.py", 1, 2))
    packs = Packs(off, share, extra, gap=0.02)

    assert packs.of(Candidate("gate", 0.01)) is share
    assert packs.of(Candidate("gate", 0.02)) is off
    assert Packs(off, share, extra, gap=None).of(Candidate("gate", -0.10)) is off
    assert packs.of(Candidate("extra")) is extra


def test_losses_changes_and_hits_are_counted_from_the_contexts():
    question = GoldenQuestion(
        id="g1",
        question="where is f defined?",
        type=QuestionType.DEFINITION,
        expected_files=("a.py",),
        expected_symbols=("a.py::f",),
    )
    spans = {"a.py::f": (10, 20)}
    whole = pack_of(("a.py", 1, 30))
    cut = pack_of(("a.py", 1, 5))  # the file is there, the symbol is not
    packs = Packs(off=whole, share=cut, extra=whole, gap=1.0)
    docs = Packs(off=pack_of(), share=pack_of(("d.md", 1, 4)), extra=pack_of(), gap=1.0)
    documentation = [(docs, {"d.md"}, [("d.md", 8, 9)])]
    code = [("g1", packs, question, spans)]

    share = result_of(Candidate("share"), code, documentation)
    extra = result_of(Candidate("extra"), code, documentation)

    assert share.losses == ("g1",) and share.changed == 1
    assert (share.file_hits, share.section_hits) == (1, 0)
    assert extra.losses == () and extra.changed == 0 and extra.file_hits == 0
