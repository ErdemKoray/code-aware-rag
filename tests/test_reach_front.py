"""How far the links of the graph lead from the front end (S30)."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from coderag.eval import reach, reach_front
from coderag.graph.build import build_graph, read_repository
from coderag.graph.schema import open_graph

FILES = {
    "web/package.json": '{"name": "web"}',
    "web/src/api.ts": """export const users = () => fetch("/api/users");
export const other = () => fetch("/api/other");
""",
    "web/src/page.tsx": """import { other, users } from "./api";
import { Row } from "./row";

export function Page() {
  users();
  other();
  return <Row />;
}
""",
    "web/src/row.tsx": """export function Row() {
  return <li />;
}
""",
    "server/store.py": """class Store:
    def __init__(self):
        self.rows = load()


def load():
    return []
""",
    "server/session.py": """from server.store import Store


def get_store():
    return Store()
""",
    "server/side.py": """def nothing():
    return 1
""",
    "server/main.py": """from fastapi import Depends, FastAPI
from server.session import get_store
from server.side import nothing

app = FastAPI()


@app.get("/api/users")
def every_user(store=Depends(get_store)):
    return store.rows


@app.get("/api/other")
def something_else():
    return nothing()
""",
}


def need(layer, file, text):
    (line,) = [n for n, row in enumerate(FILES[file].split("\n"), start=1) if text in row]
    return {"layer": layer, "file": file, "start": line, "end": line}


BEHIND = [
    need("service", "server/session.py", "return Store()"),
    need("data", "server/store.py", "return []"),
    need("data", "server/main.py", "return store.rows"),
]
PAGE = {
    "id": "q1",
    "repo": "shop",
    "entry": "GET /api/users",
    "required": [
        need("ui", "web/src/page.tsx", "users();"),
        need("ui", "web/src/api.ts", '"/api/users"'),
        need("api", "server/main.py", "def every_user"),
        *BEHIND,
    ],
}
# The first place is the part that is shown, the page around it makes the request.
ROW = {
    **PAGE,
    "id": "q2",
    "required": [need("ui", "web/src/row.tsx", "<li />"), *PAGE["required"]],
}
FIRST, NO_DATA, ONLY_ENTRY, EVERY, ENDPOINT = reach_front.WALKS


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    root = tmp_path_factory.mktemp("shop")
    for path, text in FILES.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8", newline="\n")
    path = tmp_path_factory.mktemp("graphs") / "shop.sqlite"
    build_graph(read_repository(root, 500_000, 4_000, "all"), path)
    return path


@pytest.fixture
def graph(database):
    with closing(open_graph(database)) as connection:
        yield connection


def changed(database, tmp_path, *statements):
    copy = tmp_path / "g.sqlite"
    copy.write_bytes(database.read_bytes())
    with closing(sqlite3.connect(copy)) as graph:
        for statement in statements:
            graph.execute(statement)
        graph.commit()
    return copy


def test_the_steps_are_counted_from_the_endpoint(graph):
    (way,) = reach_front.walk(graph, [PAGE], FIRST)
    service, store, main = way.places
    assert way.to_entry == 2  # the page calls `users`, and that leads to the endpoint
    assert (way.endpoints, way.front_files) == (2, 3)
    assert main.by_lines.step == 0
    assert main.by_file.via == ("Page", "users", "GET /api/users", "every_user")
    # What FastAPI runs before the function is a link, and so is the constructor of a class.
    assert (service.by_file.step, service.by_lines.via[-1]) == (1, "get_store")
    assert (store.by_file.step, store.by_lines.step) == (2, 4)
    assert store.by_lines.via[-4:] == ("get_store", "Store", "Store.__init__", "load")
    assert way.sizes[:3] == [1, 3, 4]  # the file behind the other endpoint too


def test_only_the_endpoint_of_the_question_is_followed_when_asked_for(graph):
    (way,) = reach_front.walk(graph, [PAGE], ONLY_ENTRY)
    assert (way.endpoints, way.to_entry, way.sizes[:3]) == (1, 2, [1, 2, 3])


def test_a_part_that_is_shown_does_not_lead_back_to_the_page(graph):
    (first,) = reach_front.walk(graph, [ROW], FIRST)
    assert (first.endpoints, first.to_entry, set(first.sizes)) == (0, None, {0})
    assert all(place.by_file is None for place in first.places)
    (every,) = reach_front.walk(graph, [ROW], EVERY)
    assert all(place.by_lines is not None for place in every.places)
    assert every.to_entry == 1  # `users` itself is one of the places


def test_a_link_that_is_not_sure_is_not_followed(database, tmp_path):
    unsure = changed(database, tmp_path, "UPDATE api_links SET status = 'ambiguous'")
    with closing(open_graph(unsure)) as graph:
        (way,) = reach_front.walk(graph, [PAGE], FIRST)
    assert (way.endpoints, way.places[0].by_file) == (0, None)


def test_without_endpoints_the_last_walk_starts_at_the_places_of_the_question(database, tmp_path):
    without = changed(database, tmp_path, "DELETE FROM api_link_endpoints", "DELETE FROM endpoints")
    with closing(open_graph(without)) as graph:
        (way,) = reach_front.walk(graph, [PAGE], ENDPOINT)
        (none,) = reach_front.walk(graph, [PAGE], FIRST)
    assert way.places[2].by_lines.via == ("every_user",)
    assert way.places[1].by_lines.step == 4
    assert (way.to_entry, none.endpoints) == (None, 0)


def test_the_report_gives_every_cause(database, tmp_path, monkeypatch, capsys):
    questions, causes = tmp_path / "questions.jsonl", tmp_path / "causes.json"
    questions.write_text("\n".join(map(json.dumps, [PAGE, ROW])), encoding="utf-8")
    written = {"q2 server/session.py": "*No link:* it is a part.", "elsewhere": "never shown"}
    causes.write_text(json.dumps(written), encoding="utf-8")
    monkeypatch.setattr(reach_front, "QUESTIONS", questions)
    monkeypatch.setattr(reach_front, "CAUSES", causes)
    report = tmp_path / "out" / "reach.md"
    arguments = ["--graphs", str(database.with_name("{repo}.sqlite")), "--repo", "shop"]

    assert reach_front.main([*arguments, "-o", str(report)]) == 0

    text = report.read_text(encoding="utf-8")
    assert "| shop | service | 0/2 (0%) | 1/2 (50%) |" in text
    assert "| shop | data | 1/4 (25%) | 1/4 (25%) | 2/4 (50%) |" in text
    assert "| shop | 1/2 (50%) | 1/2 (50%) | 2 (2–2) |" in text
    assert "| q2 · service · `server/session.py` | the file | *No link:* it is a part. |" in text
    assert "not looked at" in text and "never shown" not in text

    causes.write_text(json.dumps({"shop": "*Adapter:* there is none."}), encoding="utf-8")
    assert reach_front.main(arguments) == 0
    assert "`shop`, all 3 places: *Adapter:* there is none." in capsys.readouterr().out


def test_the_written_causes_are_of_places_that_are_asked_for():
    lines = reach_front.QUESTIONS.read_text(encoding="utf-8").splitlines()
    asked = {
        f"{one['id']} {item['file']}"
        for one in map(json.loads, lines)
        for item in one["required"]
        if item["layer"] in reach.LAYERS
    }
    causes = json.loads(Path(reach_front.CAUSES).read_text(encoding="utf-8"))
    assert causes and set(causes) <= asked | set(reach_front.REPOS)
