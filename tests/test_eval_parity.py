import json
from pathlib import Path

import pytest

from coderag.eval.parity import OFFLINE, _commands, compare, main


def _run(folder: Path, name: str, **changes: object) -> None:
    data = {
        "run_id": name,
        "commit": name,
        "settings": {"qdrant": name, "points": 3},
        "questions": [{"id": "g01", "hits": [{"path": "a.py", "score": 0.5}]}],
        "answers": {"records": [{"answer": "text", "paid_usd": 0.0}]},
        **changes,
    }
    (folder / "fastapi-hybrid").mkdir(parents=True)
    (folder / "fastapi-hybrid" / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")


def _hits(path: str, score: float) -> list[dict]:
    return [{"id": "g01", "hits": [{"path": path, "score": score}]}]


def test_the_same_results_compare_equal_whatever_the_run_metadata(tmp_path: Path):
    _run(tmp_path / "before", "one")
    _run(tmp_path / "after", "two", questions=_hits("a.py", 0.5 + 4e-7))
    result = compare(tmp_path / "before", tmp_path / "after")
    assert result.same and result.files == 1 and result.values > 0
    assert result.largest_score_difference == pytest.approx(4e-7)


@pytest.mark.parametrize(
    "changes",
    [
        {"questions": _hits("b.py", 0.5)},
        {"questions": _hits("a.py", 0.6)},
        {"questions": []},
        {"answers": {"records": [{"answer": "another", "paid_usd": 0.0}]}},
        {"extra": 1},
    ],
)
def test_a_changed_result_is_reported(tmp_path: Path, changes: dict):
    _run(tmp_path / "before", "one")
    _run(tmp_path / "after", "two", **changes)
    assert not compare(tmp_path / "before", tmp_path / "after").same
    assert main(["compare", str(tmp_path / "before"), str(tmp_path / "after")]) == 1


def test_a_missing_result_is_reported(tmp_path: Path):
    _run(tmp_path / "before", "one")
    (tmp_path / "after").mkdir()
    assert compare(tmp_path / "before", tmp_path / "after").differences == [
        "fastapi-hybrid.json: only in one run"
    ]
    assert not compare(tmp_path / "after", tmp_path / "after").same  # nothing is not a match


def test_the_text_report_of_the_context_is_compared(tmp_path: Path):
    for folder, text in (("before", "0.89"), ("after", "0.78")):
        (tmp_path / folder / "fastapi-context").mkdir(parents=True)
        (tmp_path / folder / "fastapi-context" / "context.md").write_text(text, encoding="utf-8")
    assert compare(tmp_path / "before", tmp_path / "after").differences == [
        "fastapi-context/context.md: the text differs"
    ]


def test_the_runs_of_configurations_are_compared_one_by_one(tmp_path: Path):
    for folder, score in (("before", 3), ("after", 4)):
        (tmp_path / folder / "heldout").mkdir(parents=True)
        for key, value in (("A", 3), ("B", score)):
            (tmp_path / folder / "heldout" / f"{key}.json").write_text(
                json.dumps({"correctness": value}), encoding="utf-8"
            )
    result = compare(tmp_path / "before", tmp_path / "after")
    assert result.files == 2
    assert result.differences == ["heldout/B.json.correctness: '3' against '4'"]


def test_a_run_can_pay_nothing():
    assert all(value == "0" for name, value in OFFLINE.items() if name.endswith("_USD"))
    assert OFFLINE["ANTHROPIC_API_KEY"] and OFFLINE["VOYAGE_API_KEY"]


def test_the_runs_cover_both_golden_sets_and_the_held_out_set(tmp_path: Path):
    commands = _commands(tmp_path)
    names = [name for name, _ in commands]
    assert names[-1] == "held-out"
    for name, arguments in commands:  # every step names its repository
        assert arguments[arguments.index("--repo") + 1] == (
            "click" if "click" in name else "fastapi"
        )
    for repo in ("fastapi", "click"):
        for part in ("golden dense", "golden sparse", "golden hybrid", "context recall"):
            assert f"{repo} {part}" in names
        assert f"{repo} default contexts" in names
    assert "fastapi golden answers (ablation)" in names


def test_a_run_refuses_a_folder_with_results(tmp_path: Path):
    _run(tmp_path, "one")
    assert main(["run", "--out", str(tmp_path), "--qdrant", "local"]) == 2
