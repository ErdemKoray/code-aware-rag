"""The basic readers of the eight languages (S26): what they find in the polyglot repository against
lists written by hand, whole definitions, and the contract of adapters."""

from dataclasses import fields

import pytest
from adapter_contract import OPTIONS, AdapterContract
from polyglot import BASES, CALLS, DEFINITIONS, ON_OBJECTS, ROOT

from coderag.adapters.basic.adapter import BASIC, BasicAdapter
from coderag.adapters.basic.chunks import _CLOSERS
from coderag.adapters.basic.languages import SPECS, grammar_of
from coderag.adapters.contract import FileReading, Links, Project, ReadOptions
from coderag.chunking.model import ChunkKind
from coderag.eval.boundaries import check_file, main
from coderag.scan import is_test_path

BY_LANGUAGE = {adapter.language: adapter for adapter in BASIC}


def adapter_of(path: str) -> BasicAdapter:
    [found] = [adapter for adapter in BASIC if adapter.claims(path)]
    return found


def read(path: str, source: bytes | None = None, limit: int = 4_000) -> FileReading:
    source = (ROOT / path).read_bytes() if source is None else source
    return adapter_of(path).read(source, path, ReadOptions(limit))


def link(*readings: FileReading) -> Links:
    return adapter_of(readings[0].path).link(Project(readings))


def edges(readings: list[FileReading], kind: str) -> set[tuple[str, str]]:
    names = {s.id: s.qualname for reading in readings for s in reading.symbols}
    return {
        (names[r.owner], names[r.ref.target])
        for r in link(*readings).references
        if r.kind == kind and r.ref.target is not None
    }


def test_there_are_eight_languages_without_python() -> None:
    assert len(BASIC) == 8 and "python" not in BY_LANGUAGE
    assert {adapter_of(path).language for path in DEFINITIONS} == set(BY_LANGUAGE)


@pytest.mark.parametrize("index", range(len(SPECS)), ids=[spec.language for spec in SPECS])
def test_the_grammar_has_every_name_of_the_table(index: int) -> None:
    spec = SPECS[index]
    used = [getattr(spec, f.name) for f in fields(spec) if f.name in ("functions", "around")]
    used += [spec.types.keys(), spec.comments, spec.attributes, spec.named]
    names = {name for group in used for name in group}
    languages = [grammar_of(index, function).language for function in set(spec.suffixes.values())]
    known = {
        language.node_kind_for_id(number)
        for language in languages
        for number in range(language.node_kind_count)
    }
    assert names <= known


@pytest.mark.parametrize("path", DEFINITIONS)
def test_the_definitions_are_those_written_by_hand(path: str) -> None:
    reading = read(path)
    found = {(s.kind.value, s.qualname, s.start_line, s.end_line) for s in reading.symbols[1:]}
    assert found == DEFINITIONS[path]
    assert not reading.has_error


@pytest.mark.parametrize("limit", [4_000, 120])
@pytest.mark.parametrize("path", DEFINITIONS)
def test_every_chunk_is_a_whole_definition_that_parses_alone(path: str, limit: int) -> None:
    outcome = check_file(adapter_of(path), (ROOT / path).read_bytes(), path, limit)
    assert outcome.problems == []
    assert outcome.counts["definitions"] == len(DEFINITIONS[path])


def test_the_check_sees_a_chunk_that_is_cut_wrong(monkeypatch, tmp_path) -> None:
    good = BasicAdapter.read

    def one_line_short(self, source, path, options):
        reading = good(self, source, path, options)
        first = next(c for c in reading.chunks if c.kind is ChunkKind.FUNCTION)
        text = first.text.rpartition("\n")[0]
        object.__setattr__(first, "end_line", first.end_line - 1)
        object.__setattr__(first, "text", text)
        return reading

    (tmp_path / "a.go").write_text("package a\n\nfunc f() {\n\tg()\n}\n", encoding="utf-8")
    assert main([str(tmp_path)]) == 0
    monkeypatch.setattr(BasicAdapter, "read", one_line_short)
    outcome = check_file(BY_LANGUAGE["go"], (tmp_path / "a.go").read_bytes(), "a.go", 4_000)
    assert outcome.counts["aligned"] == outcome.counts["parses"] == 0
    assert main([str(tmp_path)]) == 1


