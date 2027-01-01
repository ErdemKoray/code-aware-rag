"""The extractors of front-end routes (S28): `react-router`, whose routes are written as elements
(`<Route path="/users/:id" element={<User />} />`) or as objects (`{ path, element, children }`),
and `next`, whose routes are the files `app/**/page.tsx` and `pages/**`.

Routes inside each other are joined where they are written inside each other. Routes that are put
together from several files keep the path of their own file.
"""

import re
from collections.abc import Iterable

from tree_sitter import Node

from coderag.adapters.basic.adapter import written
from coderag.adapters.basic.chunks import text_of
from coderag.adapters.contract import Extraction
from coderag.adapters.records import (
    MODULE,
    Concept,
    Confidence,
    Extracted,
    Fact,
    Location,
    Ref,
    UiRoute,
    UrlPath,
    symbol_id,
)
from coderag.adapters.typescript.expressions import From, Text
from coderag.adapters.typescript.link import ScriptLinker
from coderag.adapters.typescript.proxies import lines_of, next_rules, proxies
from coderag.adapters.typescript.syntax import FUNCTIONS, ScriptFile, bare, key_of
from coderag.parsing.python import line_range

_ELEMENTS = ("jsx_element", "jsx_self_closing_element")
_SHOWS = ("element", "Component", "component", "lazy")
_ROUTERS = re.compile(r"react-router|wouter|preact-router")


def url_path(raw: str) -> UrlPath:
    """`/users/:id/*` in the form of the contract."""
    braces = re.sub(r":(\w+)(?:\([^)]*\))?[?*+]?", r"{\1}", raw)
    return UrlPath.of(re.sub(r"(^|/)\*$", r"\1{**rest}", braces))


def _joined(above: str, path: str) -> str:
    if path.startswith("/"):
        return path
    return f"{above.rstrip('/').removesuffix('/*')}/{path}" if path else above


class RouterExtractor:
    name = "react-router"
    version = 1
    capabilities = frozenset({Concept.UI_ROUTE})

    def extract(self, file: ScriptFile) -> Extraction:
        found: dict[int, Extracted] = {}
        tags = [one.node for one in file.elements if one.name.rpartition(".")[2] == "Route"]
        for tag in tags:
            whole = tag.parent if tag.type == "jsx_opening_element" else tag
            if whole is not None:
                self._add(found, file, tag, self._element(file, whole))
        if tags or any(_ROUTERS.search(row.written) for row in file.imports):
            for node in file.objects:
                self._add(found, file, node, self._object(file, node))
        return Extraction(tuple(found[start] for start in sorted(found)))

    def link(self, linker: ScriptLinker) -> Iterable[Fact]:
        return ()

    def _add(
        self,
        found: dict[int, Extracted],
        file: ScriptFile,
        node: Node,
        said: tuple[str, str | None] | None,
    ) -> None:
        if said is None:
            return
        path, component = said
        route = UiRoute(
            location=Location(file.path, *line_range(node)),
            framework=self.name,
            confidence=Confidence.MEDIUM,
            path=url_path(path),
            component=Ref(component) if component else None,
        )
        found[node.start_byte] = Extracted(route, node.start_byte)

    # --- <Route path="..." element={...} /> -------------------------------------------------------

    def _element(self, file: ScriptFile, node: Node) -> tuple[str, str | None] | None:
        attributes = _attributes(node)
        shown = next((attributes[name] for name in _SHOWS if name in attributes), None)
        path = _text(file, attributes.get("path"))
        if path is None and "index" not in attributes:
            return None
        above = ""
        parent = node.parent
        around = []
        while parent is not None:
            if parent.type == "jsx_element" and _tag(parent).rpartition(".")[2] == "Route":
                around.append(_text(file, _attributes(parent).get("path")) or "")
            parent = parent.parent
        for one in reversed(around):
            above = _joined(above, one)
        return _joined(above, path or "") or "/", _component(shown)

    # --- { path: "...", element: ..., children: [...] } -------------------------------------------

    def _object(self, file: ScriptFile, node: Node) -> tuple[str, str | None] | None:
        entries = _entries(node)
        path = _text(file, entries.get("path"))
        shown = next((entries[name] for name in _SHOWS if name in entries), None)
        if path is None and "index" not in entries:
            return None
        children = bare(entries.get("children"))
        if shown is None and (children is None or children.type != "array"):
            return None
        above = ""
        around = []
        array = node.parent
        while array is not None and array.type == "array":
            pair = array.parent
            holder = pair.parent if pair is not None and pair.type == "pair" else None
            if pair is None or holder is None or holder.type != "object":
                break
            if key_of(pair.child_by_field_name("key")) != "children":
                break
            around.append(_text(file, _entries(holder).get("path")) or "")
            array = holder.parent
        for one in reversed(around):
            above = _joined(above, one)
        return _joined(above, path or "") or "/", _component(shown)


def _tag(node: Node) -> str:
    tag = node.child_by_field_name("open_tag") if node.type == "jsx_element" else node
    name = tag.child_by_field_name("name") if tag is not None else None
    return written(name) if name is not None else ""


