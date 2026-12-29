"""One repository never shows up in another (S23): search, graph expansion, symbols, code lines,
documentation, answers and caches.

The repositories are built to be confused: the same file paths and symbol names, told apart only
by a word in their text; and one is an exact copy of another, so that even the context of a
question is the same."""

import pytest
from fastapi.testclient import TestClient
from service_helpers import make_engine, service_env

from coderag.api.app import create_app
from coderag.generate.fake import FakeGenerator
from coderag.repos import Registry, new_repo
from coderag.repos.remove import remove_repo

FILES = {
    "app/main.py": (
        "from app.helpers import tidy\n\n\n"
        "def read_items(q):\n"
        '    """The items of the {word} shop."""\n'
        "    return tidy(q)\n"
    ),
    "app/helpers.py": 'def tidy(value):\n    return "{word}:" + value\n',
    "README.md": "# Shop\n\n## Install\n\nRun `pip install {word}-shop`.\n",
}
WORDS = {"repo": "zebra", "other": "walrus", "twin": "zebra"}
QUESTION = "what does read_items return?"


@pytest.fixture
def settings(monkeypatch, tmp_path):
    made = service_env(monkeypatch, tmp_path)  # its repository is `tmp_path / "repo"`
    for name, word in WORDS.items():
        root = tmp_path / name
        if name == "repo":
            for path in (root / "app" / "main.py", root / "tests" / "test_main.py"):
                path.unlink()
        for file, text in FILES.items():
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            (root / file).write_text(text.format(word=word), encoding="utf-8", newline="\n")
    return made


@pytest.fixture
def generator():
    return FakeGenerator()


@pytest.fixture
def engine(settings, generator, tmp_path):
    made = make_engine(settings, generator)
    registry = Registry.from_settings(settings)
    for name in ("other", "twin"):
        registry.add(new_repo(settings, name, tmp_path / name))
    for name in WORDS:
        job = made.jobs.wait(made.start_index(repo=name).id, timeout=60)
        assert job is not None and job.state == "succeeded", job
    yield made
    made.close()


@pytest.fixture
def client(engine):
    return TestClient(create_app(engine))


def foreign(name: str) -> str:
    """The word that must not turn up in an answer about this repository."""
    return "walrus" if WORDS[name] == "zebra" else "zebra"


@pytest.mark.parametrize("name", ["repo", "other"])
@pytest.mark.parametrize("mode", ["hybrid", "dense", "sparse"])
@pytest.mark.parametrize("sources", ["code", "docs", "all"])
def test_a_search_finds_only_its_own_repository(client, name, mode, sources):
    body = {
        "query": f"read_items tidy install {foreign(name)}",  # asks for the other's word
        "mode": mode,
        "sources": sources,
        "limit": 50,
        "include_text": True,
    }

    hits = client.post(f"/repos/{name}/search", json=body).json()["hits"]

    assert hits
    assert not any(foreign(name) in hit["text"] for hit in hits)


@pytest.mark.parametrize("name", ["repo", "other"])
def test_a_context_and_what_the_graph_adds_to_it_are_its_own(client, name):
    body = {"query": QUESTION, "sources": "all", "seeds": 1}

    made = client.post(f"/repos/{name}/context", json=body).json()

    assert "app/helpers.py" in made["files"]  # the graph, or the search, reached the callee
    assert WORDS[name] in made["text"] and foreign(name) not in made["text"]


@pytest.mark.parametrize("name", ["repo", "other"])
def test_symbols_and_code_lines_are_its_own(client, name):
    symbols = client.get(f"/repos/{name}/symbols/read_items").json()
    lines = client.get(
        f"/repos/{name}/code", params={"path": "app/main.py", "start": 1, "end": 6}
    ).json()

    assert len(symbols["matches"]) == 1
    assert WORDS[name] in symbols["matches"][0]["symbol"]["docstring"]
    assert any(WORDS[name] in line for line in lines["lines"])
    assert not any(foreign(name) in line for line in lines["lines"])


def ask(client, name: str) -> None:
    response = client.post(f"/repos/{name}/query", json={"question": QUESTION})
    assert response.status_code == 200 and "event: done" in response.text, response.text


def test_an_answer_is_made_from_and_kept_for_its_own_repository(client, engine, generator):
    ask(client, "repo")
    ask(client, "other")
    first, second = (request.context for request in generator.requests)
    assert "zebra" in first and "walrus" not in first
    assert "walrus" in second and "zebra" not in second

    ask(client, "twin")  # an exact copy of `repo`: the same context, but not the same repository
    assert len(generator.requests) == 3 and generator.requests[2].context == first

    for name in WORDS:  # each finds its own answer again
        ask(client, name)
    assert len(generator.requests) == 3
    caches = {engine.settings_of(name).answer_cache_path.resolve() for name in WORDS}
    assert len(caches) == len(WORDS) and all(path.is_file() for path in caches)


def test_events_are_counted_under_the_repository(client, engine):
    client.post("/repos/other/search", json={"query": "read_items"})

    registry = Registry.from_settings(engine.settings)

    assert registry.delete("other") == 1  # the one search; indexing records none


def test_removing_a_repository_leaves_the_others_as_they_were(client, engine, generator):
    for name in WORDS:
        ask(client, name)
    kept = engine.settings_of("repo").answer_cache_path
    gone = engine.settings_of("twin")

    remove_repo(engine.settings, "twin", engine._client)

    assert not gone.answer_cache_path.exists() and not gone.graph_db_path.exists()
    assert kept.is_file()
    assert client.get("/repos/twin").status_code == 404
    assert client.post("/repos/twin/search", json={"query": "x"}).status_code == 404
    ask(client, "repo")
    assert len(generator.requests) == 3  # still cached
