"""Take every trace of a repository away (S23): `rag repo remove`.

The collections, the files of its data folder (manifests, symbol graph, caches, a local index of
its own from before the registry) and its rows of the database. The source folder is never
touched. Only files this program makes are deleted, by name; the data folder itself goes when
nothing is left in it. The record of the repository goes last, so a removal that stops halfway is
run again.
"""

import shutil
from dataclasses import dataclass
from pathlib import Path

from qdrant_client import QdrantClient, models

from coderag.config import Settings
from coderag.repos import DATA_FILES, Registry, RepoError, settings_for


@dataclass(frozen=True, slots=True)
class Removed:
    collections: tuple[str, ...]
    files: tuple[str, ...]
    events: int


def _close_local_storage(client: QdrantClient, name: str) -> None:
    """Local mode drops a collection while its storage file is still open; on Windows the file then
    stays behind, silently. So it is closed first. A server has nothing to close."""
    local = getattr(client, "_client", None)
    collection = getattr(local, "collections", {}).get(name)
    if collection is not None:
        collection.close()


def _drop_collection(client: QdrantClient, name: str) -> bool:
    if not client.collection_exists(name):
        return False
    # Should the folder survive anyway, it holds no points.
    client.delete(name, points_selector=models.FilterSelector(filter=models.Filter()))
    _close_local_storage(client, name)
    client.delete_collection(name)
    return True


def remove_repo(settings: Settings, repo_id: str, client: QdrantClient) -> Removed:
    registry = Registry.from_settings(settings)
    repo = registry.get(repo_id)
    chosen = settings_for(settings, repo)
    sources = [Path(other.root).resolve() for other in registry.all()]
    paths: list[Path] = [getattr(chosen, name) for name, _ in DATA_FILES]
    folder = Path(repo.data_dir)
    shared = folder.resolve() == settings.index_dir.resolve()
    # Before the registry a repository with a folder of its own kept its local index in it. The
    # general folder's `qdrant` is the one every repository is in, so it is never removed.
    if not shared and (folder / "qdrant").resolve() != settings.qdrant_path.resolve():
        paths.append(folder / "qdrant")
    for path in paths:
        if any(path.resolve().is_relative_to(source) for source in sources):
            raise RepoError(f"{path} lies inside a source folder; nothing was removed")

    names = [chosen.qdrant_collection, chosen.docs_collection, chosen.sections_collection]
    if settings.qdrant_url:  # the fixed-size index of `rag ablation` is a folder in local mode
        names.append(chosen.ablation_collection)
    collections = tuple(name for name in names if _drop_collection(client, name))

    files = []
    for path in paths:
        if path.is_dir():
            shutil.rmtree(path)
        elif path.is_file():
            path.unlink()
        else:
            continue
        files.append(path.as_posix())

    if not shared and folder.is_dir():
        if not any(folder.iterdir()):
            folder.rmdir()
    return Removed(collections, tuple(files), registry.delete(repo_id))
