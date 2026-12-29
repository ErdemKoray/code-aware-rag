"""The one route that reads files: what it gives, and everything it must refuse (S21)."""

import os

import pytest
from fastapi.testclient import TestClient
from service_helpers import index_it, make_engine, service_env

from coderag.api.app import create_app
from coderag.service.errors import ServiceError
from coderag.service.source import MAX_LINES, open_string


@pytest.fixture
def settings(monkeypatch, tmp_path):
    return service_env(monkeypatch, tmp_path)


@pytest.fixture
def engine(settings):
    opened = make_engine(settings)
    index_it(opened)
    yield opened
    opened.close()


@pytest.fixture
def client(engine):
    return TestClient(create_app(engine))


def get(client, path="app/main.py", start=1, end=3):
    return client.get("/repos/repo/code", params={"path": path, "start": start, "end": end})


def test_the_lines_are_those_of_the_file(client, settings):
    source = (settings.repo_path / "app/main.py").read_text(encoding="utf-8").splitlines()

    body = get(client, start=2, end=4).json()

    assert body["lines"] == source[1:4]
    assert (body["start_line"], body["end_line"], body["line_count"]) == (2, 4, len(source))


def test_a_range_past_the_end_is_cut_and_one_beyond_it_refused(client):
    count = get(client).json()["line_count"]

    assert get(client, start=count, end=count + 50).json()["end_line"] == count
    assert get(client, start=count + 1, end=count + 2).status_code == 422


@pytest.mark.parametrize(("start", "end"), [(0, 3), (3, 2), (-1, 2), (1, MAX_LINES + 1), ("x", 2)])
def test_a_bad_range_is_refused(client, start, end):
    assert get(client, start=start, end=end).status_code == 422


ESCAPES = [
    "../secret.py",
    "../../secret.py",
    "app/../../secret.py",
    "app/../app/main.py",  # inside the repository, but not the path of the index
    "./app/main.py",
    "app//main.py",
    "/app/main.py",
    "app\\main.py",
    "..\\secret.py",
    "%2e%2e/secret.py",
    "..%2fsecret.py",
    "APP/MAIN.PY",
    "app/main.py ",
    "app/main.py\x00.txt",
    "app/main.py::$DATA",
    "app",
    ".",
    "C:/Windows/win.ini",
    "\\\\localhost\\c$\\Windows\\win.ini",
    "/etc/passwd",
    "file:///etc/passwd",
    ".env",
    "notes.py",
]


@pytest.mark.parametrize("path", ESCAPES)
def test_nothing_but_the_exact_path_of_an_indexed_file_is_read(client, settings, path):
    (settings.repo_path.parent / "secret.py").write_text("TOKEN = 'secret'\n")
    (settings.repo_path / ".env").write_text("TOKEN=secret\n")
    (settings.repo_path / "notes.py").write_text("TOKEN = 'secret'\n")  # added after the index

    response = get(client, path)

    assert response.status_code == 404 and response.json()["code"] == "not_found"
    assert "secret" not in response.text and str(settings.repo_path) not in response.text


def test_the_absolute_path_of_an_indexed_file_is_not_a_way_in(client, settings):
    assert get(client, str(settings.repo_path / "app/main.py")).status_code == 404


def test_an_indexed_path_that_became_a_link_out_of_the_repository_is_refused(client, settings):
    target = settings.repo_path.parent / "secret.py"
    target.write_text("TOKEN = 'secret'\n")
    file = settings.repo_path / "app/main.py"
    file.unlink()
    try:
        os.symlink(target, file)
    except OSError:
        pytest.skip("this account may not make symbolic links")

    response = get(client)

    assert response.status_code == 404 and "secret" not in response.text


def test_a_file_that_changed_since_it_was_indexed_is_refused(client, settings):
    file = settings.repo_path / "app/main.py"
    file.write_bytes(b"# one more line\n" + file.read_bytes())

    response = get(client)

    assert response.status_code == 409 and response.json()["code"] == "index_mismatch"


def test_a_deleted_file_is_not_found(client, settings):
    (settings.repo_path / "app/main.py").unlink()

    assert get(client).status_code == 404


def test_the_list_of_files_follows_the_index(engine, settings):
    assert engine.code("app/main.py", 1, 1).lines
    (settings.repo_path / "app/new.py").write_text("X = 1\n")
    with pytest.raises(ServiceError):
        engine.code("app/new.py", 1, 1)

    index_it(engine)

    assert engine.code("app/new.py", 1, 1).lines == ["X = 1"]


def test_code_can_be_opened_while_an_index_job_runs(engine):
    engine.code("app/main.py", 1, 1)
    engine._indexing = True
    try:
        assert engine.code("app/main.py", 1, 1).lines
    finally:
        engine._indexing = False


def test_without_an_index_there_is_nothing_to_read(settings):
    empty = make_engine(settings)
    try:
        response = get(TestClient(create_app(empty)))
    finally:
        empty.close()

    assert response.status_code == 409 and response.json()["code"] == "no_graph"


SOURCE = '''def a():
    """One.

    Two."""
    return f"""
    {a}
    """


X = 1
'''


@pytest.mark.parametrize(
    ("line", "quotes"),
    [(1, None), (2, None), (3, '"""'), (4, '"""'), (5, None), (6, '"""'), (7, '"""'), (10, None)],
)
def test_a_line_inside_a_long_string_is_known(line, quotes):
    assert open_string(SOURCE, line) == quotes


def test_a_file_that_is_not_python_has_no_strings():
    assert open_string("a = (\n'''\n", 3) is None
    assert open_string("  x\n y\n", 2) is None
