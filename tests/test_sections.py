"""The readers of files that are not code: where they cut, what they call a section, and that no
line is lost, whatever the file looks like."""

import pytest
from adapter_contract import OPTIONS, AdapterContract
from fake_secrets import FILES
from polyglot import ROOT

from coderag.adapters.contract import LanguageAdapter, ReadOptions
from coderag.adapters.sections.adapter import SECTIONS
from coderag.adapters.sections.cuts import SMALL
from coderag.chunking.model import Chunk, ChunkKind


def reader(path: str) -> LanguageAdapter:
    return next(adapter for adapter in SECTIONS if adapter.claims(path))


def read(path: str, text: str, limit: int = 4_000) -> tuple[Chunk, ...]:
    return reader(path).read(text.encode(), path, ReadOptions(limit)).chunks


def shown(chunks: tuple[Chunk, ...]) -> list[tuple[str | None, int, int]]:
    return [(chunk.qualname, chunk.start_line, chunk.end_line) for chunk in chunks]


def check_whole(text: str, chunks: tuple[Chunk, ...], limit: int) -> None:
    """Every line that is not blank is in exactly one chunk, as it stands in the file."""
    lines = text.split("\n")
    held = [n for chunk in chunks for n in range(chunk.start_line, chunk.end_line + 1)]
    assert len(held) == len(set(held)), "a line is in two chunks"
    assert {n for n, line in enumerate(lines, 1) if line.strip()} <= set(held), "a line is lost"
    for chunk in chunks:
        assert chunk.kind is ChunkKind.SECTION
        assert chunk.text == "\n".join(lines[chunk.start_line - 1 : chunk.end_line])
        assert chunk.size_bytes <= limit or chunk.start_line == chunk.end_line


@pytest.mark.parametrize("limit", [40, 200, 4_000])
def test_no_line_is_lost(limit: int) -> None:
    files = {p.relative_to(ROOT).as_posix(): p.read_text("utf-8") for p in ROOT.rglob("*.*")}
    for path, text in (files | FILES).items():
        check_whole(text, read(path, text, limit), limit)


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("a/values.YAML", "yaml-sections"),
        ("tsconfig.json", "json-sections"),
        ("db/init.sql", "sql-statements"),
        ("Dockerfile.dev", "dockerfile-stages"),
        ("api.dockerfile", "dockerfile-stages"),
        ("Makefile", "text-blocks"),
        ("main.kt", "text-blocks"),
        ("LICENSE", "text-blocks"),
    ],
)
def test_who_reads_what(path: str, name: str) -> None:
    assert reader(path).name == name


BIG = "x" * SMALL


def test_yaml_is_cut_at_its_top_keys() -> None:
    text = f"# About\nname: shop\nversion: 1\n\n# The services\nservices:\n  api: {BIG}\nlast: 1\n"
    assert shown(read("compose.yaml", text)) == [
        ("name, version", 1, 3),
        ("services", 5, 7),
        ("last", 8, 8),
    ]


def test_a_section_that_is_too_large_is_cut_one_level_down() -> None:
    services = "".join(f"  s{n}:\n    image: {BIG}\n" for n in range(3))
    text = f"name: shop\nservices:\n{services}"
    assert [chunk.qualname for chunk in read("compose.yaml", text, 1_000)] == [
        "name",
        "services.s0",
        "services.s1",
        "services.s2",
    ]


def test_kubernetes_documents_have_the_name_of_what_they_describe() -> None:
    text = (ROOT / "deploy/api.yaml").read_text("utf-8")
    assert shown(read("api.yaml", text)) == [("Service/api", 1, 7), ("Deployment/api", 8, 14)]


@pytest.mark.parametrize(
    "text",
    [
        "{{- if .Values.on }}\nkind: Service\n{{- end }}\n  bad: [\n",  # a Helm template
        "# only\n# comments\n",
        "just a sentence\n",
        "---\n---\na: 1\n",
        "- a\n- b\n",
    ],
)
def test_any_yaml_is_read(text: str) -> None:
    check_whole(text, read("a.yaml", text), 4_000)
    assert read("a.yaml", text)


def test_json_is_cut_at_its_keys() -> None:
    text = f'{{\n  "name": "shop",\n  "private": true,\n  "scripts": {{\n    "a": "{BIG}"\n  }}\n}}'
    assert shown(read("package.json", text)) == [("name, private", 1, 3), ("scripts", 4, 7)]


