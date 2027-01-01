"""What `scripts/ci_status.py` says about the jobs of a push (S30)."""

import importlib.util
import sys
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location("ci_status", Path("scripts/ci_status.py"))
assert _SPEC is not None and _SPEC.loader is not None
ci = importlib.util.module_from_spec(_SPEC)
sys.modules["ci_status"] = ci  # a dataclass looks its module up
_SPEC.loader.exec_module(ci)


def job(name="test (3.14)", status="completed", conclusion="success", failed=()):
    steps = [{"name": step, "conclusion": "failure"} for step in failed]
    steps.append({"name": "Lint", "conclusion": "success"})
    return {"name": name, "status": status, "conclusion": conclusion, "steps": steps}


def github(*answers):
    """An API that gives the jobs of one answer after the other; the last one stays."""
    left = list(answers)

    def get(path):
        if "/jobs" not in path:
            assert path.endswith("head_sha=abc")
            return {"workflow_runs": [{"id": 7}] if left[0] else []}
        jobs = left[0] if len(left) == 1 else left.pop(0)
        return {"jobs": jobs}

    return get


@pytest.mark.parametrize(
    "remote",
    [
        "https://github.com/someone/a-project.git",
        "https://github.com/someone/a-project",
        "git@github.com:someone/a-project.git",
    ],
)
def test_the_repository_is_read_from_the_remote(remote):
    assert ci.slug_of(remote) == "someone/a-project"


def test_another_host_is_refused():
    with pytest.raises(ValueError, match="GitHub"):
        ci.slug_of("https://example.com/someone/a-project.git")


def test_one_red_job_makes_the_push_red_and_names_its_step():
    get = github([job(), job("compose", conclusion="failure", failed=["Smoke test"])])

    found, text = ci.look(get, "a/b", "abc", 0)

    assert found == ci.RED
    assert "compose: failure (Smoke test)" in text


def test_a_red_job_is_told_while_others_still_run():
    get = github([job(status="in_progress", conclusion=None), job("compose", conclusion="failure")])

    assert ci.look(get, "a/b", "abc", 600, sleep=pytest.fail)[0] == ci.RED


def test_a_cancelled_job_is_not_green():
    assert ci.look(github([job(conclusion="cancelled")]), "a/b", "abc", 0)[0] == ci.RED


def test_waiting_ends_when_every_job_has_ended():
    slept = []
    get = github([job(), job("compose", "in_progress", None)], [job(), job("compose")])

    found, text = ci.look(get, "a/b", "abc", 600, sleep=slept.append)

    assert (found, slept) == (ci.GREEN, [ci.PAUSE])
    assert text == "test (3.14): success\ncompose: success"


def test_no_run_and_a_run_that_does_not_end_are_not_green():
    slept = []
    still = github([job(status="queued", conclusion=None)])

    assert ci.look(github([]), "a/b", "abc", 0) == (ci.UNKNOWN, "no run for this commit yet")
    assert ci.look(still, "a/b", "abc", 2 * ci.PAUSE, sleep=slept.append)[0] == ci.UNKNOWN
    assert len(slept) == 2


def test_the_limit_of_requests_is_said_and_not_waited_for():
    def get(path):
        raise urllib.error.HTTPError(path, 403, "rate limit exceeded", Message(), None)

    found, text = ci.look(get, "a/b", "abc", 600, sleep=pytest.fail)

    assert found == ci.UNKNOWN
    assert "limit" in text
