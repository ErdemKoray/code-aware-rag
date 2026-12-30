"""The cross-stack questions: their schema, their check, and the rule for two who differ (S27)."""

from dataclasses import replace

import pytest

from coderag.config import Settings
from coderag.eval.cross_stack import (
    HELD_OUT,
    MANDATORY,
    REPOS,
    WRITTEN,
    CrossQuestion,
    Flow,
    Layer,
    Opinion,
    Place,
    Role,
    Verdict,
    called_required,
    code_names,
    differing,
    held_out_slots,
    incomplete,
    indexed_files,
    misunderstood,
    parse_question,
    question_to_data,
    reconcile,
    repeated,
    same_entry,
    to_arbiter,
    verify_cross,
)

FORM = """export function TaskForm() {
  const save = () => fetch("/api/tasks", { method: "POST" });
  return <button onClick={save}>Save</button>;
}
"""
ROUTES = """@router.post("/tasks")
def create_task(body: TaskIn):
    return tasks.create(body)
"""
STORE = """def create(body):
    password = "hunter2hunter2"
    return db.execute("INSERT INTO tasks (title) VALUES (%s)", body.title)
"""
SCHEMA = "CREATE TABLE tasks (\n  id serial PRIMARY KEY,\n  title text NOT NULL\n);\n"

UI = Place(Layer.UI, "web/form.tsx", "TaskForm", 1, 4, 'fetch("/api/tasks"')
API = Place(Layer.API, "app/routes.py", "create_task", 1, 3, "tasks.create(body)")
DATA = Place(Layer.DATA, "app/store.py", "create", 1, 3, "INSERT INTO tasks")
SQL = Place(Layer.DATA, "db/schema.sql", "tasks", 1, 4, "title text NOT NULL")
QUESTION = CrossQuestion(
    id="t01",
    repo="tempo",
    flow=Flow.CREATE,
    entry="POST /api/tasks",
    question="What happens when I press Save on a new task?",
    required=(UI, API, DATA),
    helpful=(SQL,),
)


@pytest.fixture(scope="module")
def indexed(tmp_path_factory):
    root = tmp_path_factory.mktemp("clone")
    files = {
        "web/form.tsx": FORM,
        "app/routes.py": ROUTES,
        "app/store.py": STORE,
        "db/schema.sql": SCHEMA,
        "package-lock.json": "{}",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    return indexed_files(root, Settings(_env_file=None))


def test_a_question_that_is_right_has_no_problem(indexed):
    assert verify_cross(QUESTION, indexed) == []


def test_a_question_survives_being_written_and_read():
    assert parse_question(question_to_data(QUESTION)) == QUESTION


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"required": (UI, API, replace(DATA, end=30))}, "has 3 lines"),
        ({"required": (UI, API, replace(DATA, quote="DELETE FROM"))}, "the quote"),
        ({"required": (UI, API, replace(DATA, symbol="destroy"))}, "is not a name"),
        ({"required": (UI, API, replace(DATA, file="app/gone.py"))}, "not an indexed file"),
        ({"required": (UI, API, replace(DATA, file="package-lock.json"))}, "not an indexed file"),
        ({"required": (UI, API, replace(DATA, quote="hunter2hunter2"))}, "the quote"),
        ({"required": (UI, API)}, "no required place in data"),
        ({"helpful": (replace(DATA, layer=Layer.SERVICE),)}, "required and helpful at once"),
        ({"question": "What does createTask do when I press Save?"}, "names code"),
        ({"entry": "/api/tasks"}, "is not 'METHOD /path'"),
    ],
)
def test_what_is_wrong_is_said(indexed, change, said):
    problems = verify_cross(replace(QUESTION, **change), indexed)

    assert any(said in problem for problem in problems), problems


def test_a_file_may_play_two_parts(indexed):
    both = replace(QUESTION, required=(UI, API, replace(API, layer=Layer.DATA)))

    assert verify_cross(both, indexed) == []


def test_names_from_the_code_are_seen_and_words_of_the_product_are_not():
    assert code_names("Does handleSubmit call create_task in store.py at /api/tasks?") == [
        "handleSubmit",
        "create_task",
        "store.py",
        "/api/tasks?",
    ]
    assert code_names("How does OpenStudy import a GPX file on iOS, and why?") == []


