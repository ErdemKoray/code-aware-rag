"""The tools of the tracer: what they find, and everything they must refuse (S31)."""

import pytest
from fake_secrets import P, private_key
from test_context_chain import SHOP
from tracer_helpers import graph_of, toolbox, write

from coderag.tracer.chain import Chain, Seen
from coderag.tracer.edges import Edges
from coderag.tracer.tools import LOOKING, NOTING, READ_LINES, TOOLS, Place, Toolbox

LONG = "\n".join(f"-- line {n}" for n in range(1, 501)) + "\n"
SECRET = "the cake is a lie"


@pytest.fixture
def box(tmp_path):
    """The shop, with a secret beside it: in another repository, in a file that is left out of the
    index, in one that is masked, and behind a link."""
    root = write(tmp_path / "shop", SHOP)
    write(
        root,
        {
            "db/schema.sql": "CREATE TABLE shoes (\n  id INT\n);\n",
            "db/long.sql": LONG,
            "config.yml": f"db:\n  password: {P}config\n  host: local\n",
            "notes.txt": SECRET,  # not indexed
            ".env": f"PASSWORD={P}env",
            "changed.sql": "SELECT 1;\n",
            "key.yml": "key: |\n  " + private_key().replace("\n", "\n  ") + "\nhost: local\n",
        },
    )
    write(tmp_path, {"other/app.py": SECRET, "secret.py": SECRET})
    graph = graph_of(root, tmp_path / "graph.sqlite")
    made = toolbox(
        root, graph, "db/schema.sql", "db/long.sql", "config.yml", "changed.sql", "key.yml"
    )
    (root / "changed.sql").write_text("SELECT 2;\n", encoding="utf-8")
    yield made
    graph.close()


def run(box, name, /, **given):
    return box.run(name, given)


# --- what a tool may not do -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "../secret.py",
        "../other/app.py",
        "server/../../secret.py",
        "server/../server/db.py",
        "./server/db.py",
        "server\\db.py",
        "..\\secret.py",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "file:///etc/passwd",
        ".env",
        "notes.txt",
        "server",
        ".",
        "server/db.py\x00",
        "server/db.py::$DATA",
        "changed.sql",
    ],
)
def test_a_path_that_is_not_indexed_is_refused_and_says_nothing(box, path):
    answer = run(box, "read", path=path, start=1)

    assert not answer.ok
    assert SECRET not in answer.text and P not in answer.text and "SELECT" not in answer.text
    assert box.chain.seen.parts() == []
    assert not run(box, "add_link", layer="data", path=path, start=1, end=1, explanation="x").ok


def test_a_file_that_is_there_and_one_that_is_not_are_refused_alike(box):
    said = [run(box, "read", path=path, start=1).text for path in ("notes.txt", "nothing.txt")]

    assert said[0].split("\n")[1:] == said[1].split("\n")[1:]


def test_what_is_left_out_cannot_be_found_either(box):
    for text in (SECRET, "PASSWORD=", P):
        answer = run(box, "search", query=text, exact=True)
        assert answer.text.endswith("no indexed file holds this text")
    assert "no indexed file" in run(box, "search", query="host", exact=True, under="../").text


def test_a_file_is_shown_without_its_secrets(box):
    shown = run(box, "read", path="config.yml", start=1).text
    assert "host: local" in shown and P not in shown

    key = run(box, "read", path="key.yml", start=1).text
    assert "host: local" in key and "MIIEfake" not in key and "PRIVATE KEY" in key


def test_a_search_result_outside_of_the_index_is_not_shown(tmp_path):
    root = write(tmp_path / "shop", {"a.sql": "SELECT 1;\n", "b.sql": SECRET})
    found = [Place("b.sql", 1, 1, "b"), Place("../secret.py", 1, 1, "c"), Place("a.sql", 1, 1, "a")]
    answer = run(toolbox(root, None, "a.sql", search=lambda _: found), "search", query="anything")

    assert "SELECT 1" in answer.text and SECRET not in answer.text and "b.sql" not in answer.text


