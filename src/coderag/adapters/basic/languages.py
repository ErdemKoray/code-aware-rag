"""What the basic reader has to know about each language: the names its grammar gives to things.

One table per language, and no code that knows one of them: a new language is a new `Spec`. The
names are those of the tree-sitter grammar; `tests/test_basic_languages.py` checks that the grammar
has every one of them.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from importlib import import_module

from tree_sitter import Language, Query

from coderag.adapters.records import SymbolKind

CLASS, INTERFACE = SymbolKind.CLASS, SymbolKind.INTERFACE
STRUCT, ENUM = SymbolKind.STRUCT, SymbolKind.ENUM


def _set(names: str) -> frozenset[str]:
    return frozenset(names.split())


@dataclass(frozen=True, slots=True, kw_only=True)
class Spec:
    language: str
    package: str  # on PyPI; the module is the same with "_"
    suffixes: Mapping[str, str]  # file suffix -> the function of the module that gives the grammar
    functions: frozenset[str]  # nodes that are functions or methods
    types: Mapping[str, SymbolKind]  # nodes that are types: a chunk, and one for each method
    # Nodes around definitions that belong to what is outside of them: a namespace, an export.
    around: frozenset[str] = frozenset()
    # Of those, the ones whose name is part of the names inside.
    named: frozenset[str] = frozenset()
    comments: frozenset[str] = frozenset({"comment"})
    attributes: frozenset[str] = frozenset()  # what stands before a definition and belongs to it
    calls: str  # a query: @callee, or @receiver and @method; @new for the type of a new object
    bases: str = ""  # a query: @base
    locals: str = ""  # a query: @local, the names a function gives to its parameters and variables
    implicit_this: bool = False  # f() can be a method of the same class
    bodiless: bool = False  # a method without a body node is still one (Ruby: def f; end)
    own: frozenset[str] = _set("this self")  # the object itself, in a call
    parent: frozenset[str] = _set("super")


_JS_FUNCTIONS = _set(
    "function_declaration generator_function_declaration method_definition arrow_function "
    "function_expression generator_function"
)
_JS_AROUND = _set("export_statement expression_statement")
_JS_CALLS = """
    (call_expression function: (_) @callee)
    (new_expression constructor: (_) @new)
"""
_JSX_CALLS = """
    (jsx_opening_element name: (_) @element)
    (jsx_self_closing_element name: (_) @element)
"""
_JS_LOCALS = """
    (variable_declarator name: (identifier) @local)
    (function_declaration name: (identifier) @local)
    (shorthand_property_identifier_pattern) @local
    (array_pattern (identifier) @local)
