"""The registry of repositories (S23): which there are and where what is made of each one lives.

A repository has an id, the folder of its source, what is read of it (`scope`, S26), three Qdrant
collections (code, documentation, sections of other files) and a data folder of its own (manifests,
symbol graph, caches). No two repositories share a collection or a data folder, so nothing of one
can be found through another.

Everything else in the program works on `Settings`. `settings_for` gives the settings of one
repository: the same, with that repository's folder, collections and files.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, delete, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from coderag.config import Settings
from coderag.coverage import FileCoverage, Scope, Tier
from coderag.db import engine_for
from coderag.db.tables import events, jobs, repo_files, repos
from coderag.repos.stale import stale_warning
from coderag.triage import Reason

# Also the name of a folder and part of a URL, so nothing that could leave either.
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

# The files of a repository that live in its data folder, by the setting that names each.
DATA_FILES: tuple[tuple[str, str], ...] = (
    ("manifest_path", "manifest.sqlite"),
    ("docs_manifest_path", "manifest_docs.sqlite"),
    ("sections_manifest_path", "manifest_sections.sqlite"),
    ("graph_db_path", "graph.sqlite"),
    ("query_cache_path", "query_cache.sqlite"),
    ("rerank_cache_path", "rerank_cache.sqlite"),
    ("answer_cache_path", "answer_cache.sqlite"),
    ("judge_cache_path", "judge_cache.sqlite"),
    ("ablation_manifest_path", "manifest_fixed.sqlite"),
    ("ablation_qdrant_path", "qdrant_fixed"),
)


class RepoError(Exception):
    """A repository cannot be used or registered; the message says why."""


class UnknownRepo(RepoError):
    """No repository of this id is registered."""


class RegistryUnavailable(RepoError):
    """The database that holds the registry cannot be reached."""


@dataclass(frozen=True, slots=True)
class Repo:
    id: str
    root: str  # "/" separated; relative to the working directory when it lies inside it
    collection: str
    docs_collection: str
    data_dir: str
    scope: Scope = "adapters"
    sections_collection: str = ""  # empty: named after that of the code

    def __post_init__(self) -> None:
        if not self.sections_collection:
            object.__setattr__(self, "sections_collection", f"{self.collection}_sections")
        if not ID_PATTERN.match(self.id):
            raise RepoError(
                f"{self.id!r} is not a repository id: lower case letters, digits, '-' and '_', "
                "at most 64 characters, starting with a letter or a digit"
            )
        if len(set(self.collections)) != 3:
            raise RepoError("code, documentation and sections need a collection each")

    @property
    def collections(self) -> tuple[str, str, str]:
        return self.collection, self.docs_collection, self.sections_collection


def id_from_name(name: str) -> str:
    """An id made from a folder name."""
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_")[:64]
    return cleaned or "repo"


def stored_path(path: Path) -> str:
    """How a folder is written in the registry: relative when it is inside the working directory,
    so the same record serves this machine and a container."""
    resolved = path.resolve()
    here = Path.cwd().resolve()
    return (resolved.relative_to(here) if resolved.is_relative_to(here) else resolved).as_posix()


def new_repo(
    settings: Settings,
    repo_id: str,
    root: Path,
    *,
    collection: str | None = None,
    docs_collection: str | None = None,
    sections_collection: str | None = None,
    data_dir: Path | None = None,
    scope: Scope = "adapters",
) -> Repo:
    """The record of a repository to register, with the usual names for what is not given."""
    collection = collection or f"repo_{repo_id}"
    return Repo(
        repo_id,
        stored_path(root),
        collection,
        docs_collection or f"{collection}_docs",
        stored_path(data_dir if data_dir is not None else settings.index_dir / "repos" / repo_id),
        scope,
        sections_collection or "",
    )


class Registry:
    """The repositories and their coverage records, in the database of the settings."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @classmethod
    def from_settings(cls, settings: Settings) -> "Registry":
        try:
            return cls(engine_for(settings))
        except SQLAlchemyError as error:
            raise RegistryUnavailable("the database cannot be reached") from error

    def all(self) -> list[Repo]:
        try:
            with self._engine.begin() as connection:
                rows = connection.execute(select(repos).order_by(repos.c.id)).all()
        except SQLAlchemyError as error:
            raise RegistryUnavailable("the database cannot be reached") from error
        return [
            Repo(
                row.id,
                row.root,
                row.collection,
                row.docs_collection,
                row.data_dir,
                row.scope,
                row.sections_collection or "",
            )
            for row in rows
        ]

    def get(self, repo_id: str) -> Repo:
        found = next((repo for repo in self.all() if repo.id == repo_id), None)
        if found is None:
            raise UnknownRepo(f"no repository {repo_id!r} is registered (`rag repo list`)")
        return found

    def add(self, repo: Repo) -> None:
        """Register a repository. Its id, collections and data folder must be its own, and the
        data folder must not lie in a source folder."""
        others = self.all()
        if any(other.id == repo.id for other in others):
            raise RepoError(f"a repository {repo.id!r} is registered already")
        data = Path(repo.data_dir).resolve()
        for other in others:
            if set(other.collections) & set(repo.collections):
                raise RepoError(f"the collection belongs to {other.id!r}")
            if Path(other.data_dir).resolve() == data:
                raise RepoError(f"the data folder {repo.data_dir} belongs to {other.id!r}")
        for source in [repo, *others]:
            if data.is_relative_to(Path(source.root).resolve()):
                raise RepoError(f"the data folder {repo.data_dir} lies inside a source folder")
        with self._engine.begin() as connection:
            connection.execute(
                insert(repos).values(
                    id=repo.id,
                    root=repo.root,
                    collection=repo.collection,
                    docs_collection=repo.docs_collection,
                    data_dir=repo.data_dir,
                    scope=repo.scope,
                    sections_collection=repo.sections_collection,
                    created=datetime.now(UTC),
                )
            )

    def delete(self, repo_id: str) -> int:
        """Forget a repository: its record, coverage, jobs and events; the number of events.

        What was spent stays: it names no repository and the spend limits are counted from it.
        """
        with self._engine.begin() as connection:
            connection.execute(delete(repo_files).where(repo_files.c.repo == repo_id))
            gone = connection.execute(delete(events).where(events.c.repo == repo_id)).rowcount
            connection.execute(delete(jobs).where(jobs.c.repo == repo_id))
            connection.execute(delete(repos).where(repos.c.id == repo_id))
        return int(gone)

    def mark_incomplete(self, repo_id: str) -> None:
        """Note that a run began to write the indexes; the time of the first such run stays."""
        with self._engine.begin() as connection:
            connection.execute(
                update(repos)
                .where(repos.c.id == repo_id, repos.c.incomplete_since.is_(None))
                .values(incomplete_since=datetime.now(UTC))
            )

    def clear_incomplete(self, repo_id: str) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                update(repos).where(repos.c.id == repo_id).values(incomplete_since=None)
            )

    def incomplete_since(self, repo_id: str) -> datetime | None:
        """Since when the indexes lack part of the repository; None when they are whole."""
        with self._engine.begin() as connection:
            found = connection.execute(
                select(repos.c.incomplete_since).where(repos.c.id == repo_id)
            ).scalar()
        return None if found is None else found.replace(tzinfo=found.tzinfo or UTC)

    def save_coverage(self, repo_id: str, entries: list[FileCoverage]) -> None:
        """Replace what is recorded about the files of a repository."""
        rows = [
            {
                "repo": repo_id,
                "path": entry.path,
                "tier": entry.tier.value,
                "reason": entry.reason.value if entry.reason else None,
                "language": entry.language,
                "adapter": entry.adapter,
                "size_bytes": entry.size_bytes,
                "sha256": entry.sha256,
                "chunks": entry.chunks,
                "masked": entry.masked,
            }
            for entry in entries
        ]
        with self._engine.begin() as connection:
            connection.execute(delete(repo_files).where(repo_files.c.repo == repo_id))
            if rows:
                connection.execute(insert(repo_files), rows)

    def coverage(self, repo_id: str) -> list[FileCoverage]:
        with self._engine.begin() as connection:
            rows = connection.execute(
                select(repo_files).where(repo_files.c.repo == repo_id).order_by(repo_files.c.path)
            ).all()
        return [
            FileCoverage(
                row.path,
                Tier(row.tier),
                Reason(row.reason) if row.reason else None,
                row.language,
                row.adapter,
                row.size_bytes,
                row.sha256,
                row.chunks,
                row.masked,
            )
            for row in rows
        ]

    def docs_files(self, repo_id: str) -> dict[str, str]:
        """{path: sha256} of the indexed files that are not in the graph: documentation and
        what is read as sections."""
        with self._engine.begin() as connection:
            rows = connection.execute(
                select(repo_files.c.path, repo_files.c.sha256).where(
                    repo_files.c.repo == repo_id,
                    repo_files.c.tier.in_([Tier.DOCS.value, Tier.SECTIONS.value]),
                )
            ).all()
        return {row.path: row.sha256 for row in rows}


