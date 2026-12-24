"""A hanging test must be stopped, not lock the run (decision G2)."""

import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_every_test_has_a_default_timeout():
    options = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"][
        "pytest"
    ]["ini_options"]

    assert 30 <= options["timeout"] <= 300


def test_a_test_that_hangs_is_stopped(tmp_path):
    (tmp_path / "test_hang.py").write_text(
        "import time\n\n\ndef test_hang():\n    time.sleep(60)\n", encoding="utf-8"
    )

    done = subprocess.run(
        [sys.executable, "-m", "pytest", "test_hang.py", "--timeout=1", "-p", "no:cacheprovider"]
        + ["-o", "addopts="],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=50,
    )

    assert done.returncode != 0
    assert "Timeout" in done.stdout + done.stderr


def test_live_tests_have_a_longer_timeout_than_the_default():
    source = (ROOT / "tests" / "test_embed_live.py").read_text(encoding="utf-8")

    assert "pytest.mark.timeout(600)" in source
