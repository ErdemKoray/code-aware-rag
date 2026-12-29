"""The script that measures the job queue (S24): it runs, and its numbers mean what it says."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "measure_jobs.py"


def load():
    spec = importlib.util.spec_from_file_location("measure_jobs", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_measurement_runs_without_a_key(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("QDRANT_URL", raising=False)

    found = load().measure(tmp_path, delay=0.0)

    assert set(found["side_by_side"]) == {"1_at_a_time", "3_at_a_time"}
    assert found["crash"] == {
        "chunks": 301,
        "stored_before_the_death": 128,
        "embedded_by_the_second_attempt": 173,
        "embedded_twice": 0,
    }
    assert found["refused"] == {"error": "repo_too_large", "attempts": 1, "calls": 0}