@pytest.mark.parametrize(
    ("name", "given"),
    [
        ("write", {"path": "server/db.py", "text": "x"}),
        ("read", {}),
        ("read", {"path": 3, "start": 1}),
        ("read", {"path": "server/db.py", "start": "1"}),
        ("read", {"path": "server/db.py", "start": True}),
        ("read", {"path": "server/db.py", "start": 0}),
        ("read", {"path": "server/db.py", "start": 2, "end": 1}),
        ("read", {"path": "server/db.py", "start": 900}),
        ("search", {"query": " "}),
        ("search", {"query": "x" * 1_000}),
        ("search", {"query": "x", "exact": "yes"}),
        ("symbols", {"name": None}),
        ("links", {"name": "run", "direction": "sideways"}),
        ("links", {"name": "'; DROP TABLE files; --"}),
        ("add_link", {"layer": "cloud", "path": "server/db.py", "start": 1, "explanation": "x"}),
        ("finish", {"summary": "done", "missing": "nothing"}),
        ("finish", {"summary": "done", "missing": ["x"]}),
    ],
)
def test_a_bad_input_is_said_to_the_model_and_raises_nothing(box, name, given):
    answer = box.run(name, given)

    assert not answer.ok and answer.text and not answer.finished


def test_an_input_that_is_no_object_is_refused(box):
    assert not box.run("read", ["server/db.py"]).ok  # type: ignore[arg-type]


# --- looking --------------------------------------------------------------------------------------


def test_lines_are_read_with_their_numbers_and_at_most_so_many(box):
    answer = run(box, "read", path="db/long.sql", start=11, end=500)

    assert answer.text.startswith("call 1: read db/long.sql:L11-500")
    assert f"### db/long.sql:L11-{10 + READ_LINES} (of 500 lines)" in answer.text
    assert " 11| -- line 11\n" in answer.text and "-- line 211" not in answer.text
    (part,) = box.chain.seen.parts()
    assert (part.path, part.start_line, part.end_line) == ("db/long.sql", 11, 210)


def test_a_path_that_is_nearly_right_gets_the_right_one(box):
    assert (
        "indexed files of that name: server/db.py" in run(box, "read", path="db.py", start=1).text
    )


def test_an_exact_search_gives_lines_that_count_as_seen(box):
    answer = run(box, "search", query="create table SHOES", exact=True)

    assert "db/schema.sql:L1| CREATE TABLE shoes (" in answer.text
    assert [(p.path, p.start_line, p.end_line) for p in box.chain.seen.parts()] == [
        ("db/schema.sql", 1, 1)
    ]


def test_a_definition_is_found_and_followed_in_both_directions(box):
    assert (
        "server/shoes.py::remove_shoe  [function]" in run(box, "symbols", name="remove_shoe").text
    )

    sent = run(box, "links", name="deleteShoe", direction="out").text
    assert "certain: sends a request to `DELETE /api/shoes/" in sent
    assert "server/main.py::delete_shoe  server/main.py:L" in sent

    asked = run(box, "links", name="delete_shoe", direction="in").text
    assert "web/src/api.ts::deleteShoe" in asked
    below = run(box, "links", name="delete_shoe", direction="out").text
    assert "certain: calls `shoes.remove_shoe`" in below
    assert "nothing the graph knows" in run(box, "links", name="nightly_job", direction="in").text
    assert "no definition" in run(box, "links", name="nobody", direction="in").text


def test_without_a_graph_the_files_can_still_be_read(tmp_path):
    root = write(tmp_path / "shop", {"a.sql": "SELECT 1;\n"})
    box = toolbox(root, None, "a.sql")

    assert "SELECT 1" in run(box, "read", path="a.sql", start=1).text
    assert "no definition" in run(box, "symbols", name="a").text
    assert "no definition" in run(box, "links", name="a", direction="out").text


# --- writing down ---------------------------------------------------------------------------------


def link(box, path, start, end, previous=None, layer="service", **more):
    given = {"layer": layer, "path": path, "start": start, "end": end, "explanation": "It is so."}
    return box.run("add_link", given | {"previous": previous or 0} | more)


def test_a_link_must_name_lines_that_were_shown(box):
    refused = link(box, "server/shoes.py", 13, 14)
    assert not refused.ok and "the file is not in the context" in refused.text

    run(box, "read", path="server/shoes.py", start=1, end=13)
    assert "not inside one block" in link(box, "server/shoes.py", 13, 14).text
    run(box, "read", path="server/shoes.py", start=14, end=14)
    assert link(box, "server/shoes.py", 13, 14).ok  # what touches is one block
    assert box.chain.refused == 2 and len(box.chain.links) == 1


