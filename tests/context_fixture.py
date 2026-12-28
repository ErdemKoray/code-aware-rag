"""A graph and a vector index of the same small repository, for the context tests."""

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from graph_repo import write_repo
from qdrant_client import QdrantClient

from coderag.embed.fake import FakeEmbedder
from coderag.embed.text import embedding_text
from coderag.graph.build import build_graph, read_repository
from coderag.graph.schema import open_graph
from coderag.index.store import ChunkStore

DIM = 8
MODEL = "fake-embedder"
SIZES = (500_000, 4_000)


@dataclass
class World:
    root: Path
    graph: sqlite3.Connection
    store: ChunkStore
    chunks: dict[str, "object"]  # qualified name -> chunk (first one)

    def hit(self, name: str, score: float = 0.0):
        """The chunk of a symbol as a search result."""
        (hit,) = self.store.get_chunks([self.chunks[name].id])
        return hit


def make_world(tmp: Path) -> Iterator[World]:
    root = write_repo(tmp / "repo")
    files = read_repository(root, *SIZES)
    build_graph(files, tmp / "graph.sqlite", source="fixture")
    graph = open_graph(tmp / "graph.sqlite")
    client = QdrantClient(path=str(tmp / "qdrant"))
    store = ChunkStore(client, "chunks", DIM, MODEL)
    store.ensure()
    chunks = [chunk for file in files for chunk in file.chunks]
    texts = [embedding_text(chunk) for chunk in chunks]
    store.upsert(chunks, texts, FakeEmbedder(dim=DIM, model=MODEL).embed_documents(texts))
    by_name = {}
    for chunk in chunks:
        if chunk.qualname:
            by_name.setdefault(chunk.qualname, chunk)
    try:
        yield World(root, graph, store, by_name)
    finally:
        graph.close()
        client.close()
