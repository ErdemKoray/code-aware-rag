"""The tests every adapter must pass (docs/adapters.md): inherit `AdapterContract` and give it an
adapter and a small sample project that shows everything the adapter declares.

    class TestCSharp(AdapterContract):
        make = CSharpAdapter
        files = {"Program.cs": "...", ...}
"""

import re
from collections.abc import Callable, Mapping, Sequence

from coderag.adapters.contract import (
    FileReading,
    LanguageAdapter,
    Links,
    Project,
    ReadOptions,
    capabilities,
    check_adapter,
)
from coderag.adapters.records import MODULE, RESOLUTIONS, Fact, Location

MAX_BYTES = 400  # small, so that the samples have units that are cut
OPTIONS = ReadOptions(MAX_BYTES)
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_FACT_ID = re.compile(r"[a-z_]+:[0-9a-f]{16}(-\d+)?")
BROKEN = (
    b"",
    b"\n",
    b"\n \n\t\n",
    b"x",
    b"((( [[[ {{{ \"\"\" ''' ``` <!-- /*",
    b"\xff\xfe\x00\x80 not utf-8 \xe2\x82\n\xc3",
    b"\x00\x00\x00",
    b"def class function => {\n\tpublic @\n",
)


class AdapterContract:
    make: Callable[[], LanguageAdapter]  # the class of the adapter, or what builds one
    files: Mapping[str, str]  # the sample project: path -> source
    # An edit of one file that changes what another file's names lead to; None when the adapter
    # links nothing.
    edit: tuple[str, str] | None = None
    # Whether the adapter gives facts that follow from several files. Then the sample shows one
    # whose chain is resolved and one whose end is not.
    derives = False

    # --- what the tests start from ---------------------------------------------------------------

    def adapter(self) -> LanguageAdapter:
        return type(self).make()

    def left_out(self, source: str) -> set[int]:
        """Lines with content that belong to no chunk on purpose, such as a front matter."""
        return set()

    def read_all(self, files: Mapping[str, str] | None = None) -> list[FileReading]:
        adapter = self.adapter()
        chosen = self.files if files is None else files
        return [adapter.read(text.encode(), path, OPTIONS) for path, text in chosen.items()]

    def linked(self, readings: Sequence[FileReading] | None = None) -> Links:
        return self.adapter().link(Project(self.read_all() if readings is None else readings))

    # --- the declaration -------------------------------------------------------------------------

    def test_it_declares_itself(self) -> None:
        adapter = self.adapter()
        check_adapter(adapter)
        for part in (adapter, *adapter.extractors):
            assert _NAME.fullmatch(part.name) and part.version >= 1
        assert adapter.language
        assert all(extractor.capabilities for extractor in adapter.extractors)

    def test_it_claims_its_files_and_no_secrets(self) -> None:
        adapter = self.adapter()
        assert all(adapter.claims(path) for path in self.files)
        assert not adapter.claims(".env") and not adapter.claims("config/.env.local")

    # --- chunks ----------------------------------------------------------------------------------

    def check_chunks(self, source: bytes, reading: FileReading, *, whole: bool = True) -> None:
        text = source.decode("utf-8", errors="replace")
        lines = [line.rstrip("\r") for line in text.split("\n")]
        seen: dict[int, str] = {}
        for chunk in reading.chunks:
            assert chunk.path == reading.path
            shown = [line.rstrip("\r") for line in chunk.text.split("\n")]
            assert shown == lines[chunk.start_line - 1 : chunk.end_line]
            assert chunk.size_bytes <= MAX_BYTES or chunk.start_line == chunk.end_line
            for number in range(chunk.start_line, chunk.end_line + 1):
                assert number not in seen, f"line {number} is in two chunks"
                seen[number] = chunk.id
        ids = [chunk.id for chunk in reading.chunks]
        assert len(set(ids)) == len(ids)
        if whole:
            wanted = {n for n, line in enumerate(lines, start=1) if line.strip()}
            assert wanted - self.left_out(text) <= seen.keys()

    def test_chunks_are_the_lines_they_name_and_leave_none_out(self) -> None:
        for (path, text), reading in zip(self.files.items(), self.read_all(), strict=True):
            assert (reading.path, reading.adapter) == (path, self.adapter().name)
            self.check_chunks(text.encode(), reading)

    def test_the_sample_has_a_unit_that_is_cut(self) -> None:
        assert any(chunk.part_count > 1 for r in self.read_all() for chunk in r.chunks)

    # --- reading ---------------------------------------------------------------------------------

    def test_reading_twice_gives_equal_readings(self) -> None:
        assert self.read_all() == self.read_all()

    def test_no_content_makes_reading_or_linking_fail(self) -> None:
        adapter = self.adapter()
        sources = [*BROKEN]
        for text in self.files.values():
            data = text.encode()
            sources += [data[: len(data) // 2], data.rstrip(b"\n"), data.replace(b"\n", b"\r\n")]
        path = next(iter(self.files))
        for source in sources:
            reading = adapter.read(source, path, OPTIONS)
            self.check_chunks(source, reading, whole=False)
            assert adapter.link(Project([reading])) == self.adapter().link(Project([reading]))
        assert adapter.link(Project([])) == Links()

    def test_ids_do_not_change_when_lines_move(self) -> None:
        still = {path: text for path, text in self.files.items() if not self.left_out(text)}
        moved = {path: "\n\n\n" + text for path, text in still.items()}
        assert still
        for before, after in zip(self.read_all(still), self.read_all(moved), strict=True):
            assert [c.id for c in before.chunks] == [c.id for c in after.chunks]
            assert [s.id for s in before.symbols] == [s.id for s in after.symbols]
            assert [f.id for f in before.facts] == [f.id for f in after.facts]
            assert [r.owner for r in before.references] == [r.owner for r in after.references]

    # --- symbols and references ------------------------------------------------------------------

    def test_symbols_have_ids_and_places(self) -> None:
        for text, reading in zip(self.files.values(), self.read_all(), strict=True):
            line_count = text.count("\n") + 1
            chunks = {chunk.id for chunk in reading.chunks}
            ids = [symbol.id for symbol in reading.symbols]
            assert len(set(ids)) == len(ids)
            for symbol in reading.symbols:
                assert symbol.path == reading.path
                assert symbol.id.partition("#")[0] == f"{symbol.path}::{symbol.qualname}"
                assert 1 <= symbol.start_line <= symbol.end_line <= line_count
                assert symbol.chunk_id is None or symbol.chunk_id in chunks
            if reading.symbols:
                assert [s.qualname for s in reading.symbols if s.kind == "module"] == [MODULE]

    def test_references_and_imports_belong_to_symbols(self) -> None:
        for reading in self.read_all():
            ids = {symbol.id for symbol in reading.symbols}
            scopes = {symbol.qualname for symbol in reading.symbols}
            assert all(reference.owner in ids for reference in reading.references)
            assert all(reference.ref.resolution is None for reference in reading.references)
            assert all(row.path == reading.path for row in reading.imports)
            assert all(row.scope is None or row.scope in scopes for row in reading.imports)

    # --- facts -----------------------------------------------------------------------------------

    def check_facts(self, facts: Sequence[Fact], readings: Sequence[FileReading]) -> None:
        looks_for = {e.name: e.capabilities for e in self.adapter().extractors}
        symbols = {symbol.id: symbol for reading in readings for symbol in reading.symbols}
        ids = [fact.id for fact in facts]
        assert len(set(ids)) == len(ids)
        for fact in facts:
            assert fact.concept in looks_for[fact.framework]
            assert _FACT_ID.fullmatch(fact.id) and fact.id.startswith(f"{fact.concept.value}:")
            assert fact.owner is not None
            owner, place = symbols[fact.owner], fact.location
            assert place.path == owner.path
            assert owner.start_line <= place.start_line <= place.end_line <= owner.end_line

    def test_facts_are_declared_placed_and_owned(self) -> None:
        readings = self.read_all()
        for reading in readings:
            self.check_facts(reading.facts, readings)
            assert all(not fact.derived_from for fact in reading.facts)
            assert all(r.resolution is None for f in reading.facts for r in f.refs().values())

    def test_a_chunk_carries_the_facts_of_its_lines(self) -> None:
        for reading in self.read_all():
            carried = {fact.id: fact for chunk in reading.chunks for fact in chunk.facts}
            assert carried == {fact.id: fact for fact in reading.facts}
            for fact in reading.facts:
                place: Location = fact.location
                holders = [
                    c for c in reading.chunks if c.start_line <= place.start_line <= c.end_line
                ]
                assert all(fact in chunk.facts for chunk in holders) and holders

    def test_the_sample_shows_every_concept_it_declares_and_no_other(self) -> None:
        shown = {fact.concept for fact in self.linked().facts}
        assert shown == capabilities(self.adapter())

    # --- linking ---------------------------------------------------------------------------------

    def test_linking_gives_the_same_whenever_and_in_whatever_order(self) -> None:
        adapter, readings = self.adapter(), self.read_all()
        first = adapter.link(Project(readings))
        assert adapter.link(Project(readings)) == first  # again, by the same adapter
        assert self.linked(self.read_all()) == first  # by a new one, from new readings
        assert self.linked(readings[::-1]) == first
        assert readings == self.read_all()  # and the readings are as they were

    def test_linking_drops_nothing(self) -> None:
        readings, links = self.read_all(), self.linked()
        read = {fact.id: fact for reading in readings for fact in reading.facts}
        given = {fact.id: fact for fact in links.facts}
        assert read.keys() <= given.keys()
        for fact_id, fact in read.items():
            assert given[fact_id].location == fact.location
            names = {field: ref.name for field, ref in fact.refs().items()}
            assert names == {field: ref.name for field, ref in given[fact_id].refs().items()}
        used = [(r.owner, r.kind, r.text) for x in readings for r in x.references]
        assert sorted(used) == sorted((r.owner, r.kind, r.text) for r in links.references)
        bound = [(i.path, i.line, i.name) for x in readings for i in x.imports]
        assert sorted(bound) == sorted((i.path, i.line, i.name) for i in links.imports)

    def test_every_name_leads_somewhere_or_says_why_not(self) -> None:
        readings, links = self.read_all(), self.linked()
        symbols = {symbol.id for reading in readings for symbol in reading.symbols}
        refs = [reference.ref for reference in links.references]
        refs += [ref for fact in links.facts for ref in fact.refs().values()]
        for ref in refs:
            assert ref.resolution in RESOLUTIONS
            assert ref.target is None or ref.target in symbols
        paths = {reading.path for reading in readings}
        assert all(i.target_path is None or i.target_path in paths for i in links.imports)

    def test_derived_facts_name_their_sources(self) -> None:
        readings, links = self.read_all(), self.linked()
        self.check_facts(links.facts, readings)
        written = {fact.id for reading in readings for fact in reading.facts}
        symbols = {symbol.id for reading in readings for symbol in reading.symbols}
        derived = [fact for fact in links.facts if fact.id not in written]
        for fact in derived:
            assert fact.derived_from
            assert set(fact.derived_from) <= written | symbols | {f.id for f in links.facts}
            assert fact.id not in fact.derived_from
        ends = [{ref.resolution for ref in fact.refs().values()} for fact in derived]
        assert bool(derived) == self.derives
        if self.derives:
            assert any(end == {"symbol"} for end in ends)
            assert any("symbol" not in end for end in ends)  # an open end is still there

    def test_linking_after_a_change_equals_linking_from_nothing(self) -> None:
        if self.edit is None:
            assert self.linked() == Links()
            return
        path, source = self.edit
        before = self.linked()
        kept = [reading for reading in self.read_all() if reading.path != path]
        changed = self.adapter().read(source.encode(), path, OPTIONS)
        after = self.linked([*kept, changed])
        assert after == self.linked(self.read_all({**self.files, path: source}))
        unchanged_files = {reading.path for reading in kept}

        def seen_from_elsewhere(links: Links) -> list:
            facts = [fact for fact in links.facts if fact.location.path in unchanged_files]
            return [*facts, *(r for r in links.references if r.owner.split("::")[0] != path)]

        assert seen_from_elsewhere(before) != seen_from_elsewhere(after)
