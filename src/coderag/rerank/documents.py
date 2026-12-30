"""What the reranker reads of a candidate chunk (S13, decision M2).

Two choices, measured against the golden set:

- `text`: the chunk's own text, as it is in the file;
- `embedding`: the text that went to the embedding model, with its header (path, qualified name,
  kind, lines), the class it belongs to and the imports it needs in front of the chunk's text.

The payload of the index keeps only the chunk's own text. The embedding text is made again from
the repository, with the chunker the index was made with, and found by chunk id.
"""

from collections.abc import Callable, Mapping
from enum import StrEnum
from pathlib import Path

from coderag.config import Settings
from coderag.embed.text import embedding_text
from coderag.graph.build import read_repository
from coderag.index.store import Hit

DocumentOf = Callable[[Hit], str]  # a candidate in, the text the reranker reads out


class DocumentMode(StrEnum):
    TEXT = "text"
    EMBEDDING = "embedding"


def chunk_text(hit: Hit) -> str:
    return hit.text


class EmbeddingTexts:
    """The embedding text of a candidate, from the chunks of the repository, by chunk id.

    A candidate the repository no longer has (an index that is out of date) falls back to its
    own text and is counted in `missing`.
    """

    def __init__(self, texts: Mapping[str, str]) -> None:
        self._texts = texts
        self.missing = 0

    @classmethod
    def from_repository(cls, root: Path, settings: Settings) -> "EmbeddingTexts":
        files = read_repository(
            root, settings.max_file_size_bytes, settings.max_chunk_bytes, settings.repo_scope
        )
        return cls({chunk.id: embedding_text(chunk) for file in files for chunk in file.chunks})

    def __call__(self, hit: Hit) -> str:
        text = self._texts.get(hit.chunk_id)
        if text is None:
            self.missing += 1
            return hit.text
        return text


def document_reader(mode: DocumentMode, root: Path, settings: Settings) -> DocumentOf:
    """The function that gives the reranker its text for a candidate."""
    if mode is DocumentMode.TEXT:
        return chunk_text
    return EmbeddingTexts.from_repository(root, settings)
