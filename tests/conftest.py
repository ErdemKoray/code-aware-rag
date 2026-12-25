from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _private_index_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test writes the real manifest or symbol graph: every test gets files of its own."""
    monkeypatch.setenv("MANIFEST_PATH", str(tmp_path / "manifest.sqlite"))
    monkeypatch.setenv("GRAPH_DB_PATH", str(tmp_path / "graph.sqlite"))
