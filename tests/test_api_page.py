"""The page and its files, as the service hands them out (S21)."""

import mimetypes
import re

import pytest
from fastapi.testclient import TestClient
from service_helpers import make_engine, service_env

from coderag.api.app import create_app
from coderag.api.page import MEDIA_TYPES, WEB

FILES = sorted(p.relative_to(WEB).as_posix() for p in WEB.rglob("*") if p.is_file())
TEXTS = [name for name in FILES if name.endswith((".html", ".css", ".js", ".svg"))]


@pytest.fixture
def client(monkeypatch, tmp_path):
    """A service without an index: the page must come up all the same."""
    engine = make_engine(service_env(monkeypatch, tmp_path))
    yield TestClient(create_app(engine))
    engine.close()


def test_the_page_is_at_the_root_and_the_api_docs_stay_where_they_were(client):
    page = client.get("/")

    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "<title>Code-Aware RAG" in page.text
    assert client.get("/docs").status_code == 200
    assert "/" not in client.get("/openapi.json").json()["paths"]


def test_the_page_may_load_from_this_service_only(client):
    for path in ("/", "/static/js/app.js"):
        policy = client.get(path).headers["content-security-policy"]
        assert "default-src 'none'" in policy and "script-src 'self';" in policy
        assert "unsafe" not in policy and "http" not in policy


@pytest.mark.parametrize("name", FILES)
def test_every_file_has_the_type_a_browser_needs(client, name, monkeypatch):
    # what a Windows registry can say
    monkeypatch.setattr(mimetypes, "guess_type", lambda *_args, **_kwargs: ("text/plain", None))

    response = client.get(f"/static/{name}")

    assert response.status_code == 200 and response.headers["x-content-type-options"] == "nosniff"
    suffix = name[name.rindex(".") :]
    if suffix in MEDIA_TYPES:
        assert response.headers["content-type"] == MEDIA_TYPES[suffix]


def test_an_unchanged_file_is_not_sent_again(client):
    first = client.get("/static/style.css")
    again = client.get("/static/style.css", headers={"If-None-Match": first.headers["etag"]})

    assert again.status_code == 304 and not again.content


@pytest.mark.parametrize(
    "path", ["../app.py", "..%2fapp.py", "%2e%2e/app.py", "js/../../app.py", "..\\app.py", "js", ""]
)
def test_nothing_outside_the_folder_is_served(client, path):
    assert client.get(f"/static/{path}").status_code == 404


@pytest.mark.parametrize("name", TEXTS)
def test_what_a_file_refers_to_is_there_and_is_ours(name):
    text = (WEB / name).read_text(encoding="utf-8")
    local = re.findall(r"""(?:src|href)="/static/([^"]+)\"""", text)
    if name.endswith(".css"):
        local += re.findall(r"url\(([^)]+)\)", text)
    if name.endswith(".js"):
        local += [f"js/{found}" for found in re.findall(r'from "\./([^"]+)"', text)]
        assert "innerHTML" not in text  # an answer is text, never markup

    assert all((WEB / target).is_file() for target in local), local
    if name.endswith((".html", ".svg")):
        assert "style=" not in text and not re.search(r"<script(?! type=\"module\" src=\"/)", text)


def test_the_page_asks_about_a_repository_and_never_without_one():
    asked = {
        found
        for name in FILES
        if name.endswith(".js")
        for found in re.findall(
            r"""fetch\(\s*([^,)]+(?:\([^)]*\))?)""", (WEB / name).read_text("utf-8")
        )
    }

    assert asked and all(
        found.startswith("endpoint(") or found in ('"/health"', '"/repos"') for found in asked
    ), asked


def test_each_font_comes_with_its_licence():
    licences = " ".join(p.read_text(encoding="utf-8") for p in (WEB / "fonts").glob("LICENSE*"))

    assert "STIX" in licences and "Eigil Nikolajsen" in licences
    assert licences.count("SIL Open Font License, Version 1.1") >= 2
