"""What of a repository is not worth reading, and why (S26).

The rules a file is judged by before a reader sees it: first by its name alone, so a file that holds
secrets or pictures is never opened, then by its content. Each gives the reason that is recorded; a
file none of them speaks against is read. The thresholds were set on tests/fixtures and on the files
of a real repository (notes/sprint-26.md, K13).
"""

import re
from collections.abc import Sequence
from enum import StrEnum
from pathlib import PurePosixPath

import tree_sitter_json
from tree_sitter import Language, Parser

from coderag.adapters.sections.adapter import SECTIONS
from coderag.languages import TEXT, language_of
from coderag.redact import is_secret_file

VERSION = 1  # goes up when a file that was read is left out now, or the other way round

_JSON = Language(tree_sitter_json.language())


class Reason(StrEnum):
    TOOL_DIRECTORY = "tool_directory"
    PRUNED_DIR = "pruned_dir"
    SYMLINK = "symlink"
    GITIGNORED = "gitignored"
    TOO_LARGE = "too_large"
    UNREADABLE = "unreadable"
    TRANSLATION = "translation"
    CHANGELOG = "changelog"
    UNSUPPORTED_LANGUAGE = "unsupported_language"
    TESTS_LEFT_OUT = "tests_left_out"  # indexed with --no-tests
    NOT_INDEXED = "not_indexed"  # documentation new since it was last indexed
    # Of the scope `all` only (S26).
    SECRET_FILE = "secret_file"  # keeps secrets by its name (.env, *.pem): never opened
    SECRET = "secret"  # holds a secret that could not be masked
    LOCK_FILE = "lock_file"
    BINARY = "binary"
    ENCODING = "encoding"  # text, but not UTF-8 (UTF-16)
    GENERATED = "generated"
    MINIFIED = "minified"
    DATA = "data"


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


# --- by name --------------------------------------------------------------------------------------

_LOCK_NAMES = _set(
    "package-lock.json npm-shrinkwrap.json yarn.lock pnpm-lock.yaml bun.lock bun.lockb deno.lock "
    "uv.lock poetry.lock pdm.lock pipfile.lock cargo.lock go.sum go.work.sum composer.lock "
    "gemfile.lock mix.lock pubspec.lock packages.lock.json project.assets.json gradle.lockfile "
    "podfile.lock flake.lock pixi.lock conda-lock.yml .terraform.lock.hcl"
)
_BINARY_SUFFIXES = _set(
    ".png .jpg .jpeg .gif .bmp .ico .icns .webp .avif .tif .tiff .psd .heic .pdf .doc .docx .xls "
    ".xlsx .ppt .pptx .odt .ods .zip .gz .tgz .bz2 .xz .zst .7z .rar .tar .jar .war .ear .aar .whl "
    ".nupkg .gem .deb .rpm .apk .ipa .dmg .iso .exe .dll .so .dylib .a .lib .o .obj .pdb .class "
    ".pyc .pyo .pyd .wasm .bin .dat .db .sqlite .sqlite3 .mdb .parquet .avro .orc .pickle .pkl "
    ".npy .npz .h5 .onnx .pt .pth .safetensors .gguf .ttf .otf .woff .woff2 .eot .mp3 .mp4 .m4a "
    ".wav .ogg .oga .webm .mov .avi .mkv .flac .swf .blend .glb .fbx"
)
_GENERATED_NAMES = re.compile(
    r"(?:_pb2(?:_grpc)?\.pyi?|\.pb(?:\.gw|\.validate)?\.go|_grpc\.pb\.go|\.pb\.(?:h|cc|ts|js)"
    r"|_pb\.(?:js|ts|d\.ts)|\.g\.(?:cs|dart|i\.cs)|\.designer\.cs|\.generated\.\w+"
    r"|\.gen\.(?:go|ts|js)|\.snap|\.map|\.tsbuildinfo)$",
    re.IGNORECASE,
)
_MINIFIED_NAMES = re.compile(r"[.-]min\.(?:js|mjs|cjs|css)$", re.IGNORECASE)
_DATA_SUFFIXES = _set(
    ".csv .tsv .jsonl .ndjson .geojson .topojson .ipynb .svg .po .pot .xlf .xliff .arb .srt .vtt "
    ".har .log .out .patch .diff .rej .dic .aff .bib"
)

_STRUCTURED = _set("yaml json xml")
_LOCALE_FOLDERS = _set("locale locales i18n l10n lang langs translations _locales")
_LOCALE_STEM = re.compile(r"[a-z]{2}(?:[-_][A-Za-z]{2,4})?")
_LANGUAGE_CODES = _set(
    "ar bg bn ca cs da de el en es et fa fi fr he hi hr hu id it ja ka kk ko lt lv mk ms nl no pl "
    "pt ro ru sk sl sq sr sv sw ta te th tr uk ur uz vi zh"
)
_DATA_FOLDERS = _set(
    "fixture fixtures __fixtures__ testdata test-data test_data mocks __mocks__ __snapshots__ "
    "snapshots cassettes vcr_cassettes seeds"
)
_CONFIG_JSON = re.compile(
    r"^(?:package|composer|bower|angular|nx|turbo|project|launchsettings|global|deno|manifest"
    r"|[jt]sconfig.*|appsettings.*|.*openapi.*|.*swagger.*|\..*)\.(?:json|jsonc|json5)$"
)