def test_the_same_flow_twice_is_found():
    other = replace(QUESTION, id="t02", entry="post /api/Tasks/", required=(UI, SQL))

    assert same_entry("GET /a/{id:guid}") == same_entry("GET /a/:key") == "GET /a/{}"
    assert repeated([QUESTION, other]) == ["t01 and t02 go through POST /api/tasks"]
    apart = replace(other, entry="GET /x", required=(UI, API, DATA))
    assert repeated([QUESTION, apart]) == ["t01 and t02 share 100% of their places"]
    assert repeated([QUESTION, replace(other, repo="openstudy")]) == []


def test_the_held_out_slots_are_drawn_once_and_never_mandatory():
    slots = held_out_slots()

    assert slots == held_out_slots()
    assert set(slots) == set(REPOS)
    for drawn in slots.values():
        assert len(drawn) == HELD_OUT
        assert min(drawn) > MANDATORY and max(drawn) <= WRITTEN


# --- the writer, the auditor and the arbiter -----------------------------------------------------

SERVICE = Place(Layer.SERVICE, "app/rules.py", "check", 1, 5, "def check")


def says(role, *layers):
    return Verdict(role, frozenset(layers))


def test_what_both_call_required_needs_no_arbiter():
    one = Opinion((UI, API, DATA))

    assert to_arbiter(one, one) == []
    assert reconcile(one, one, {}) == one


@pytest.mark.parametrize(
    ("auditor", "verdict", "role"),
    [
        (Opinion((UI, API, DATA)), Role.REQUIRED, Role.REQUIRED),
        (Opinion((UI, API, DATA)), Role.HELPFUL, Role.HELPFUL),
        (Opinion((UI, API, DATA)), Role.NEITHER, Role.NEITHER),
        (Opinion((UI, API, DATA), (SERVICE,)), Role.REQUIRED, Role.REQUIRED),
        (Opinion((UI, API, DATA), (SERVICE,)), Role.NEITHER, Role.HELPFUL),
    ],
)
def test_two_of_three_decide_about_a_file(auditor, verdict, role):
    writer = Opinion((UI, API, DATA, SERVICE))

    assert differing(writer, auditor) == ["app/rules.py"]
    assert len(called_required(writer, auditor)) == 4
    made = reconcile(writer, auditor, {"app/rules.py": says(verdict, Layer.SERVICE)})
    assert made.role("app/rules.py") is role


def test_the_arbiter_must_have_been_asked():
    with pytest.raises(ValueError, match="app/rules.py"):
        reconcile(Opinion((UI, SERVICE)), Opinion((UI,)), {})


def test_a_file_only_named_as_helpful_stays_helpful():
    made = reconcile(Opinion((UI, API, DATA)), Opinion((UI, API, DATA), (SQL,)), {})

    assert made.helpful == (SQL,)


def test_layers_go_by_the_majority_too_and_the_lines_by_the_writer():
    here = replace(DATA, start=2)
    there = replace(DATA, layer=Layer.SERVICE, start=1)
    writer, auditor = Opinion((UI, API, here)), Opinion((UI, API, there))

    assert to_arbiter(writer, auditor) == ["app/store.py"]
    made = reconcile(writer, auditor, {"app/store.py": says(Role.REQUIRED, Layer.SERVICE)})
    assert made.places("app/store.py") == (there,)
    made = reconcile(writer, auditor, {"app/store.py": says(Role.REQUIRED, Layer.DATA)})
    assert made.places("app/store.py") == (here,)
    made = reconcile(writer, auditor, {"app/store.py": says(Role.NEITHER)})
    assert made.places("app/store.py") == (here,)


def test_two_who_followed_different_flows():
    elsewhere = replace(UI, file="web/other.tsx")

    assert not misunderstood(Opinion((UI, API)), Opinion((UI, API, DATA)))
    assert misunderstood(Opinion((UI, API)), Opinion((elsewhere, API)))
    assert incomplete(Opinion((UI, API))) == [Layer.DATA]
