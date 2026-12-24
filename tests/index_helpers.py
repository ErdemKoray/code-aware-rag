"""Small repositories of chunks for the index tests."""

from coderag.chunking.chunker import chunk_source
from coderag.chunking.model import Chunk
from coderag.embed.text import embedding_text
from coderag.graph.build import SourceFile

APP = b'''\
import os


def read_items(limit: int = 10):
    """List the items."""
    return os.listdir(".")[:limit]


class Router:
    def include(self, prefix: str):
        return prefix

    def mount(self, path: str):
        return path
'''

HELPERS = b"""\
def shout(text: str) -> str:
    return text.upper()
"""

TESTS = b"""\
from app.main import read_items


def test_read_items():
    assert read_items(1)
"""


def source_files() -> list[SourceFile]:
    """Three files: two of source, one of tests; every kind of chunk the pipeline meets."""
    files = []
    for path, source, is_test in (
        ("app/main.py", APP, False),
        ("app/helpers.py", HELPERS, False),
        ("tests/test_main.py", TESTS, True),
    ):
        files.append(SourceFile(path, source, is_test, chunk_source(source, path, 4_000)))
    return files


def chunks_of(files: list[SourceFile]) -> list[Chunk]:
    return [chunk for file in files for chunk in file.chunks]


def texts_of(chunks: list[Chunk]) -> list[str]:
    return [embedding_text(chunk) for chunk in chunks]