def test_how_sure_a_connection_is_comes_from_the_graph(box):
    for path in ("web/src/api.ts", "server/main.py", "server/shoes.py", "db/schema.sql"):
        run(box, "read", path=path, start=1)
    line = SHOP["server/main.py"].split("\n").index("def delete_shoe(shoe_id: int):") + 1

    link(box, "web/src/api.ts", 5, 7, layer="request")
    asked = link(box, "server/main.py", line, line + 2, 1, "endpoint")
    called = link(box, "server/shoes.py", 13, 14, 2)
    table = link(box, "db/schema.sql", 1, 3, 3, "data", relation="the table", certainty="certain")

    assert asked.link.certainty == called.link.certainty == "certain"
    assert asked.link.edge.startswith("sends a request to: DELETE /api/shoes/")
    assert called.link.edge == "calls: shoes.remove_shoe"
    # The model cannot say that it is sure: the graph has no edge, so the link was only read.
    assert (table.link.certainty, table.link.edge, table.link.relation) == (
        "read",
        None,
        "the table",
    )
    assert box.chain.links[0].certainty is None


def test_a_step_of_the_server_says_where_it_leads_on_to(box):
    run(box, "read", path="server/main.py", start=1)
    run(box, "read", path="server/shoes.py", start=1)
    line = SHOP["server/main.py"].split("\n").index("def delete_shoe(shoe_id: int):") + 1
    said = link(box, "server/main.py", line, line + 2, layer="endpoint").text

    assert "it leads on to:" in said and "server/shoes.py::check_owner" in said
    assert "server/shoes.py::remove_shoe" in said
    # What was said once is not said again, nor what is a link already.
    below = link(box, "server/shoes.py", 13, 14, 1).text
    assert "server/db.py::run" in below and "shoes.py::" not in below
    assert "leads on" not in link(box, "server/main.py", 1, 3, layer="screen").text


def test_a_link_says_what_it_follows(box):
    run(box, "read", path="db/long.sql", start=1, end=20)
    given = {"layer": "data", "path": "db/long.sql", "start": 1, "end": 1, "explanation": "x"}

    assert "previous is missing" in box.run("add_link", given).text
    assert box.run("add_link", given | {"previous": 0}).link.previous is None


def test_what_a_link_may_not_be(box):
    run(box, "read", path="db/long.sql", start=1, end=200)

    assert link(box, "db/long.sql", 1, 2).ok
    assert "already" in link(box, "db/long.sql", 1, 2).text
    assert "no link 7" in link(box, "db/long.sql", 3, 4, 7).text
    assert "at most" in link(box, "db/long.sql", 1, 200).text
    wrong = link(box, "db/long.sql", 5, 6, explanation="As in [db/long.sql:L300] and so on.")
    assert "in the text" in wrong.text
    assert len(box.chain.links) == 1


def test_a_step_is_missing_only_where_it_was_looked_for(box):
    missing = {"layer": "data", "what": "the table of the carts", "looked_in": []}
    assert (
        "only when it was looked for" in run(box, "finish", summary="So.", missing=[missing]).text
    )
    assert not run(box, "finish", summary="So.", missing=[missing | {"looked_in": [1, 9]}]).ok

    run(box, "search", query="carts table")
    run(box, "symbols", name="Cart")
    done = run(box, "finish", summary="So.", missing=[missing | {"looked_in": [2, 1, 9, "x"]}])

    assert done.finished
    (step,) = box.chain.missing
    assert step.looked == ("definitions of Cart", "search 'carts table'")


def change(box, number, **given):
    return box.run("change_link", {"number": number} | given)


def test_a_correction_is_checked_like_a_new_link(box):
    run(box, "read", path="db/long.sql", start=1, end=20)
    link(box, "db/long.sql", 1, 1)
    link(box, "db/long.sql", 2, 2, 1)
    before = list(box.chain.links)

    assert "nothing to change" in change(box, 1).text
    assert "no link 9" in change(box, 9, explanation="x").text
    assert "follows link 1" in change(box, 1, previous=2).text  # a circle
    assert "follows link 1" in change(box, 1, previous=1).text
    assert "already" in change(box, 1, start=2, end=2).text
    assert "read the lines first" in change(box, 1, start=30, end=31).text
    assert "in the text" in change(box, 1, rules="See [db/long.sql:L300].").text
    assert box.chain.links == before and box.chain.changed == 0

    made = change(box, 2, explanation="Better.", rules="Two at most.", layer="data")
    assert made.ok and (made.changed[0].explanation, made.changed[0].start_line) == ("Better.", 2)
    assert change(box, 2, rules="").changed[0].rules == ""


