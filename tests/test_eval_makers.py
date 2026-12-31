import json
from pathlib import Path

from graph_repo import FILES

from coderag.config import Settings
from coderag.eval.makers import compare, dump_sources, main
from coderag.service.repository import read_sources


def _dump(root: Path, out: Path) -> dict[str, int]:
    return dump_sources(read_sources(Settings(_env_file=None), root), "model", out)


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for name, text in {**FILES, "README.md": "# Title\n\nSome text.\n"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    return root


def test_the_same_repository_gives_the_same_dump(tmp_path: Path) -> None:
    root = _repo(tmp_path)

    counts = _dump(root, tmp_path / "a")
    _dump(root, tmp_path / "b")

    lines, differences = compare(tmp_path / "a", tmp_path / "b")
    assert differences == [] and lines == sum(counts.values())
    assert counts["sections"] == 1 and counts["graph.routes"] and counts["graph.depends"]
    chunk = json.loads((tmp_path / "a" / "chunks.jsonl").read_text("utf-8").splitlines()[0])
    assert chunk["embedding_text"] and chunk["payload"]["chunk_id"] == chunk["id"]
    assert not (tmp_path / "a" / "graph.tmp").exists()
    # what says which version of the program made the graph is not compared
    assert "graph.meta" not in counts and "graph.readers" not in counts


def test_any_difference_is_reported_by_file_and_line(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _dump(root, tmp_path / "a")
    (root / "pkg/helpers.py").write_text("def shout(text):\n    return text\n", encoding="utf-8")
    _dump(root, tmp_path / "b")

    _, differences = compare(tmp_path / "a", tmp_path / "b")

    changed = {line.split(":")[0] for line in differences}
    assert {"chunks.jsonl", "files.jsonl", "graph.symbols.jsonl"} <= changed
    assert "sections.jsonl" not in changed
    assert main(["compare", str(tmp_path / "a"), str(tmp_path / "b")]) == 1


def test_a_missing_file_and_an_empty_dump_are_differences(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _dump(root, tmp_path / "a")
    _dump(root, tmp_path / "b")
    (tmp_path / "b" / "graph.calls.jsonl").unlink()

    assert compare(tmp_path / "a", tmp_path / "b")[1] == ["graph.calls.jsonl: only in one dump"]
    assert compare(tmp_path / "x", tmp_path / "y")[1]


def test_a_new_table_with_nothing_in_it_is_not_a_difference(tmp_path: Path) -> None:
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "graph.calls.jsonl").write_text("[1]\n", encoding="utf-8")
    (tmp_path / "b/graph.new.jsonl").write_text("", encoding="utf-8")
    assert compare(tmp_path / "a", tmp_path / "b")[1] == []
    (tmp_path / "b/graph.new.jsonl").write_text("[1]\n", encoding="utf-8")
    assert compare(tmp_path / "a", tmp_path / "b")[1] == ["graph.new.jsonl: only in one dump"]
