"""Small repositories of chunks for the index tests."""

from qdrant_client import QdrantClient, models

from coderag.adapters.contract import ReadOptions
from coderag.adapters.registry import PYTHON
from coderag.chunking.model import Chunk
from coderag.embed.fake import FakeEmbedder
from coderag.embed.text import embedding_text
from coderag.graph.build import SourceFile
from coderag.index.store import VECTOR_NAME, payload_of, point_id, text_hash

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


def source_file(path: str, source: bytes, is_test: bool = False) -> SourceFile:
    return SourceFile(path, source, is_test, PYTHON.read(source, path, ReadOptions(4_000)))


def source_files() -> list[SourceFile]:
    """Three files: two of source, one of tests; every kind of chunk the pipeline meets."""
    files = []
    for path, source, is_test in (
        ("app/main.py", APP, False),
        ("app/helpers.py", HELPERS, False),
        ("tests/test_main.py", TESTS, True),
    ):
        files.append(source_file(path, source, is_test))
    return files


def chunks_of(files: list[SourceFile]) -> list[Chunk]:
    return [chunk for file in files for chunk in file.chunks]


def texts_of(chunks: list[Chunk]) -> list[str]:
    return [embedding_text(chunk) for chunk in chunks]


def build_dense_only(
    client: QdrantClient, collection: str, chunks: list[Chunk], dim: int, model: str
) -> None:
    """A collection as sprint 08 made it: a dense vector per chunk and nothing else."""
    client.create_collection(
        collection,
        vectors_config={
            VECTOR_NAME: models.VectorParams(size=dim, distance=models.Distance.COSINE)
        },
    )
    texts = texts_of(chunks)
    vectors = FakeEmbedder(dim=dim, model=model).embed_documents(texts)
    client.upsert(
        collection,
        points=[
            models.PointStruct(
                id=point_id(chunk.id),
                vector={VECTOR_NAME: vector},
                payload=payload_of(chunk, text_hash(text), model),
            )
            for chunk, text, vector in zip(chunks, texts, vectors, strict=True)
        ],
    )


FILES = {"app/main.py": APP, "app/helpers.py": HELPERS, "tests/test_main.py": TESTS}


def chunks_for_files(files: dict[str, bytes]) -> list[Chunk]:
    """The chunks of a small repository given as {path: source}; paths under tests/ are tests."""
    return chunks_of(
        [source_file(path, source, path.startswith("tests/")) for path, source in files.items()]
    )