# --- the settings of one repository --------------------------------------------------------------


def settings_for(base: Settings, repo: Repo) -> Settings:
    """`base` turned to one repository.

    The repository whose data folder is the general one (INDEX_DIR) keeps a file path that was set
    on its own (GRAPH_DB_PATH and the like); every other one has all its files in its own folder,
    so two repositories can never be pointed at the same file.
    """
    data = Path(repo.data_dir)
    general = data.resolve() == base.index_dir.resolve()
    update: dict[str, object] = {
        "repo_id": repo.id,
        "repo_path": Path(repo.root),
        "index_dir": data,
        "qdrant_collection": repo.collection,
        "docs_collection": repo.docs_collection,
        "sections_collection": repo.sections_collection,
        "repo_scope": repo.scope,
    }
    for name, file in DATA_FILES:
        if not (general and name in base.model_fields_set):
            update[name] = data / file
    if not (general and "ablation_collection" in base.model_fields_set):
        update["ablation_collection"] = (
            base.ablation_collection if general else f"{repo.collection}_fixed"
        )
    return base.model_copy(update=update)


def default_id(settings: Settings, registered: list[Repo]) -> str:
    """The repository that is meant when none is named: DEFAULT_REPO, else the only one."""
    if "default_repo" in settings.model_fields_set:
        return settings.default_repo
    if len(registered) == 1:
        return registered[0].id
    return settings.default_repo


