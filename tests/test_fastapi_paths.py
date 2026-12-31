"""The whole paths of FastAPI routes: prefixes of routers, of includes and of mounts (S30)."""

from coderag.adapters.contract import Project, ReadOptions
from coderag.adapters.python.adapter import PythonAdapter
from coderag.adapters.records import Endpoint, Fact, Mount, final_endpoints

OPTIONS = ReadOptions(4_000)


def linked(files: dict[str, str]) -> tuple[Fact, ...]:
    adapter = PythonAdapter()
    readings = [adapter.read(text.encode(), path, OPTIONS) for path, text in files.items()]
    return adapter.link(Project(readings)).facts


def served(files: dict[str, str]) -> list[str]:
    """Every endpoint as "METHOD path handler", with "..." before a path that is not whole."""
    return sorted(
        f"{e.method} {'' if e.prefix_complete else '...'}{e.path.template} {e.handler.name}"
        for e in final_endpoints(linked(files))
    )


USERS = """\
from fastapi import APIRouter

router = APIRouter(prefix="/users")


@router.get("")
def list_users(): ...


@router.get("/{user_id}")
def read_user(user_id: int): ...
"""


def test_the_prefixes_of_all_routers_on_the_way_are_put_together():
    files = {
        "app/main.py": (
            "from fastapi import FastAPI\n"
            "from app.api import api\nfrom app.config import settings\n\n"
            "app = FastAPI()\napp.include_router(api, prefix=settings.API_PREFIX)\n"
        ),
        "app/config.py": (
            "from pydantic_settings import BaseSettings\n\n\n"
            'class Settings(BaseSettings):\n    API_PREFIX: str = "/api/v1"\n\n\n'
            "settings = Settings()\n"
        ),
        "app/api.py": (
            "from fastapi import APIRouter\nfrom app.routes import users\n\n"
            'api = APIRouter(prefix="/people")\napi.include_router(users.router, tags=["users"])\n'
        ),
        "app/routes/users.py": USERS,
    }

    assert served(files) == [
        "GET /api/v1/people/users list_users",
        "GET /api/v1/people/users/{} read_user",
    ]


def test_what_a_route_and_its_whole_path_say():
    main = (
        "from fastapi import FastAPI\nfrom users import router\n\n\n"
        "def create_app():\n    app = FastAPI()\n"
        '    app.include_router(router, prefix="/api")\n    return app\n'
    )
    facts = linked({"main.py": main, "users.py": USERS})
    [written] = [e for e in facts if isinstance(e, Endpoint) and e.path.raw == "/{user_id}"]
    [whole] = [e for e in facts if isinstance(e, Endpoint) and written.id in e.derived_from]
    [mount] = [f for f in facts if isinstance(f, Mount)]

    assert not written.prefix_complete and not written.derived_from
    assert whole.path.raw == "/api/users/{user_id}" and whole.path.params == ("user_id",)
    assert whole.prefix_complete and whole.derived_from == (written.id, "main.py::create_app")
    assert (whole.location, whole.owner, whole.handler) == (
        written.location,
        "users.py::read_user",
        written.handler,
    )
    assert (mount.prefix.raw, mount.target.name, mount.group.name) == ("/api", "router", "app")
    assert mount.owner == "main.py::create_app" and mount.location.start_line == 7


def test_routers_in_a_loop():
    main = """\
from fastapi import FastAPI
from routes import users, items, jobs

app = FastAPI()
for module in (users, items):
    app.include_router(module.router, prefix="/api")
for router, prefix in [(jobs.router, "/jobs"), (jobs.admin, f"/{jobs.NAME}/admin")]:
    app.include_router(router, prefix=prefix)
"""
    one = 'from fastapi import APIRouter\n\n{} = APIRouter()\n\n\n@{}.get("/{}")\ndef {}(): ...\n'
    files = {
        "main.py": main,
        "routes/__init__.py": "",
        "routes/users.py": USERS,
        "routes/items.py": one.format("router", "router", "items", "read_items"),
        "routes/jobs.py": one.format("router", "router", "all", "read_jobs")
        + 'NAME = "queue"\nadmin = APIRouter()\n\n\n@admin.post("/stop")\ndef stop(): ...\n',
    }

    assert served(files) == [
        "GET /api/items read_items",
        "GET /api/users list_users",
        "GET /api/users/{} read_user",
        "GET /jobs/all read_jobs",
        "POST /queue/admin/stop stop",
    ]


