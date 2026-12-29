"""Repositories, embedders and settings for the tests of the job queue (S24)."""

from pathlib import Path

from qdrant_client import QdrantClient

from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.repos import Registry, new_repo

DIM = 8
MODEL = "fake-embedder"
FUNCTIONS = 150  # three groups of chunks: 64, 64 and 22


def job_env(monkeypatch) -> Settings:
    for key, value in {
        "VOYAGE_MODEL": MODEL,
        "EMBEDDING_DIM": DIM,
        "MAX_FILE_SIZE_BYTES": 500_000,
        "MAX_CHUNK_BYTES": 4_000,
    }.items():
        monkeypatch.setenv(key, str(value))
    return Settings(_env_file=None)


def make_repo(settings: Settings, folder: Path, repo_id: str, functions: int = FUNCTIONS) -> str:
    """A repository of `functions` small functions, one chunk each, and one page of docs."""
    root = folder / repo_id
    (root / "app").mkdir(parents=True, exist_ok=True)
    source = "".join(
        f"def {repo_id}_{n}(value):\n    return value + {n}\n\n\n" for n in range(functions)
    )
    (root / "app" / "main.py").write_bytes(source.encode())
    (root / "README.md").write_bytes(f"# {repo_id}\n\nHow to use {repo_id}.\n".encode())
    Registry.from_settings(settings).add(new_repo(settings, repo_id, root))
    return repo_id


class Counting(FakeEmbedder):
    """Remembers how many texts it was asked to embed."""

    def __init__(self) -> None:
        super().__init__(dim=DIM, model=MODEL)

    @property
    def texts(self) -> int:
        return self.stats.texts


class Clients:
    """One in-memory Qdrant per repository, which outlives the job that closes it."""

    def __init__(self) -> None:
        self.made: dict[str | None, QdrantClient] = {}

    def __call__(self, settings: Settings) -> QdrantClient:
        client = self.made.get(settings.repo_id)
        if client is None:
            client = self.made[settings.repo_id] = QdrantClient(":memory:")
            client.close = lambda: None  # type: ignore[method-assign]
        return client

    def points(self, repo_id: str) -> int:
        return self.made[repo_id].count(f"repo_{repo_id}", exact=True).count