def _register_default(settings: Settings, registry: Registry) -> Repo:
    """Take the repository of the settings into an empty registry, with the index it may have."""
    repo_id = (
        settings.default_repo
        if "default_repo" in settings.model_fields_set
        else id_from_name(settings.repo_path.resolve().name)
    )
    repo = new_repo(
        settings,
        repo_id,
        settings.repo_path,
        collection=settings.qdrant_collection,
        docs_collection=settings.docs_collection,
        sections_collection=settings.sections_collection,
        scope=settings.repo_scope,
        data_dir=settings.index_dir,
    )
    registry.add(repo)
    return repo


def _check_environment(settings: Settings, repo: Repo) -> None:
    """REPO_PATH, QDRANT_COLLECTION and INDEX_DIR seed the registry; afterwards they must not
    quietly mean another repository than the one that is used."""
    given = settings.model_fields_set
    wrong = None
    if "repo_path" in given and settings.repo_path.resolve() != Path(repo.root).resolve():
        wrong = ("REPO_PATH", settings.repo_path.as_posix(), repo.root)
    elif "qdrant_collection" in given and settings.qdrant_collection != repo.collection:
        wrong = ("QDRANT_COLLECTION", settings.qdrant_collection, repo.collection)
    # INDEX_DIR is the folder the data folders are in, or the data folder itself.
    elif "index_dir" in given:
        if not Path(repo.data_dir).resolve().is_relative_to(settings.index_dir.resolve()):
            wrong = ("INDEX_DIR", settings.index_dir.as_posix(), repo.data_dir)
    if wrong:
        variable, wanted, recorded = wrong
        raise RepoError(
            f"{variable} is {wanted} but the repository {repo.id!r} is registered "
            f"with {recorded}; name one with --repo, or register the other with `rag repo add`"
        )


def open_repo(
    settings: Settings, repo_id: str | None = None, *, register: bool = False
) -> Settings:
    """The settings of one repository: the one named, else the default one.

    With an empty registry the repository of the settings is registered when it has an index or a
    graph already, or when `register` says it is about to get one; otherwise the settings are
    returned as they are, so a command can say that there is no index yet.
    """
    registry = Registry.from_settings(settings)
    registered = registry.all()
    if not registered and repo_id is None:
        made = settings.manifest_path.is_file() or settings.graph_db_path.is_file()
        if not (settings.repo_path.is_dir() and (register or made)):
            return settings
        registered = [_register_default(settings, registry)]
    wanted = repo_id if repo_id is not None else default_id(settings, registered)
    repo = registry.get(wanted)
    if repo_id is None:
        _check_environment(settings, repo)
    return settings_for(settings, repo)


def index_warning(settings: Settings) -> str | None:
    """What a search or an answer of this repository must say about its index: nothing, that it
    lacks part of the repository because a run did not finish, or that it is stale."""
    if not settings.repo_id:
        return None
    since = Registry.from_settings(settings).incomplete_since(settings.repo_id)
    if since is None:
        return stale_warning(settings)
    return (
        f"the index of {settings.repo_id!r} is incomplete: an index run did not finish (the first "
        f"one began {since:%Y-%m-%d %H:%M} UTC), so results may miss code until a run succeeds"
    )