def test_a_router_that_is_included_twice_has_two_paths():
    main = """\
from fastapi import FastAPI
from users import router

app = FastAPI()
app.include_router(router, prefix="/v1")
app.include_router(router, prefix="/v2")
"""
    found = served({"main.py": main, "users.py": USERS})

    assert found == [
        f"GET /{v}/users{e}" for v in ("v1", "v2") for e in (" list_users", "/{} read_user")
    ]


def test_a_router_that_is_included_nowhere_has_no_whole_path():
    assert served({"users.py": USERS}) == ["GET .../users list_users", "GET .../users/{} read_user"]


def test_an_unknown_beginning_leaves_the_rest_of_the_path():
    main = """\
import os

from fastapi import FastAPI
from users import router

app = FastAPI()
app.include_router(router, prefix=os.environ["PREFIX"] + "/v1")
"""
    found = served({"main.py": main, "users.py": USERS})

    assert found == ["GET .../v1/users list_users", "GET .../v1/users/{} read_user"]


def test_the_ways_a_setting_is_written():
    config = """\
import os
from dataclasses import dataclass, field

from pydantic import BaseModel, Field


class Prefixes(BaseModel):
    users: str = "/from-a-model"
    jobs: str = Field(default="/from-a-field", alias="JOBS")


class Settings(BaseModel):
    prefixes: Prefixes = Prefixes()
    other: Prefixes = Prefixes(users="/given")
    version: int = 2

    @property
    def path(self) -> str:
        return f"/v{self.version}"


FROM_ENVIRONMENT = os.getenv("PREFIX", "/from-the-environment").rstrip("/")
OR = os.getenv("OR") or "/or"


def get_settings() -> Settings:
    return Settings()
"""
    names = [
        "get_settings().prefixes.users",
        "get_settings().prefixes.jobs",
        "get_settings().other.users",
        "get_settings().path",
        "config.FROM_ENVIRONMENT",
        "config.OR",
    ]
    main = "from fastapi import FastAPI\nimport config\nfrom config import get_settings\n"
    main += "from things import router\n\napp = FastAPI()\n"
    main += "".join(f"app.include_router(router, prefix={name})\n" for name in names)
    things = "from fastapi import APIRouter\n\nrouter = APIRouter()\n\n\n"
    things += '@router.get("/x")\ndef x(): ...\n'

    assert served({"main.py": main, "config.py": config, "things.py": things}) == [
        "GET /from-a-field/x x",
        "GET /from-a-model/x x",
        "GET /from-the-environment/x x",
        "GET /given/x x",
        "GET /or/x x",
        "GET /v2/x x",
    ]


def test_a_function_that_makes_a_router_makes_one_for_each_call():
    crud = """\
from fastapi import APIRouter


def crud(name: str, tag="x"):
    router = APIRouter(prefix="/" + name)

    @router.get("/{id}")
    def read(id: int): ...

    return router
"""
    main = """\
from fastapi import FastAPI
from crud import crud

app = FastAPI()
users = crud("users")
app.include_router(users)
app.include_router(crud(name="items"), prefix="/api")
"""
    found = served({"main.py": main, "crud.py": crud})

    assert found == ["GET /api/items/{} read", "GET /users/{} read"]


def test_an_application_that_is_handed_to_a_function():
    routes = """\
from fastapi import FastAPI
from users import router


def register(app, prefix="/api"):
    app.include_router(router, prefix=prefix)


def extend(app: FastAPI) -> None:
    app.include_router(router, prefix="/typed")


def unknown(app):
    app.include_router(router, prefix="/lost")
"""
    main = """\
from fastapi import FastAPI
from routes import register

inner = FastAPI()
register(inner)
app = FastAPI()
app.mount("/inner", inner)
"""
    found = served({"main.py": main, "routes.py": routes, "users.py": USERS})

    # Nobody calls `extend`: what is given to it is an application by its type.
    assert found == [
        "GET /inner/api/users list_users",
        "GET /inner/api/users/{} read_user",
        "GET /typed/users list_users",
        "GET /typed/users/{} read_user",
    ]


