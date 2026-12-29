"""The registry of repositories: what may be registered and what settings each one gets (S23)."""

from pathlib import Path

import pytest

from coderag.config import Settings
from coderag.coverage import Adapter, FileCoverage, Language, Reason, Tier
from coderag.repos import (
    Registry,
    RepoError,
    UnknownRepo,
    new_repo,
    open_repo,
    settings_for,
)


def _folder(tmp_path: Path, name: str) -> Path:
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture
def base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    for name in ("REPO_PATH", "INDEX_DIR", "DEFAULT_REPO", "QDRANT_COLLECTION"):
        monkeypatch.delenv(name, raising=False)
    return Settings(_env_file=None, index_dir=tmp_path / "index")


def test_a_repository_has_collections_and_a_folder_of_its_own(tmp_path, base) -> None:
    repo = new_repo(base, "lib", _folder(tmp_path, "lib"))

    chosen = settings_for(base, repo)

    assert (repo.collection, repo.docs_collection) == ("repo_lib", "repo_lib_docs")
    data = base.index_dir / "repos" / "lib"
    assert Path(repo.data_dir).resolve() == data.resolve()
    assert chosen.repo_id == "lib" and chosen.qdrant_collection == "repo_lib"
    for path in (chosen.manifest_path, chosen.graph_db_path, chosen.docs_manifest_path):
        assert path.parent.resolve() == data.resolve()
    # the caches too, although the tests' environment names files for them
    assert chosen.answer_cache_path.parent.resolve() == data.resolve()


@pytest.mark.parametrize("bad", ["", "UPPER", "../x", "a b", "-a", "a" * 65, "a.b"])
def test_an_id_cannot_leave_a_folder_or_a_url(tmp_path, base, bad) -> None:
    with pytest.raises(RepoError, match="not a repository id"):
        new_repo(base, bad, tmp_path)


def test_nothing_of_one_repository_can_be_given_to_another(tmp_path, base) -> None:
    registry = Registry.from_settings(base)
    one = new_repo(base, "one", _folder(tmp_path, "one"))
    registry.add(one)
    source = _folder(tmp_path, "two")

    for taken, message in (
        ({"collection": one.collection, "docs_collection": "x"}, "collection belongs"),
        ({"collection": one.docs_collection}, "collection belongs"),
        ({"data_dir": Path(one.data_dir)}, "data folder"),
        ({"data_dir": source / "made"}, "inside a source folder"),
    ):
        with pytest.raises(RepoError, match=message):
            registry.add(new_repo(base, "two", source, **taken))
    with pytest.raises(RepoError, match="registered already"):
        registry.add(one)
    assert [repo.id for repo in registry.all()] == ["one"]


def test_an_unknown_repository_is_said_to_be_unknown(base) -> None:
    with pytest.raises(UnknownRepo, match="nowhere"):
        Registry.from_settings(base).get("nowhere")


def test_an_empty_registry_takes_the_repository_that_has_an_index(tmp_path, base) -> None:
    source = _folder(tmp_path, "My Lib")
    settings = base.model_copy(update={"repo_path": source})

    assert open_repo(settings).repo_id is None  # no index: nothing to take in yet
    assert Registry.from_settings(settings).all() == []

    settings.graph_db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.graph_db_path.write_bytes(b"")
    chosen = open_repo(settings)

    (repo,) = Registry.from_settings(settings).all()
    assert repo.id == chosen.repo_id == "my-lib"
    assert repo.collection == settings.qdrant_collection
    assert chosen.graph_db_path.resolve() == settings.graph_db_path.resolve()


def test_the_environment_cannot_quietly_mean_another_repository(
    tmp_path, base, monkeypatch
) -> None:
    open_repo(base.model_copy(update={"repo_path": _folder(tmp_path, "first")}), register=True)
    monkeypatch.setenv("REPO_PATH", str(_folder(tmp_path, "second")))
    settings = Settings(_env_file=None, index_dir=base.index_dir)

    with pytest.raises(RepoError, match="REPO_PATH"):
        open_repo(settings)
    assert open_repo(settings, "first").repo_path.name == "first"  # named: no doubt


def test_a_collection_that_is_not_the_one_of_the_repository_is_refused(
    tmp_path, base, monkeypatch
) -> None:
    open_repo(base.model_copy(update={"repo_path": _folder(tmp_path, "first")}), register=True)
    monkeypatch.setenv("QDRANT_COLLECTION", "another")
    settings = Settings(_env_file=None, index_dir=base.index_dir)

    with pytest.raises(RepoError, match="QDRANT_COLLECTION"):
        open_repo(settings)


def test_the_default_is_the_only_repository_or_the_one_named(tmp_path, base) -> None:
    registry = Registry.from_settings(base)
    registry.add(new_repo(base, "one", _folder(tmp_path, "one")))
    assert open_repo(base).repo_id == "one"

    registry.add(new_repo(base, "two", _folder(tmp_path, "two")))
    with pytest.raises(UnknownRepo, match="fastapi"):
        open_repo(base)
    chosen = open_repo(base.model_copy(update={"default_repo": "two"}), "one")
    assert chosen.repo_id == "one"


def test_coverage_is_kept_per_repository_and_replaced(base) -> None:
    registry = Registry.from_settings(base)
    docs = FileCoverage(
        "README.md",
        Tier.DOCS,
        language=Language.MARKDOWN,
        adapter=Adapter.MARKDOWN_SECTIONS,
        size_bytes=3,
        sha256="a" * 64,
        chunks=2,
    )
    skipped = FileCoverage("x.bin", Tier.EXCLUDED, Reason.UNSUPPORTED_LANGUAGE)

    registry.save_coverage("one", [docs, skipped])
    registry.save_coverage("two", [skipped])

    assert registry.coverage("one") == [docs, skipped]
    assert registry.docs_files("one") == {"README.md": "a" * 64}
    assert registry.docs_files("two") == {}
    registry.save_coverage("one", [skipped])
    assert registry.coverage("one") == [skipped]
