"""What became of the last push: every job of the CI, the smoke test of the Docker stack included.

    uv run python scripts/ci_status.py            # as it is now
    uv run python scripts/ci_status.py --wait     # until every job has ended

It asks the public API of GitHub for the runs of the commit that is checked out, without a key.
That allows 60 requests an hour, so `--wait` asks once a minute at most. The exit code is 0 when
every job is green, 1 when one is not, and 2 when it cannot be said: no run yet, still running, or
the limit is reached. Unknown is not green.
"""

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

API = "https://api.github.com"
GREEN, RED, UNKNOWN = 0, 1, 2
PAUSE = 60.0  # seconds between two looks

Get = Callable[[str], Mapping[str, Any]]


@dataclass(frozen=True, slots=True)
class Job:
    name: str
    status: str  # queued, in_progress, completed
    conclusion: str | None  # success, failure, cancelled, ...; None until it has ended
    failed: tuple[str, ...]  # the steps that failed

    @property
    def ended(self) -> bool:
        return self.status == "completed"

    @property
    def green(self) -> bool:
        return self.ended and self.conclusion == "success"


def slug_of(remote: str) -> str:
    """`owner/name` out of the address of a remote."""
    found = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", remote.strip())
    if found is None:
        raise ValueError("the remote is not a repository on GitHub")
    return found.group(1)


def jobs_of(get: Get, slug: str, commit: str) -> list[Job]:
    """The jobs of every run of a commit; none when no run was made yet."""
    jobs = []
    for run in get(f"/repos/{slug}/actions/runs?head_sha={commit}")["workflow_runs"]:
        for job in get(f"/repos/{slug}/actions/runs/{run['id']}/jobs")["jobs"]:
            failed = tuple(s["name"] for s in job["steps"] if s["conclusion"] == "failure")
            jobs.append(Job(job["name"], job["status"], job["conclusion"], failed))
    return jobs


def verdict(jobs: Sequence[Job]) -> int:
    """Red as soon as one job is; green only when there are jobs and all of them are."""
    if any(job.ended and not job.green for job in jobs):
        return RED
    return GREEN if jobs and all(job.green for job in jobs) else UNKNOWN


def show(jobs: Sequence[Job]) -> str:
    if not jobs:
        return "no run for this commit yet"
    lines = []
    for job in jobs:
        failed = f" ({', '.join(job.failed)})" if job.failed else ""
        lines.append(f"{job.name}: {job.conclusion or job.status}{failed}")
    return "\n".join(lines)


def fetch(path: str) -> Mapping[str, Any]:
    request = urllib.request.Request(API + path, headers={"User-Agent": "generic-client"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        found: Mapping[str, Any] = json.load(answer)
    return found


def look(
    get: Get, slug: str, commit: str, wait: float, sleep: Callable[[float], None] = time.sleep
) -> tuple[int, str]:
    """The verdict on a commit and what to print, after `wait` seconds at the latest."""
    left = wait
    while True:
        try:
            jobs = jobs_of(get, slug, commit)
            found, text = verdict(jobs), show(jobs)
        except urllib.error.HTTPError as error:
            limit = error.code in (403, 429)
            found = UNKNOWN
            text = f"GitHub answers {error.code}" + (": limit of requests reached" if limit else "")
            left = 0 if limit else left
        except (urllib.error.URLError, TimeoutError) as error:
            found, text = UNKNOWN, f"no answer from GitHub: {error}"
        if found != UNKNOWN or left <= 0:
            return found, text
        sleep(PAUSE)
        left -= PAUSE


def _git(*arguments: str) -> str:
    done = subprocess.run(["git", *arguments], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The jobs of the CI for a commit.")
    parser.add_argument("commit", nargs="?", default="HEAD", help="default: what is checked out")
    parser.add_argument("--wait", action="store_true", help="until every job has ended")
    parser.add_argument("--minutes", type=float, default=25.0, help="how long --wait waits")
    args = parser.parse_args(argv)
    commit = _git("rev-parse", args.commit)
    slug = slug_of(_git("remote", "get-url", "origin"))
    found, text = look(fetch, slug, commit, args.minutes * 60 if args.wait else 0)
    print(f"{commit[:7]}: {('green', 'RED', 'not known')[found]}\n{text}")
    return found


if __name__ == "__main__":
    sys.exit(main())
