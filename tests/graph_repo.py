"""A small repository with a symbol graph that is known exactly (used by the graph tests).

It has re-exports, relative and aliased imports, inheritance across files, self and super
calls, standard library and external calls, a route with dependencies, and two files that
both define an alias called SessionDep for different dependencies.
"""

from pathlib import Path

FILES: dict[str, str] = {
    "pkg/__init__.py": """\
from .core import Base, make
from . import helpers
""",
    "pkg/core.py": '''\
"""Core classes."""

import json

from .helpers import shout as loud


class Base:
    """The base."""

    def run(self):
        return self.prepare()

    def prepare(self):
        return loud("base")


class Child(Base):
    def prepare(self):
        super().prepare()
        return json.dumps({})

    def go(self):
        self.run()
        return len([])


def make():
    return Child()
''',
    "pkg/helpers.py": """\
def shout(text):
    return text.upper()


def whisper(text):
    return shout(text)
""",
    "app/__init__.py": "",
    "app/deps.py": """\
from typing import Annotated

from fastapi import Depends


def get_session():
    return object()


SessionDep = Annotated[object, Depends(get_session)]
""",
    "app/other_deps.py": """\
from typing import Annotated

from fastapi import Depends


def get_other():
    return object()


SessionDep = Annotated[object, Depends(get_other)]
""",
    "app/main.py": """\
import os

import pkg.helpers as h
from fastapi import Depends, FastAPI
from pkg import make
from pkg.core import Child

from . import other_deps
from .deps import SessionDep, get_session

app = FastAPI()


def local_helper():
    return h.whisper(os.getcwd())


class Local(Child):
    def go(self):
        super().go()
        return make()


@app.get("/items")
def read_items(session: SessionDep, db=Depends(get_session), other=Depends(missing)):
    return local_helper()


@app.get("/other")
def read_other(session: other_deps.SessionDep):
    return session.close()
""",
    "tests/test_main.py": """\
from fastapi import Depends, FastAPI

from app.main import read_items


def test_read():
    assert read_items(None) is None


def test_nested():
    app = FastAPI()

    def dep():
        return 1

    @app.get("/nested")
    def nested(value=Depends(dep)):
        return value
""",
}


def write_repo(root: Path) -> Path:
    """Write the repository under root and return root."""
    for path, text in FILES.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    return root
