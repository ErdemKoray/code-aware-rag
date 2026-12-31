"""How far the links of the graph lead from an endpoint (S29)."""

import json
from pathlib import Path

import pytest
from test_adapter_csharp import DATA, FILES, SERVICES
from test_graph_aspnet import build

from coderag.eval import reach
from coderag.graph.schema import open_graph

CAUSES = Path("eval/aspnet/reach_causes.json")


def line(source, text):
    (number,) = [n for n, row in enumerate(source.split("\n"), start=1) if text in row]
    return number


def need(layer, file, number):
    return {"layer": layer, "file": file, "start": number, "end": number}


CREATE = {
    "id": "q1",
    "repo": "shop",
    "entry": "POST /api/Users/{id}",
    "required": [
        need("ui", "page.tsx", 1),
        need("api", "Api.cs", 1),
        need("service", "Services.cs", line(SERVICES, "async Task<User> CreateAsync")),
        need("data", "Data.cs", line(DATA, "async Task AddAsync")),
        need("data", "Program.cs", 1),
    ],
}
ORDER = {
    "id": "q2",
    "repo": "shop",
    "entry": "DELETE /api/orders/{id:int}",
    "required": [need("data", "Data.cs", line(DATA, "public class Order "))],
}


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    root = tmp_path_factory.mktemp("shop")
    for path, text in FILES.items():
        (root / path).write_text(text, encoding="utf-8", newline="\n")
    path = tmp_path_factory.mktemp("db") / "g.sqlite"
    build(root, path).close()
    return path


@pytest.fixture
def graph(database):
    connection = open_graph(database)
    yield connection
    connection.close()


def name(graph, symbol):
    return graph.execute("SELECT qualname FROM symbols WHERE id = ?", (symbol,)).fetchone()[0]


def test_an_entry_is_the_method_that_answers_it(graph):
    assert name(graph, reach.endpoint_of(graph, "POST /api/users/{other}")) == (
        "UsersController.Create"
    )
    # A function written in place is part of the method that maps it.
    assert name(graph, reach.endpoint_of(graph, "DELETE /api/orders/{id:int}")) == (
        "OrderEndpoints.MapOrders"
    )
    assert reach.endpoint_of(graph, "GET /api/users/{id}") is None


def test_the_way_leads_through_the_interface_to_the_class(graph):
    result = reach.measure(graph, [CREATE], with_data=False)
    assert result.starts == {"q1": "Api.cs::UsersController.Create"}
    service, repository, program = result.places  # neither the page nor the endpoint itself
    assert (service.layer, repository.layer) == ("service", "data")
    # The interface is in the same file: the file is one step away, the method that runs is too.
    assert service.by_file.step == 1
    assert service.by_lines.via == ("UsersController.Create", "UserService.CreateAsync")
    assert repository.by_lines.via[-1] == "Repository.AddAsync"
    assert repository.by_lines.step == 2
    assert (program.by_file, program.by_lines) == (None, None)
    assert result.sizes["q1"][:3] == [1, 2, 3]


def test_the_entity_is_a_step_only_when_data_is_followed(graph):
    (calls,) = reach.measure(graph, [ORDER], with_data=False).places
    (data,) = reach.measure(graph, [ORDER], with_data=True).places
    assert calls.by_lines is None
    assert (data.by_lines.step, data.by_lines.via[-1]) == (1, "Order")


def test_an_endpoint_that_is_not_there_reaches_nothing(graph):
    lost = {**ORDER, "entry": "GET /nowhere"}
    result = reach.measure(graph, [lost], with_data=True)
    assert result.starts == {} and result.places[0].by_file is None
    assert set(result.sizes["q2"]) == {0}
    assert "Endpoints found in the graph: 0 of 1; not found: q2." in reach.render([result], {})


def test_the_report_says_why_a_place_is_not_reached(database, tmp_path, monkeypatch, capsys):
    questions = tmp_path / "questions.jsonl"
    rows = [CREATE, ORDER, {**ORDER, "id": "x1", "repo": "other"}]
    questions.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    monkeypatch.setattr(reach, "QUESTIONS", questions)
    causes = tmp_path / "causes.json"
    causes.write_text('{"q1 Program.cs": "It only starts the program."}', encoding="utf-8")
    report = tmp_path / "out" / "reach.md"
    arguments = ["--graph", str(database), "--repo", "shop"]
    assert reach.main([*arguments, "--causes", str(causes), "-o", str(report)]) == 0
    text = report.read_text(encoding="utf-8")
    assert "| q1 · data · `Program.cs` | the file | It only starts the program. | nothing |" in text
    assert "x1" not in text
    assert reach.main(arguments) == 0
    assert "not looked at" in capsys.readouterr().out


def test_the_written_causes_are_of_places_that_are_asked_for():
    lines = reach.QUESTIONS.read_text(encoding="utf-8").splitlines()
    asked = {
        f"{one['id']} {item['file']}"
        for one in map(json.loads, lines)
        for item in one["required"]
        if item["layer"] in reach.LAYERS
    }
    causes = json.loads(CAUSES.read_text(encoding="utf-8"))
    assert causes and set(causes) <= asked