def test_routes_that_are_added_by_a_call():
    main = """\
from fastapi import FastAPI
from handlers import health, stream

app = FastAPI()
HEALTH = "/health"


@app.get(HEALTH + "/live")
def live(): ...


for path in ("/a", "/b"):
    app.router.add_api_route(path, health, methods=["GET", "HEAD"])
app.add_api_websocket_route("/ws", stream)
app.add_api_route(HEALTH, endpoint=health)
"""
    files = {"main.py": main, "handlers.py": "def health(): ...\n\n\ndef stream(): ...\n"}
    [added] = [e for e in final_endpoints(linked(files)) if e.path.raw == "/health"]

    assert served(files) == [
        "GET /a health",
        "GET /b health",
        "GET /health health",
        "GET /health/live live",
        "HEAD /a health",
        "HEAD /b health",
        "WEBSOCKET /ws stream",
    ]
    assert added.handler.target == "handlers.py::health" and added.location.start_line == 15
    assert added.derived_from == ("main.py::<module>",)


def test_a_router_that_an_object_holds():
    api = """\
from fastapi import APIRouter


class UserApi:
    def __init__(self, service, prefix="/none"):
        self.service = service
        self.router = APIRouter(prefix=prefix)
        self._register()

    def _register(self):
        self.router.add_api_route("/{user_id}", self.read, methods=["GET"])

        @self.router.post("")
        def create(): ...

    def read(self, user_id: int): ...
"""
    main = """\
from fastapi import FastAPI
from api import UserApi

app = FastAPI()
users = UserApi(object(), prefix="/users")
app.include_router(users.router, prefix="/api")
"""
    found = served({"main.py": main, "api.py": api})

    assert found == ["GET /api/users/{} self.read", "POST /api/users create"]


def test_a_name_that_is_set_again_has_the_value_of_its_place():
    main = """\
from fastapi import FastAPI

app = FastAPI()


@app.get("/first")
def first(): ...


outer = FastAPI()
outer.mount("/old", app)
app = FastAPI()


@app.get("/second")
def second(): ...
"""
    assert served({"main.py": main}) == ["GET /old/first first", "GET /second second"]


def test_a_value_that_depends_on_a_condition_is_not_guessed():
    main = """\
from fastapi import FastAPI
from users import router

app = FastAPI()
prefix = "/api"
if app.debug:
    prefix = "/debug"
app.include_router(router, prefix=prefix)
"""
    found = served({"main.py": main, "users.py": USERS})

    assert found == ["GET .../users list_users", "GET .../users/{} read_user"]


def test_what_a_test_puts_together_is_not_what_is_served():
    test = """\
from fastapi import FastAPI
from users import router

app = FastAPI()
app.include_router(router, prefix="/test")


@app.get("/only-here")
def only_here(): ...
"""
    main = "from fastapi import FastAPI\nfrom users import router\n\napp = FastAPI()\n"
    main += 'app.include_router(router, prefix="/api")\n'
    found = served({"main.py": main, "users.py": USERS, "tests/test_users.py": test})

    assert found == [
        "GET /api/users list_users",
        "GET /api/users/{} read_user",
        "GET /only-here only_here",
    ]


def test_routers_in_a_ring_and_files_that_import_each_other():
    a = """\
from fastapi import APIRouter
from b import other, ghost

router = APIRouter(prefix="/a")
router.include_router(other)


@router.get("/x")
def x(): ...
"""
    b = """\
from fastapi import APIRouter
from a import router, ghost

other = APIRouter(prefix="/b")
other.include_router(router)
ghost.include_router(router)
"""
    found = served({"a.py": a, "b.py": b})

    assert found and all(line.startswith("GET ...") for line in found)  # no application serves it


def test_the_routes_of_another_framework_get_no_whole_path():
    app = """\
from flask import Blueprint, Flask

app = Flask(__name__)
pages = Blueprint("pages", __name__, url_prefix="/pages")
app.register_blueprint(pages)


@app.get("/")
def home(): ...


@pages.get("/about")
def about(): ...
"""
    facts = linked({"app.py": app})

    assert served({"app.py": app}) == ["GET .../ home", "GET .../about about"]
    assert not [f for f in facts if f.derived_from]


def test_a_folder_that_has_the_name_of_the_library():
    main = "from fastapi import FastAPI\nfrom app.users import router\n\napp = FastAPI()\n"
    main += 'app.include_router(router, prefix="/api")\n'
    found = served({"fastapi/app/main.py": main, "fastapi/app/users.py": USERS})

    assert found == ["GET /api/users list_users", "GET /api/users/{} read_user"]