@pytest.mark.parametrize("text", ["{", "[1, 2]", "// c\n{}", '{"a": 1}\n{"b": 2}\n', "null", '"x"'])
def test_any_json_is_read(text: str) -> None:
    check_whole(text, read("a.json", text), 4_000)


def test_sql_is_cut_at_its_statements() -> None:
    text = (ROOT / "db/schema.sql").read_text("utf-8")
    assert shown(read("schema.sql", text)) == [
        ("CREATE TABLE customers", 1, 5),
        ("CREATE TABLE orders", 7, 11),
        ("CREATE FUNCTION touch", 13, 18),
        ("CREATE INDEX orders_by_customer", 20, 20),
    ]


def test_a_semicolon_does_not_always_end_a_statement() -> None:
    text = """-- a; b
CREATE TABLE a (
  x TEXT DEFAULT 'it''s; here', /* ; */ "odd;name" INT
);
CREATE TRIGGER t AFTER INSERT ON a
BEGIN
  UPDATE a SET x = CASE WHEN x = '' THEN 1 ELSE 2 END;
  DELETE FROM a;
END;
CREATE OR REPLACE PROCEDURE p() AS $body$
BEGIN
  IF true THEN x := 1; END IF;
END;
$body$;
DELIMITER //
CREATE PROCEDURE q()
BEGIN
  SELECT 1;
END//
DELIMITER ;
INSERT INTO a VALUES (1);
INSERT INTO a VALUES (2);
CREATE VIEW v AS
SELECT 1
GO
ALTER TABLE a
ADD y INT
"""
    assert [chunk.qualname for chunk in read("a.sql", text)] == [
        "CREATE TABLE a",
        "CREATE TRIGGER t",
        "CREATE PROCEDURE p",
        "CREATE PROCEDURE q",
        "INSERT INTO a",
        "CREATE VIEW v",
        "ALTER TABLE a",
    ]
    check_whole(text, read("a.sql", text), 4_000)


@pytest.mark.parametrize("text", ["", "\n\n", "-- nothing\n", "SELECT 'open", "$$", ";;", "BEGIN;"])
def test_any_sql_is_read(text: str) -> None:
    check_whole(text, read("a.sql", text), 4_000)


def test_a_dockerfile_is_cut_at_its_stages() -> None:
    text = """ARG NODE=22
FROM --platform=linux/amd64 node:${NODE} AS build
RUN echo \\
  # not the end
FROM nowhere

# What is served
FROM nginx:1.27
COPY --from=build /app /srv
"""
    assert shown(read("Dockerfile", text)) == [("build", 1, 5), ("nginx:1.27", 7, 9)]


def test_text_has_no_names() -> None:
    chunks = read("notes.txt", "one\n\ntwo\n")
    assert shown(chunks) == [(None, 1, 3)]


def test_windows_line_ends_and_bytes_that_are_no_text() -> None:
    for path in ("a.yaml", "a.json", "a.sql", "Dockerfile", "a.txt"):
        for source in (b"a: 1\r\nb: 2\r\n", b"\xff\xfea\n", b"\xef\xbb\xbfFROM x\n", b""):
            found = reader(path).read(source, path, OPTIONS)
            assert all("\r" not in chunk.text for chunk in found.chunks)


class SectionContract(AdapterContract):
    edit = None
    reader_name: str

    def adapter(self) -> LanguageAdapter:
        return next(adapter for adapter in SECTIONS if adapter.name == self.reader_name)

    @property
    def files(self) -> dict[str, str]:
        every = {p.relative_to(ROOT).as_posix(): p.read_text("utf-8") for p in ROOT.rglob("*.*")}
        return {path: text for path, text in every.items() if reader(path) is self.adapter()}

    def test_the_sample_has_a_unit_that_is_cut(self) -> None:
        # The samples are written to be read, so they are cut with a smaller limit.
        read = [self.adapter().read(t.encode(), p, ReadOptions(30)) for p, t in self.files.items()]
        assert any(chunk.part_count > 1 for reading in read for chunk in reading.chunks)


class TestYaml(SectionContract):
    reader_name = "yaml-sections"


class TestJson(SectionContract):
    reader_name = "json-sections"


class TestSql(SectionContract):
    reader_name = "sql-statements"


class TestText(SectionContract):
    reader_name = "text-blocks"