"""

TYPESCRIPT = Spec(
    language="typescript",
    package="tree-sitter-typescript",
    suffixes={
        ".ts": "language_typescript",
        ".mts": "language_typescript",
        ".cts": "language_typescript",
        ".tsx": "language_tsx",
    },
    functions=_JS_FUNCTIONS,
    types={
        "class_declaration": CLASS,
        "abstract_class_declaration": CLASS,
        "class": CLASS,
        "interface_declaration": INTERFACE,
        "type_alias_declaration": INTERFACE,
        "enum_declaration": ENUM,
    },
    around=_JS_AROUND | _set("ambient_declaration internal_module module"),
    named=_set("internal_module"),
    attributes=_set("decorator"),
    calls=_JS_CALLS,
    bases="""
        (extends_clause value: (_) @base)
        (implements_clause (_) @base)
        (extends_type_clause type: (_) @base)
    """,
    locals=_JS_LOCALS
    + """
        (required_parameter pattern: (identifier) @local)
        (optional_parameter pattern: (identifier) @local)
        (arrow_function parameter: (identifier) @local)
    """,
)
JAVASCRIPT = Spec(
    language="javascript",
    package="tree-sitter-javascript",
    suffixes=dict.fromkeys((".js", ".jsx", ".mjs", ".cjs"), "language"),
    functions=_JS_FUNCTIONS,
    types={"class_declaration": CLASS, "class": CLASS},
    around=_JS_AROUND,
    attributes=_set("decorator"),
    calls=_JS_CALLS + _JSX_CALLS,
    bases="(class_heritage (_) @base)",
    locals=_JS_LOCALS
    + """
        (formal_parameters (identifier) @local)
        (arrow_function parameter: (identifier) @local)
    """,
)
CSHARP = Spec(
    language="csharp",
    package="tree-sitter-c-sharp",
    suffixes={".cs": "language"},
    functions=_set(
        "method_declaration constructor_declaration destructor_declaration operator_declaration "
        "conversion_operator_declaration local_function_statement"
    ),
    types={
        "class_declaration": CLASS,
        "record_declaration": CLASS,
        "struct_declaration": STRUCT,
        "interface_declaration": INTERFACE,
        "enum_declaration": ENUM,
    },
    around=_set("namespace_declaration file_scoped_namespace_declaration global_statement"),
    comments=_set("comment documentation_comment"),
    attributes=_set("attribute_list"),
    calls="""
        (invocation_expression function: (_) @callee)
        (object_creation_expression type: (_) @new)
    """,
    bases="(base_list (_) @base)",
    locals="""
        (parameter name: (identifier) @local)
        (variable_declarator name: (identifier) @local)
        (local_function_statement name: (identifier) @local)
    """,
    implicit_this=True,
    parent=_set("base"),
)
JAVA = Spec(
    language="java",
    package="tree-sitter-java",
    suffixes={".java": "language"},
    functions=_set("method_declaration constructor_declaration compact_constructor_declaration"),
    types={
        "class_declaration": CLASS,
        "record_declaration": CLASS,
        "interface_declaration": INTERFACE,
        "annotation_type_declaration": INTERFACE,
        "enum_declaration": ENUM,
    },
    around=_set("enum_body_declarations"),
    comments=_set("line_comment block_comment"),
    attributes=_set("annotation marker_annotation"),
    calls="""
        (method_invocation !object name: (_) @callee)
        (method_invocation object: (_) @receiver name: (_) @method)
        (object_creation_expression type: (_) @new)
    """,
    bases="""
        (superclass (_) @base)
        (super_interfaces (type_list (_) @base))
        (extends_interfaces (type_list (_) @base))
    """,
    implicit_this=True,
)
GO = Spec(
    language="go",
    package="tree-sitter-go",
    suffixes={".go": "language"},
    functions=_set("function_declaration method_declaration"),
    types={"type_spec": STRUCT},  # or what its type says: see `chunks`
    around=_set("type_declaration"),
    calls="(call_expression function: (_) @callee)",
    locals="""
        (parameter_declaration name: (identifier) @local)
        (short_var_declaration left: (expression_list (identifier) @local))
        (var_spec name: (identifier) @local)
    """,
    own=frozenset(),
    parent=frozenset(),
)
RUST = Spec(
    language="rust",
    package="tree-sitter-rust",
    suffixes={".rs": "language"},
    functions=_set("function_item"),
    types={
        "struct_item": STRUCT,
        "union_item": STRUCT,
        "enum_item": ENUM,
        "trait_item": INTERFACE,
        "impl_item": CLASS,  # not a definition: it holds the methods of a type
    },
    around=_set("mod_item"),
    named=_set("mod_item"),
    comments=_set("line_comment block_comment"),
    attributes=_set("attribute_item"),
    calls="(call_expression function: (_) @callee)",
    locals="""
        (parameter pattern: (identifier) @local)
        (let_declaration pattern: (identifier) @local)
        (closure_parameters (identifier) @local)
    """,
    own=_set("self Self"),
)
PHP = Spec(
    language="php",
    package="tree-sitter-php",
    suffixes={".php": "language_php"},
    functions=_set("function_definition method_declaration"),
    types={
        "class_declaration": CLASS,
        "trait_declaration": CLASS,
        "interface_declaration": INTERFACE,
        "enum_declaration": ENUM,
    },
    around=_set("namespace_definition"),
    attributes=_set("attribute_list"),
    calls="""
        (function_call_expression function: (_) @callee)
        (member_call_expression object: (_) @receiver name: (_) @method)
        (nullsafe_member_call_expression object: (_) @receiver name: (_) @method)
        (scoped_call_expression scope: (_) @receiver name: (_) @method)
        (object_creation_expression [(name) (qualified_name)] @new)
    """,
    bases="(base_clause (_) @base) (class_interface_clause (_) @base)",
    own=_set("this self static"),
    parent=_set("parent"),
)
RUBY = Spec(
    language="ruby",
    package="tree-sitter-ruby",
    suffixes={".rb": "language", ".rake": "language"},
    functions=_set("method singleton_method"),
    types={"class": CLASS, "module": CLASS},
    around=_set("singleton_class"),
    calls="""
        (call !receiver method: (_) @callee)
        (call receiver: (_) @receiver method: (_) @method)
    """,
    bases="(superclass (_) @base)",
    locals="""
        (method_parameters (identifier) @local)
        (block_parameters (identifier) @local)
        (assignment left: (identifier) @local)
    """,
    implicit_this=True,
    bodiless=True,
)

SPECS: tuple[Spec, ...] = (TYPESCRIPT, JAVASCRIPT, CSHARP, JAVA, GO, RUST, PHP, RUBY)


@dataclass(frozen=True, slots=True)
class Grammar:
    language: Language
    calls: Query
    bases: Query | None
    locals: Query | None
    marks: Query  # @comment and @attribute


@cache
def grammar_of(spec_index: int, function: str) -> Grammar:
    """The grammar of a language and its queries; loaded when a file of it is first read."""
    spec = SPECS[spec_index]
    module = import_module(spec.package.replace("-", "_"))
    language = Language(getattr(module, function)())
    calls = spec.calls + (_JSX_CALLS if function == "language_tsx" else "")
    marks = [f"({name}) @comment" for name in sorted(spec.comments)]
    marks += [f"({name}) @attribute" for name in sorted(spec.attributes)]
    return Grammar(
        language,
        Query(language, calls),
        Query(language, spec.bases) if spec.bases else None,
        Query(language, spec.locals) if spec.locals else None,
        Query(language, "\n".join(marks)),
    )
