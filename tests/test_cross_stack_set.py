"""The cross-stack sets (S27): well formed, true to the pinned clones, and no flow asked twice."""

from collections import Counter
from pathlib import Path

import pytest

from coderag.config import Settings
from coderag.eval.answer_notes import load_notes, verify_note
from coderag.eval.cross_stack import (
    GOLDEN,
    GOLDEN_NOTES,
    HELDOUT,
    HELDOUT_NOTES,
    REPOS,
    Flow,
    indexed_files,
    load_cross,
    repeated,
    verify_cross,
)
from coderag.graph.build import repository_revision

REVISIONS = {
    "tempo": "df63bad9902d697fdae1e257a8ca97d8f45232e3",
    "openstudy": "e1d73643ef723b9bccfc0b2d3e3707b5cabf49ba",
    "bucketwise": "27ff33ad401dd8d2c565cf4f6009f418e512cb76",
}
MANDATORY = {Flow.REGISTER, Flow.LOGIN, Flow.CREATE, Flow.LIST}
SUFFIXES = (".cs", ".ts", ".tsx", ".js", ".py", ".sql", ".json", ".yml", ".yaml")
QUESTIONS = load_cross(GOLDEN)
HELD_OUT = load_cross(HELDOUT)
NOTES = {**load_notes(GOLDEN_NOTES), **load_notes(HELDOUT_NOTES)}


def test_the_golden_set_has_fifteen_questions_for_each_repository():
    assert [q.id for q in QUESTIONS] == [f"{r[0]}{n:02}" for r in REPOS for n in range(1, 16)]
    assert Counter(q.repo for q in QUESTIONS) == dict.fromkeys(REPOS, 15)


def test_the_held_out_set_has_eight_for_each_in_files_of_its_own():
    assert [q.id for q in HELD_OUT] == [f"{r[0]}h{n:02}" for r in REPOS for n in range(1, 9)]
    assert Counter(q.repo for q in HELD_OUT) == dict.fromkeys(REPOS, 8)
    assert list(load_notes(GOLDEN_NOTES)) == [q.id for q in QUESTIONS]
    assert list(load_notes(HELDOUT_NOTES)) == [q.id for q in HELD_OUT]


@pytest.mark.parametrize("repo", REPOS)
def test_register_login_create_and_list_are_asked_about_every_repository(repo):
    assert {q.flow for q in QUESTIONS if q.repo == repo} >= MANDATORY


def test_no_flow_is_asked_twice_in_the_two_sets_together():
    assert repeated([*QUESTIONS, *HELD_OUT]) == []


@pytest.mark.parametrize("repo", REPOS)
def test_every_place_and_key_point_is_in_the_pinned_clone(repo):
    clone = Path("data/repos") / repo
    if not clone.is_dir():
        pytest.skip(f"the clone of {repo} is not here (see eval/README.md)")
    assert repository_revision(clone) == f"{repo}@{REVISIONS[repo]}"
    indexed = indexed_files(clone, Settings())
    asked = [q for q in (*QUESTIONS, *HELD_OUT) if q.repo == repo]

    problems = [p for q in asked for p in verify_cross(q, indexed)]
    problems += [p for q in asked for p in verify_note(NOTES[q.id], clone, ("",), SUFFIXES)]

    assert problems == []
