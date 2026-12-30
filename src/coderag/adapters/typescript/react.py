"""The extractor `react`: components and hooks (S28).

A component is a function with a capitalised name that writes JSX, or a class based on `Component`;
a hook is a function called `useSomething`, which is what React itself goes by.
"""

import re
from collections.abc import Iterable

from coderag.adapters.contract import Extraction, Linker
from coderag.adapters.records import (
    Concept,
    Confidence,
    Extracted,
    Fact,
    Location,
    ReferenceKind,
    SymbolKind,
    UiRole,
    UiUnit,
)
from coderag.adapters.typescript.syntax import ScriptFile

_HOOK = re.compile(r"use[A-Z0-9]\w*")
_BASE = re.compile(r"(?:React\.)?(?:Pure)?Component\b")


class ReactExtractor:
    name = "react"
    version = 1
    capabilities = frozenset({Concept.UI_UNIT})

    def extract(self, file: ScriptFile) -> Extraction:
        shows = {file.owner_at(element.node.start_byte).id for element in file.elements}
        based = {
            reference.owner
            for reference in file.references
            if reference.kind is ReferenceKind.BASE and _BASE.match(reference.text)
        }
        found = []
        for symbol, start in file.defined():
            name = symbol.name
            if name == "default":
                name = re.split(r"[/.]", file.path)[-2]
            is_function = symbol.kind in (SymbolKind.FUNCTION, SymbolKind.METHOD)
            if is_function and _HOOK.fullmatch(name):
                role, sure = UiRole.HOOK, Confidence.MEDIUM
            elif symbol.id in based or (
                symbol.kind is SymbolKind.FUNCTION
                and symbol.id in shows
                and (name[:1].isupper() or symbol.name == "default")
            ):
                role, sure = UiRole.COMPONENT, Confidence.HIGH
            else:
                continue
            unit = UiUnit(
                location=Location(file.path, symbol.start_line, symbol.end_line),
                framework=self.name,
                confidence=sure,
                name=name,
                role=role,
            )
            found.append(Extracted(unit, start))
        return Extraction(tuple(found))

    def link(self, linker: Linker) -> Iterable[Fact]:
        return ()
