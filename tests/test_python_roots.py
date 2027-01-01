"""Python code that is started from a folder of the repository and not from its root (S30)."""

from coderag.adapters.contract import Links, Project, ReadOptions
from coderag.adapters.python.adapter import PythonAdapter
from coderag.adapters.records import ReferenceKind

OPTIONS = ReadOptions(4_000)


def linked(files: dict[str, str]) -> Links:
    adapter = PythonAdapter()
    return adapter.link(Project([adapter.read(t.encode(), p, OPTIONS) for p, t in files.items()]))


def imported(links: Links, path: str) -> dict[str, str | None]:
    """The file each name of a file is imported from."""
    return {row.name: row.target_path for row in links.imports if row.path == path}


def called(links: Links, path: str) -> dict[str, str | None]:
    calls = (r for r in links.references if r.kind is ReferenceKind.CALL)
    return {r.text: r.ref.target or r.ref.external for r in calls if r.owner.startswith(f"{path}:")}


BACKEND = {
    "backend/app/main.py": (
        "import app.jobs\nfrom redis import Redis\n\nfrom app.core.db import connect\n"
        "from app.services import users\n\n\n"
        "def start():\n    connect()\n    users.find()\n    app.jobs.run()\n    return Redis()\n"
    ),
    "backend/app/core/__init__.py": "",
    "backend/app/core/db.py": "def connect(): ...\n",
    "backend/app/jobs.py": "def run(): ...\n",
    "backend/app/redis.py": "def cache(): ...\n",  # beside the file that imports the library
    "backend/app/services/users.py": "from app.core import db\n\n\ndef find():\n    db.connect()\n",
    "tools/release.py": "def run(): ...\n",
}


def test_the_imports_of_a_folder_lead_to_its_files():
    links = linked(BACKEND)

    assert imported(links, "backend/app/main.py") == {
        "app": "backend/app/jobs.py",
        "connect": "backend/app/core/db.py",
        "users": "backend/app/services/users.py",  # of a folder without an __init__.py
        "Redis": None,
    }
    assert called(links, "backend/app/main.py") == {
        "connect": "backend/app/core/db.py::connect",
        "users.find": "backend/app/services/users.py::find",
        "app.jobs.run": "backend/app/jobs.py::run",
        "Redis": "redis.Redis",
    }
    assert called(links, "backend/app/services/users.py") == {
        "db.connect": "backend/app/core/db.py::connect"
    }
    modules = {row.written: row.module for row in links.imports if row.path.endswith("main.py")}
    assert modules["app.core.db"] == "backend.app.core.db" and modules["redis"] == "redis"


def test_two_programs_of_one_repository_keep_to_themselves():
    main = "from app.db import connect\n\n\ndef start():\n    connect()\n"
    code = {"main": main, "db": "def connect(): ...\n"}
    links = linked({f"{of}/app/{n}.py": t for of in ("api", "jobs") for n, t in code.items()})

    assert called(links, "api/app/main.py") == {"connect": "api/app/db.py::connect"}
    assert called(links, "jobs/app/main.py") == {"connect": "jobs/app/db.py::connect"}


def test_examples_do_not_change_what_the_rest_is_called():
    """The package of an example is found from its folder, but the root explains no less there."""
    links = linked(
        {
            "tool/__init__.py": "def run(): ...\n",
            "examples/shop/shop/cli.py": "import tool\nfrom tool import run\n",
            "examples/shop/shop/pay.py": "import tool\nfrom shop.cli import run\n",
        }
    )

    assert imported(links, "examples/shop/shop/pay.py") == {"tool": "tool/__init__.py", "run": None}


def helped(tests: int) -> dict[str, str]:
    """A program and tests of it that also import a file beside them."""
    test = "from app.db import connect\nfrom app import main\nfrom helpers import make\n"
    return {
        "backend/app/db.py": "def connect(): ...\n",
        "backend/app/main.py": "from app.db import connect\n",
        "backend/tests/helpers.py": "def make(): ...\n",
    } | {f"backend/tests/test_{number}.py": test for number in range(tests)}


def test_a_second_folder_counts_when_three_files_need_it():
    needed, coincidence = linked(helped(3)), linked(helped(2))

    assert imported(needed, "backend/tests/test_1.py") == {
        "connect": "backend/app/db.py",
        "main": "backend/app/main.py",
        "make": "backend/tests/helpers.py",
    }
    assert imported(coincidence, "backend/tests/test_1.py")["make"] is None


def test_a_file_does_not_import_itself():
    links = linked({"app/setup/fastapi.py": "from fastapi import FastAPI\n\napp = FastAPI()\n"})

    [row] = links.imports
    assert (row.module, row.target_path) == ("fastapi", None)