def test_what_followed_a_withdrawn_link_is_tied_to_the_one_before(box):
    for path in ("web/src/api.ts", "server/main.py", "server/shoes.py", "db/schema.sql"):
        run(box, "read", path=path, start=1)
    line = SHOP["server/main.py"].split("\n").index("def delete_shoe(shoe_id: int):") + 1
    link(box, "web/src/api.ts", 5, 7, layer="request")
    link(box, "db/schema.sql", 1, 1, 1, layer="data")  # no step of the flow
    link(box, "server/main.py", line, line + 2, 2, "endpoint", relation="wrong")
    assert box.chain.links[2].certainty == "read"

    answer = box.run("withdraw_link", {"number": 2})

    assert answer.text == "link 2 withdrawn; what came behind it, link 3, now follows link 1"
    (tied,) = answer.changed
    assert (tied.id, tied.previous, tied.certainty, tied.relation) == (3, 1, "certain", "")
    assert link(box, "db/schema.sql", 1, 1, 3, layer="data").link.id == 4  # no number comes twice
    assert "no link 2" in box.run("withdraw_link", {"number": 2}).text


def test_the_end_names_what_the_graph_leads_on_to_and_nobody_read(box):
    run(box, "read", path="web/src/api.ts", start=1)
    run(box, "read", path="server/main.py", start=1)
    line = SHOP["server/main.py"].split("\n").index("def delete_shoe(shoe_id: int):") + 1
    link(box, "web/src/api.ts", 5, 7, layer="request")
    link(box, "server/main.py", line, line + 2, 1, layer="endpoint")
    shown = run(box, "finish", summary="So.")

    assert not shown.ok and not shown.finished
    assert "link 2 leads on to code that was not read: certain: calls `shoes.remove_shoe`" in (
        shown.text
    )
    # Its code is shown with it, so it can be recorded, and saying that it is no step is informed.
    assert "def remove_shoe" in shown.text and box.chain.seen.holds("server/shoes.py", 13, 14)
    assert link(box, "server/shoes.py", 13, 14, 2).ok
    assert run(box, "finish", summary="So.").finished
    assert not [point for point in box.chain.open if "remove_shoe" in point]
    assert "no link is on the layer screen" in box.chain.open


@pytest.mark.parametrize(
    ("callers", "unread"), [("tests/test_rules.py", ["check"]), ("app/pages.py", [])]
)
def test_a_function_with_many_tests_is_no_helper(tmp_path, callers, unread):
    calls = "".join(f"def test_{n}():\n    check()\n\n\n" for n in range(12))
    files = {
        "app/rules.py": "def check():\n    return 1\n",
        "app/main.py": "from app.rules import check\n\n\ndef save():\n    return check()\n",
        callers: f"from app.rules import check\n\n\n{calls}",
    }
    graph = graph_of(write(tmp_path / "app", files), tmp_path / "graph.sqlite")
    edges = Edges(graph)
    (save,) = edges.at("app/main.py", 4, 5)

    assert [one.text for one in edges.unread(save, asks=False)] == unread
    graph.close()


def test_without_adapters_the_graph_knows_names_only(box):
    graph = box.chain.edges._db
    bare = Toolbox(box._files, graph, lambda _: [], Chain(Seen(), Edges(graph, adapters=False)))

    sent = run(bare, "links", name="deleteShoe", direction="out").text
    assert "sends a request to" not in sent
    assert "remove_shoe" in run(bare, "links", name="delete_shoe", direction="out").text
    assert "uses the data of" not in run(bare, "links", name="remove_shoe", direction="out").text


def test_the_tools_only_look(box):
    assert {tool["name"] for tool in TOOLS} == {*LOOKING, *NOTING, "finish"}
    for tool in TOOLS:
        schema = tool["input_schema"]
        assert set(schema["required"]) <= set(schema["properties"])
        assert schema["additionalProperties"] is False