def _attributes(node: Node) -> dict[str, Node | None]:
    tag = node.child_by_field_name("open_tag") if node.type == "jsx_element" else node
    found: dict[str, Node | None] = {}
    for child in tag.named_children if tag is not None else ():
        if child.type != "jsx_attribute" or not child.named_children:
            continue
        value = child.named_children[1] if len(child.named_children) > 1 else None
        if value is not None and value.type == "jsx_expression":
            value = next(iter(value.named_children), None)
        found[text_of(child.named_children[0])] = value
    return found


def _entries(node: Node) -> dict[str, Node | None]:
    found: dict[str, Node | None] = {}
    for child in node.named_children:
        if child.type == "pair":
            key = key_of(child.child_by_field_name("key"))
            if key:
                found[key] = child.child_by_field_name("value")
        elif child.type == "method_definition":
            found[key_of(child.child_by_field_name("name")) or ""] = child
        elif child.type == "shorthand_property_identifier":
            found[text_of(child)] = child
    return found


def _text(file: ScriptFile, node: Node | None) -> str | None:
    value = file.expr(node) if node is not None else None
    return value.value if isinstance(value, Text) else None


def _component(node: Node | None) -> str | None:
    """The name of what a route shows; `./pages/Home` for `() => import("./pages/Home")`."""
    node = bare(node)
    if node is None:
        return None
    if node.type in _ELEMENTS:
        while node.type == "jsx_element":  # what stands around a page is not the page
            inside = [c for c in node.named_children if c.type in _ELEMENTS and _is_named(c)]
            if len(inside) != 1:
                break
            node = inside[0]
        return _tag(node) or None
    if node.type in ("identifier", "member_expression", "shorthand_property_identifier"):
        return written(node)
    if node.type in FUNCTIONS or node.type == "call_expression":
        text = text_of(node)
        imported = re.search(r"""\bimport\(\s*["']([^"']+)["']""", text)
        if imported is not None:
            return imported[1] if "/" in imported[1] else None
        arguments = node.child_by_field_name("arguments")
        first = next(iter(arguments.named_children), None) if arguments is not None else None
        return _component(first) if first is not None and first.type == "identifier" else None
    return None


def _is_named(node: Node) -> bool:
    return _tag(node)[:1].isupper()


# --- Next.js --------------------------------------------------------------------------------------

_APP = re.compile(r"(?:^|.*/)app/(?P<folders>(?:.*/)?)page\.[jt]sx?")
_PAGES = re.compile(r"(?:^|.*/)pages/(?P<file>.+)\.[jt]sx?")


def _segment(name: str) -> str:
    """`[id]` is a variable, `[...slug]` and `[[...slug]]` everything below."""
    found = re.fullmatch(r"\[{1,2}(\.\.\.)?([\w-]+)\]{1,2}", name)
    if found is None:
        return name
    return f"{{**{found[2]}}}" if found[1] else f"{{{found[2]}}}"


def next_path(path: str) -> str | None:
    """The address of a file of Next.js; None when it shows no page."""
    if (app := _APP.fullmatch(path)) is not None:
        folders = [name for name in app["folders"].split("/") if name]
        if any(name.startswith(("_", "(.")) for name in folders):
            return None
        shown = [name for name in folders if not re.fullmatch(r"\(.*\)|@.*", name)]
        return "/" + "/".join(_segment(name) for name in shown)
    if (page := _PAGES.fullmatch(path)) is not None:
        names = page["file"].split("/")
        if names[0] == "api" or names[-1].startswith("_"):
            return None
        names = names[:-1] if names[-1] == "index" else names
        return "/" + "/".join(_segment(name) for name in names)
    return None


class NextExtractor:
    """The name of a file is a route only in a project that uses Next.js, which its `package.json`
    says: so these facts are made when the project is linked. Those of its `rewrites` too."""

    name = "next"
    version = 2  # 2: the `rewrites` of `next.config` (S30)
    capabilities = frozenset({Concept.UI_ROUTE, Concept.PROXY})

    def extract(self, file: ScriptFile) -> Extraction:
        return Extraction(notes=lines_of(file, self.name))

    def link(self, linker: ScriptLinker) -> Iterable[Fact]:
        yield from proxies(linker, self.name, next_rules)
        for path, notes in linker.evaluator.notes.items():
            address = next_path(path)
            shown = notes.exports.get("default")
            if address is None or shown is None or not linker.modules.depends_on(path, "next"):
                continue
            component = linker.default_of(path)
            owner = linker.symbol(symbol_id(path, MODULE))
            if component is not None and component.path == path:
                owner = component
            why = "import" if isinstance(shown, From) else "expression"
            yield UiRoute(
                location=Location(path, owner.start_line, owner.end_line),
                framework=self.name,
                confidence=Confidence.HIGH,
                owner=owner.id,
                derived_from=(owner.id,),
                path=UrlPath.of(address),
                component=Ref(component.name, "symbol", component.id)
                if component is not None
                else Ref("default", why),
            )