def test_calls_and_bases_lead_where_they_should() -> None:
    calls, bases = set(), set()
    for adapter in BASIC:
        readings = [read(path) for path in DEFINITIONS if adapter.claims(path)]
        calls |= edges(readings, "call")
        bases |= edges(readings, "base")
    assert calls == CALLS - ON_OBJECTS
    assert bases == BASES


def test_a_name_with_several_definitions_stays_open() -> None:
    one = read("a.go", b"package a\nfunc Run() {}\nfunc Only() {}\n")
    two = read("b.go", b"package b\nfunc Run() {}\n")
    use = read("c.go", b"package c\nfunc main() { Run(); Only(); b.Only() }\n")
    found = {r.text: r.ref for r in link(one, two, use).references}
    assert found["Run"].resolution == "unknown" and found["Run"].target is None
    assert found["Only"].target == "a.go::Only"


def test_the_definition_of_the_same_file_comes_first() -> None:
    here = read("a.ts", b"function run() {}\nfunction go() { run(); }\n")
    there = read("b.ts", b"export function run() {}\n")
    assert [r.ref.target for r in link(here, there).references] == ["a.ts::run"]


def test_a_method_on_an_object_stays_open_even_with_a_unique_name() -> None:
    there = read("log.go", b"package a\ntype Log struct{}\nfunc (l *Log) Errorf() {}\n")
    here = read("b.go", b"package a\nfunc main() { fmt.Errorf(); logs[0].Errorf() }\n")
    calls = [r.ref for r in link(here, there).references if r.kind == "call"]
    assert [(ref.resolution, ref.target) for ref in calls] == [
        ("instance", None),
        ("chained", None),
    ]


def test_the_receiver_of_a_go_method_is_its_own_type() -> None:
    source = b"""package a
type A struct{}
func (a *A) Run() { a.stop(); b.stop() }
func (a *A) stop() {}
type B struct{}
func (b B) stop() {}
"""
    found = {r.text: r.ref.target for r in link(read("a.go", source)).references}
    assert found == {"a.stop": "a.go::A.stop", "b.stop": None}


def test_a_parameter_is_not_a_function_of_another_file() -> None:
    there = read("b.ts", b"export function done() {}\n")
    here = read("a.ts", b"function go(done: () => void) { done(); }\n")
    [call] = link(here, there).references
    assert (call.ref.resolution, call.ref.target) == ("local", None)


def test_names_of_functions_that_have_none_of_their_own() -> None:
    source = b"""exports.first = function () {};
module.exports = () => {};
export default class {}
const Card = memo(() => null);
const list = items.map((x) => x);
var a = 1, b = function () {};
"""
    names = [s.qualname for s in read("a.js", source).symbols[1:]]
    assert names == ["first", "default", "default", "Card"]


def test_a_go_group_and_methods_of_generic_types() -> None:
    source = b"package a\n\ntype (\n\tA struct{}\n\tB int\n)\n\nfunc (a *A[T]) M() {}\n"
    found = [(s.qualname, s.start_line) for s in read("a.go", source).symbols[1:]]
    assert found == [("A", 4), ("B", 5), ("A.M", 8)]


def test_signature_comment_and_attributes_of_a_definition() -> None:
    [chunk] = [c for c in read("pricing/src/lib.rs").chunks if c.qualname == "Price.discounted"]
    assert chunk.signature == "pub fn discounted(&self, discount: &Discount) -> Price"
    assert (chunk.docstring, chunk.decorators) == ("Applies a discount.", ("inline",))
    assert chunk.calls == ("Price.new", "apply")
    assert chunk.context.split("\n") == ["pricing/src/lib.rs", "Price.discounted", "impl Price"]