def by_name(path: str) -> Reason | None:
    """What the name of a file says against reading it."""
    file = PurePosixPath(path)
    name, suffix = file.name.lower(), file.suffix.lower()
    if name == ".git":  # of a submodule or a worktree
        return Reason.TOOL_DIRECTORY
    if is_secret_file(path):
        return Reason.SECRET_FILE
    if name in _LOCK_NAMES:
        return Reason.LOCK_FILE
    if suffix in _BINARY_SUFFIXES:
        return Reason.BINARY
    if _GENERATED_NAMES.search(name):
        return Reason.GENERATED
    if _MINIFIED_NAMES.search(name):
        return Reason.MINIFIED
    if suffix in _DATA_SUFFIXES or _is_data_place(file):
        return Reason.DATA
    return None


def _is_data_place(file: PurePosixPath) -> bool:
    """Translations and test data in a structured format, known by where they lie."""
    if language_of(file.as_posix()) not in _STRUCTURED:
        return False
    folders = {part.lower() for part in file.parts[:-1]}
    if folders & (_LOCALE_FOLDERS | _DATA_FOLDERS):
        return True
    stem = file.stem.partition(".")[0]
    return _LOCALE_STEM.fullmatch(stem) is not None and stem[:2] in _LANGUAGE_CODES


# --- by content -----------------------------------------------------------------------------------

_HEAD = 4_000  # bytes at the start where a generated file says so
_COMMENT = re.compile(r"^\s*(?://|#|/\*|\*|<!--|--|;|\"\"\"|'|%)")
_GENERATED = re.compile(
    r"""@generated\b
      | <auto-generated
      | \bcode\s+generated\b.*\bdo\s+not\s+edit\b
      | \b(?:this|the)\s+(?:file|code|source|module)\s+(?:is|was|has\s+been)\s+
        (?:auto(?:matically)?[-\s]*)?generated\b
      | \bauto(?:matically)?[-\s]*generated\s+(?:by|from|file|code|using|with)\b
      | \bgenerated\s+by\s+the\s+protocol\s+buffer\s+compiler\b
      | \bgenerated\b.*\bdo\s+not\s+(?:edit|modify|change)\b
      | \bdo\s+not\s+(?:edit|modify)\b.*\bgenerated\b
    """,
    re.VERBOSE | re.IGNORECASE,
)
# Written code has lines of 30 to 40 bytes on average, minified code one line of everything.
MINIFIED_AVERAGE = 200
MINIFIED_FROM = 2_000
LONGEST_LINE = 10_000
_MINIFIABLE = _set("javascript typescript css html")
# The largest configuration in JSON of the real repository has 16 kB, the next one 7 kB. Its
# exported dashboards have 8 to 220 kB; two thirds of them are above this.
JSON_BYTES = 20_000
SECTION_BYTES = 100_000  # of any other file that is not code
RECORDS = 20  # a list this long that is most of its file is a table


def by_content(path: str, data: bytes) -> Reason | None:
    """What the content of a file says against reading it. `path` has passed `by_name`."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return Reason.ENCODING
    if b"\0" in data[:8_000]:
        return Reason.BINARY
    language = language_of(path)
    # A template says it of the file that will be made from it.
    if language not in ("markdown", "template") and _says_generated(data):
        return Reason.GENERATED
    lines = data.split(b"\n")
    longest = max(len(line) for line in lines)
    if language in _MINIFIABLE and len(data) >= MINIFIED_FROM:
        if len(data) / len(lines) > MINIFIED_AVERAGE:
            return Reason.MINIFIED
    if _is_data(path, language, data, longest):
        return Reason.DATA
    return Reason.MINIFIED if longest > LONGEST_LINE else None


def _says_generated(data: bytes) -> bool:
    head = data[:_HEAD].decode("utf-8-sig", errors="replace").split("\n")[:20]
    return any(_COMMENT.match(line) and _GENERATED.search(line) for line in head)


def _is_data(path: str, language: str, data: bytes, longest: int) -> bool:
    name = PurePosixPath(path).name.lower()
    if language == "json":
        if _CONFIG_JSON.match(name):
            return False
        return len(data) > JSON_BYTES or longest > LONGEST_LINE or _is_table(data)
    is_section = language in {adapter.language for adapter in SECTIONS} or language == "xml"
    if language == "sql" and _is_dump(data):
        return True
    return is_section and (len(data) > SECTION_BYTES or longest > LONGEST_LINE)


def _is_table(data: bytes) -> bool:
    """Whether a list of records is more than half of a JSON file."""
    stack = [Parser(_JSON).parse(data).root_node]
    while stack:
        node = stack.pop()
        if node.end_byte - node.start_byte <= len(data) / 2:
            continue
        if node.type == "array" and _alike([child.type for child in node.named_children]):
            return True
        stack += node.named_children
    return False


def _alike(types: Sequence[str]) -> bool:
    kinds = {kind for kind in types if kind != "comment"}
    return len(types) >= RECORDS and len(kinds) == 1


_ROWS = re.compile(rb"^\s*(?:INSERT\s+INTO\b|\(.*\)\s*[,;]\s*$)", re.IGNORECASE)


def _is_dump(data: bytes) -> bool:
    """Whether most of an SQL file of some size is rows."""
    rows = [line for line in data.split(b"\n") if _ROWS.match(line)]
    return len(data) > JSON_BYTES and sum(map(len, rows)) > len(data) / 2


assert SECTIONS[-1].language == TEXT
