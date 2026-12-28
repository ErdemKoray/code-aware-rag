"""CI must not be able to call a real service (decision E3)."""

import tomllib
from pathlib import Path

import httpx
import pytest
from live_guard import live_skip_reason

from coderag.config import Settings

ROOT = Path(__file__).resolve().parent.parent


def test_live_tests_are_deselected_by_default_and_the_marker_is_declared():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    options = config["tool"]["pytest"]["ini_options"]

    assert "not live" in options["addopts"]
    assert any(marker.startswith("live:") for marker in options["markers"])


def test_the_workflow_gives_the_tests_no_key_or_secret():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "VOYAGE" not in workflow
    assert "ANTHROPIC" not in workflow
    assert "secrets." not in workflow
    assert "-m live" not in workflow


@pytest.mark.parametrize("variable", ["CI", "GITHUB_ACTIONS"])
def test_a_live_test_is_skipped_in_ci_even_with_a_key(variable):
    assert live_skip_reason({variable: "true"}, "a-key") is not None


def test_a_live_test_is_skipped_without_a_key():
    assert live_skip_reason({}, None) == "VOYAGE_API_KEY is not set"
    assert live_skip_reason({}, "") == "VOYAGE_API_KEY is not set"


def test_a_live_test_may_run_with_a_key_outside_ci():
    assert live_skip_reason({"PATH": "x"}, "a-key") is None
    assert live_skip_reason({"CI": ""}, "a-key") is None


def test_the_key_name_of_a_live_test_is_in_its_skip_reason():
    assert live_skip_reason({}, None, "ANTHROPIC_API_KEY") == "ANTHROPIC_API_KEY is not set"
    assert live_skip_reason({"CI": "true"}, "a-key", "ANTHROPIC_API_KEY") is not None


def test_a_test_cannot_reach_voyage_with_a_real_client():
    with pytest.raises(AssertionError, match="Voyage"), httpx.Client() as client:
        client.post("https://api.voyageai.com/v1/embeddings", json={})


def test_a_test_does_not_see_the_real_cost_logs():
    settings = Settings()

    assert "data" not in (settings.answer_log_path.parent.name, settings.judge_log_path.parent.name)