def test_a_large_function_is_cut_between_statements() -> None:
    body = "".join(f"  step{n}({{\n    value: {n},\n  }});\n" for n in range(40))
    source = f"describe('a', () => {{\n{body}}});\n\nfunction big() {{\n{body}}}\n".encode()
    chunks = read("a.js", source, 400).chunks
    assert all(c.size_bytes <= 400 for c in chunks) and len(chunks) >= 7
    for chunk in chunks:  # no call is torn apart
        assert chunk.text.count("({") <= chunk.text.count("})") + 1


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("web/src/api.test.ts", True), ("web/__tests__/api.tsx", True), ("web/src/api.ts", False),
        ("gateway/main_test.go", True), ("src/InvoiceTest.java", True), ("src/Latest.java", False),
        ("Shop.Tests/Helper.cs", True), ("Shop/OrderTests.cs", True), ("spec/a_spec.rb", True),
        ("src/contest.php", False), ("test/a.go", True), ("a/main_test.py", True),
        ("a/thing.test.py", False),
    ],
)  # fmt: skip
def test_the_tests_of_every_language_are_known(path: str, expected: bool) -> None:
    assert is_test_path(path) is expected


class BasicContract(AdapterContract):
    language: str

    def __init_subclass__(cls) -> None:
        cls.make = staticmethod(lambda: BY_LANGUAGE[cls.language])
        chosen = [path for path in DEFINITIONS if BY_LANGUAGE[cls.language].claims(path)]
        cls.files = {path: (ROOT / path).read_text("utf-8") for path in chosen}

    def left_out(self, source: str) -> set[int]:
        """Lines with nothing but closing brackets, when they are all there is between chunks."""
        rows = enumerate(source.split("\n"), start=1)
        return {n for n, line in rows if line.strip() and _CLOSERS.fullmatch(line.encode())}

    def test_the_sample_has_a_unit_that_is_cut(self) -> None:
        # The samples are written to be read, so they are cut with a smaller limit.
        read = [self.adapter().read(t.encode(), p, ReadOptions(60)) for p, t in self.files.items()]
        assert any(chunk.part_count > 1 for reading in read for chunk in reading.chunks)

    def test_ids_do_not_change_when_lines_move(self) -> None:
        for path, text in self.files.items():
            # below the first line, which PHP needs where it is
            first, _, rest = text.partition("\n")
            before = self.adapter().read(text.encode(), path, OPTIONS)
            after = self.adapter().read(f"{first}\n\n\n\n{rest}".encode(), path, OPTIONS)
            assert [s.id for s in before.symbols] == [s.id for s in after.symbols]
            assert [r.owner for r in before.references] == [r.owner for r in after.references]
            assert {c.id for c in before.chunks if c.qualname} == {
                c.id for c in after.chunks if c.qualname
            }


class TestTypeScript(BasicContract):
    language = "typescript"
    edit = ("web/src/api.ts", "export function other() {}\n")


class TestJavaScript(BasicContract):
    language = "javascript"
    edit = None

    def test_linking_after_a_change_equals_linking_from_nothing(self) -> None:
        assert self.linked() == self.linked(self.read_all())  # one file: nothing is elsewhere


class TestCSharp(BasicContract):
    language = "csharp"
    edit = ("api/Services/OrderService.cs", "class ControllerBase {}\n")


class TestJava(BasicContract):
    language = "java"
    edit = ("billing/src/main/java/shop/Taxes.java", "class Other {}\n")


class TestGo(TestJavaScript):
    language = "go"


class TestRust(TestJavaScript):
    language = "rust"


class TestPhp(TestJavaScript):
    language = "php"


class TestRuby(TestJavaScript):
    language = "ruby"
