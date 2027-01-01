"""The adapter of TypeScript and JavaScript (S28): the contract, and what it reads and ties."""

import pytest
from adapter_contract import OPTIONS, AdapterContract

from coderag.adapters.basic.adapter import BASIC
from coderag.adapters.contract import Project
from coderag.adapters.records import ApiCall, Mount, Proxy, UiRoute, UiUnit, final_calls
from coderag.adapters.registry import (
    TYPESCRIPT,
    Layer,
    adapter_for,
    config_reading,
    link_all,
    projects_of,
    reader_for,
)
from coderag.adapters.typescript.adapter import TypeScriptAdapter
from coderag.adapters.typescript.evaluate import Evaluator
from coderag.adapters.typescript.modules import Modules, read_json
from coderag.adapters.typescript.routes import next_path, url_path

CLIENT = """import axios from "axios";
import { API_URL } from "./config";

export const http = axios.create({ baseURL: API_URL });
export const local = axios.create({ baseURL: "/local" });

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const answer = await fetch(`${API_URL}${path}`, { ...init, credentials: "include" });
  return answer.json();
}
"""
API = """import { http, request } from "./client";

export interface User extends Named { id: string }
interface Named { name: string }

export const users = {
  list: () => http.get<User[]>("/users"),
  one: (id: string) => request<User>(`/users/${id}`),
  async save(id: string | null, user: User) {
    const url = id ? `/users/${id}` : "/users";
    const method = id ? "PUT" : "POST";
    return request<User>(url, { method, body: JSON.stringify(user) });
  },
};

export function useUsers() {
  return { users, reload: users.list, missing: gone.there };
}
"""
PAGE = """import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useUsers, users } from "@/api/users";
import { nowhere } from "./nowhere";

/** One line of the list. */
function Row({ user }) {
  return <li>{user.name}</li>;
}

export default function UserList({ onPick }: { onPick: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const { reload } = useUsers();
  const answer = useQuery({ queryKey: ["users"], queryFn: users.list });
  useEffect(() => {
    reload();
    fetch("/health");
    nowhere();
    onPick("1");
    setOpen(true);
    window.scrollTo(0, 0);
  }, [reload, onPick]);
  return (
    <ul>
      {answer.data.map((user) => (
        <Row key={user.id} user={user} onClick={() => users.save(null, user)} />
      ))}
    </ul>
  );
}
"""
APP = """import { lazy } from "react";
import { Route, Routes } from "react-router-dom";
import { widget } from "./widget";

const Users = lazy(() => import("@/pages/UserList"));

export const App = () => (
  <Routes>
    <Route path="/users" element={<Users />}>
      <Route path=":id" element={<Missing />} />
    </Route>
  </Routes>
);

export const load = (name) => widget.get("/widgets/" + name);
"""
SAMPLE = {
    "web/src/api/config.ts": 'export const API_URL = import.meta.env.API || "http://localhost:5000/api";\n',
    "web/src/api/client.ts": CLIENT,
    "web/src/api/users.ts": API,
    "web/src/pages/UserList.tsx": PAGE,
    "web/src/App.jsx": APP,
    "web/vite.config.ts": 'export default { server: { proxy: { "/api": "http://h:1" } } };\n',
    "server/users.ts": 'export const all = (db) => db.query("SELECT * FROM users");\n',
}

AXIOS = 'import axios from "axios";\n'


def read(files, configs=None):
    readings = [TYPESCRIPT.read(text.encode(), path, OPTIONS) for path, text in files.items()]
    return [*readings, *(config_reading(p, t.encode()) for p, t in (configs or {}).items())]


def linked(files, configs=None):
    return link_all(read(files, configs))


def calls(files, configs=None):
    """(line, method, path, host) of the calls that count."""
    return [
        (c.location.start_line, c.method, c.path and c.path.template, c.host)
        for c in final_calls(linked(files, configs).facts)
    ]


def addresses(files):
    """(line, what is asked for, and what can be asked for instead) of the calls that count."""

    def said(one):
        return f"{one.method} {one.host or ''}{one.path.template if one.path else None}"

    found = final_calls(linked(files).facts)
    return sorted((c.location.start_line, said(c), *map(said, c.candidates)) for c in found)


def one_call(source):
    return calls({"a.ts": source})[-1][1:]


class TestTypeScript(AdapterContract):
    make = TypeScriptAdapter
    files = SAMPLE
    edit = (
        "web/src/api/config.ts",
        'export const API_URL = "http://localhost:5000/v2";\n',
    )
    derives = True


# --- its place among the readers ------------------------------------------------------------------


def test_it_reads_the_wide_scope_and_never_the_narrow_one():
    for path in ("a.ts", "b.tsx", "c.js", "d.jsx", "e.mjs", "f.cts"):
        assert reader_for(path) == (Layer.ADAPTER, TYPESCRIPT)
        assert adapter_for(path) is None
    assert reader_for("a.vue")[0] is Layer.SECTIONS


@pytest.mark.parametrize("path", SAMPLE)
def test_the_chunks_are_those_of_the_basic_reader(path):
    source = SAMPLE[path].encode()
    basic = next(reader for reader in BASIC if reader.claims(path)).read(source, path, OPTIONS)
    reading = TYPESCRIPT.read(source, path, OPTIONS)

    plain = [{**dict_of(chunk), "facts": ()} for chunk in reading.chunks]
    assert plain == [dict_of(chunk) for chunk in basic.chunks]
    kept = reading.notes["basic"]
    assert (kept.symbols, kept.references) == (basic.symbols, basic.references)
    assert reading.symbols[: len(basic.symbols)] == basic.symbols


def dict_of(chunk):
    return {name: getattr(chunk, name) for name in type(chunk).__slots__}


# --- symbols and names ----------------------------------------------------------------------------


def test_the_functions_of_an_object_are_symbols_that_stand_in_the_chunk_around_them():
    reading = TYPESCRIPT.read(API.encode(), "a.ts", OPTIONS)
    held = {s.qualname: s for s in reading.symbols if s.held_in is not None}

    assert list(held) == ["users.list", "users.one", "users.save"]
    save = held["users.save"]
    assert (save.start_line, save.end_line, save.chunk_id) == (9, 13, None)
    around = next(chunk for chunk in reading.chunks if chunk.id == save.held_in)
    assert around.start_line <= 9 <= around.end_line and around.qualname is None


def ends(files, configs=None):
    """{(file::owner, text): where it leads} of the calls and of what is passed on."""
    return {
        (r.owner.rpartition("/")[2], r.text): r.ref.target.rpartition("/")[2]
        if r.ref.target
        else r.ref.external or r.ref.resolution
        for r in linked(files, configs).references
    }


def test_a_name_leads_through_imports_hooks_and_objects():
    config = {
        "web/package.json": '{"name": "web"}',
        "web/tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}',
    }
    found = ends(SAMPLE, config)
    page = "UserList.tsx::UserList"

    assert found[page, "useUsers"] == "users.ts::useUsers"
    assert found[page, "reload"] == "users.ts::users.list"  # through what the hook returns
    assert found[page, "users.list"] == "users.ts::users.list"  # handed to useQuery
    assert found[page, "users.save"] == "users.ts::users.save"
    assert found[page, "Row"] == "UserList.tsx::Row"
    assert found[page, "useQuery"] == "@tanstack/react-query.useQuery"
    assert found[page, "nowhere"] == "import"
    assert found[page, "onPick"] == "local"
    assert found[page, "setOpen"] == "other"
    assert found[page, "window.scrollTo"] == found[page, "fetch"] == "builtin"
    assert found["App.jsx::App", "Users"] == page  # lazy(() => import(...))
    assert found["users.ts::users.list", "http.get"] == "axios.get"
    assert found["users.ts::User", "Named"] == "users.ts::Named"


def test_a_name_leads_through_re_exports_classes_and_commonjs():
    files = {
        "lib/index.ts": 'export * from "./a";\nexport { b as c } from "./b";\n'
        'export { default as Store } from "./store";\n',
        "lib/a.ts": "export function a() {}\n",
        "lib/b.ts": "export const b = () => 1;\n",
        "lib/store.ts": "class Base {\n  open() {}\n  shut() {}\n}\n"
        "export default class Store extends Base {\n  load() { return this.open(); }\n}\n",
        "lib/old.js": 'const x = require("./plain");\nfunction run() { x.go(); }\n',
        "lib/plain.js": "function go() {}\nmodule.exports = { go };\n",
        "use.ts": 'import * as lib from "./lib";\nimport { c, Store } from "./lib";\n'
        "function use() { lib.a(); c(); const s = new Store(); s.load(); s.open(); }\n",
    }
    found = ends(files)

    assert found["use.ts::use", "lib.a"] == "a.ts::a"
    assert found["use.ts::use", "c"] == "b.ts::b"
    assert found["use.ts::use", "Store"] == "store.ts::Store"
    assert found["use.ts::use", "s.load"] == "store.ts::Store.load"
    assert found["use.ts::use", "s.open"] == "store.ts::Base.open"
    assert found["store.ts::Store.load", "this.open"] == "store.ts::Base.open"
    assert found["old.js::run", "x.go"] == "plain.js::go"


def test_what_is_made_by_a_call_is_found_by_its_name():
    files = {
        "store.ts": 'import { create } from "zustand";\n'
        "export const useCart = create((set) => ({ add: () => set({}) }));\n",
        "a.tsx": 'import { useCart } from "./store";\nexport function A() { return useCart(); }\n',
    }
    assert ends(files)["a.tsx::A", "useCart"] == "store.ts::useCart"


# --- project units --------------------------------------------------------------------------------


def units_of(files, configs):
    return [
        (unit.root, unit.manifest, sorted(r.path for r in unit.readings))
        for adapter, unit in projects_of(read(files, configs))
        if adapter is TYPESCRIPT
    ]


def test_every_package_json_is_a_unit_of_its_own():
    files = dict.fromkeys(("web/a.ts", "api/src/b.ts", "tools/c.ts"), "export const x = 1;\n")
    configs = {"web/package.json": "{}", "api/package.json": "{}"}

    assert units_of(files, configs) == [
        ("", None, ["tools/c.ts"]),
        ("api", "api/package.json", ["api/src/b.ts"]),
        ("web", "web/package.json", ["web/a.ts"]),
    ]


def test_packages_of_a_workspace_and_files_that_import_each_other_are_one_unit():
    files = {
        "apps/web/a.ts": 'import { b } from "@shop/shared";\nb();\n',
        "packages/shared/src/index.ts": "export function b() {}\n",
        "one/c.ts": 'import { d } from "../two/d";\nd();\n',
        "two/d.ts": "export function d() {}\n",
    }
    configs = {
        "package.json": '{"workspaces": ["apps/*", "packages/*"]}',
        "apps/web/package.json": "{}",
        "packages/shared/package.json": '{"name": "@shop/shared"}',
        "one/package.json": "{}",
        "two/package.json": "{}",
    }

    assert [(root, paths) for root, _, paths in units_of(files, configs)] == [
        ("", ["apps/web/a.ts", "packages/shared/src/index.ts"]),
        ("one", ["one/c.ts", "two/d.ts"]),
    ]
    found = ends(files, configs)
    assert found["a.ts::<module>", "b"] == "index.ts::b"
    assert found["c.ts::<module>", "d"] == "d.ts::d"


def test_a_package_of_the_repository_that_another_one_names_is_of_its_unit():
    files = {
        "web/a.ts": 'import { go } from "@x/api";\n\ngo("/a");\n',
        "packages/api/src/index.ts": "export const go = (path) => fetch(`/api${path}`);\n",
        "other/b.ts": "fetch('/b');\n",
    }
    configs = {
        "web/package.json": '{"name": "web", "dependencies": {"@x/api": "workspace:*"}}',
        "packages/api/package.json": '{"name": "@x/api"}',
        "other/package.json": '{"name": "other"}',
    }

    assert [(root, paths) for root, _, paths in units_of(files, configs)] == [
        ("other", ["other/b.ts"]),
        ("web", ["packages/api/src/index.ts", "web/a.ts"]),
    ]
    assert (3, "GET", "/api/a", None) in calls(files, configs)


def test_a_configuration_may_have_comments_and_commas_and_say_nothing():
    text = '{\n  // paths\n  "a": "http://x", /* b */\n  "c": [1, 2,],\n}'
    assert read_json(text) == {"a": "http://x", "c": [1, 2]}
    assert read_json("{") == read_json("[1]") == read_json("") == {}


@pytest.mark.parametrize(
    ("configs", "module", "leads"),
    [
        (
            {"tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["src/*"]}}}'},
            "@/a",
            "src/a.ts",
        ),
        (
            {
                "tsconfig.json": '{"references": [{"path": "./tsconfig.app.json"}]}',
                "tsconfig.app.json": '{"compilerOptions": {"paths": {"#x/*": ["./src/x/*"]}}}',
            },
            "#x/b",
            "src/x/b.tsx",
        ),
        (
            {
                "tsconfig.json": '{"extends": "./base.tsconfig"}',
                "base.tsconfig.json": "{}",
                "conf/tsconfig.json": "{}",
            },
            "@/a",
            "src/a.ts",
        ),
        ({"jsconfig.json": '{"compilerOptions": {"baseUrl": "src"}}'}, "x/b", "src/x/b.tsx"),
        ({"package.json": "{}"}, "~/x", "src/x/index.js"),
        ({}, "./src/a.js", "src/a.ts"),
        ({}, "../outside", None),
        ({}, "@/none", None),
    ],
)
def test_where_a_module_leads(configs, module, leads):
    modules = Modules(("main.ts", "src/a.ts", "src/x/b.tsx", "src/x/index.js"), configs)
    found = modules.of("main.ts", module)
    assert (found.path, found.package) == (leads, None)


def test_a_module_that_is_no_file_is_a_package():
    modules = Modules(("main.ts",), {})
    assert modules.of("main.ts", "@scope/kit/sub").package == "@scope/kit"
    assert modules.of("main.ts", "node:fs/promises").package == "fs"


# --- fields with a type ---------------------------------------------------------------------------

REPOS = {
    "domain/repo.ts": """
export interface Reader<T> { find(id: string): Promise<T>; }
export interface UserRepo extends Reader<User> { save(user: User): void; }
export interface OrderRepo { save(order: Order): void; }
export interface Clock { now(): Date; }
export abstract class Base {
  abstract load(): void;
  close() {}
}
""",
    "infra/pg.ts": """
import type { OrderRepo, UserRepo } from "../domain/repo";
import { Base } from "../domain/repo";
export class PgUserRepo implements UserRepo {
  find(id) {}
  save(user) {}
}
export class PgOrderRepo extends Base implements OrderRepo {
  save(order) {}
  load() {}
}
""",
    "infra/memory.ts": """
import type { OrderRepo } from "../domain/repo";
abstract class Kept {
  save(order) {}
}
export class MemoryOrderRepo extends Kept implements OrderRepo {}
""",
    "infra/mail.ts": "export class Mailer {\n  send() {}\n}\n",
    "mocks/clock.ts": """
import { Clock, OrderRepo, UserRepo } from "../domain/repo";
export class FixedClock implements Clock {
  now() {}
}
""",
    "infra/fake.ts": """
import { UserRepo } from "../domain/repo";
export class FakeUserRepo implements UserRepo {
  find(id) {}
  save(user) {}
}
""",
    "app/save.ts": """
import { Pool } from "pg";
import type { Base, Clock, OrderRepo, Reader, UserRepo } from "../domain/repo";
import { Mailer } from "../infra/mail";
export class Save {
  private readonly reader?: Reader<User>;
  private late: OrderRepo | null = null;
  constructor(
    @Inject("users") private readonly users: UserRepo,
    private orders: OrderRepo | undefined,
    private readonly base: Base,
    private readonly mailer: Mailer,
    private readonly pool: Pool,
    private readonly clock: Clock,
    private readonly anything: any,
    plain: UserRepo,
  ) { this.reader = plain; }
  run() {
    this.users.save(user);
    this.orders?.save(order);
    this.base.load();
    this.base.close();
    this.mailer.send();
    this.pool.query("select 1");
    this.clock.now();
    this.anything.save();
    this.reader.find("1");
    this.late!.save(order);
    this.users.gone();
  }
}
""",
}


def test_a_field_leads_to_the_class_behind_its_type():
    refs = {r.ref.name: r.ref for r in linked(REPOS).references if r.owner.endswith("::Save.run")}
    both = ("infra/memory.ts::Kept.save", "infra/pg.ts::PgOrderRepo.save")

    def leads(name):
        ref = refs[name]
        return ref.target or ref.external or ref.resolution, ref.candidates, ref.through

    # The one class that implements the interface; the fake one is none for this code.
    assert leads("this.users.save") == ("infra/pg.ts::PgUserRepo.save", (), None)
    assert leads("this.reader.find") == ("infra/pg.ts::PgUserRepo.find", (), None)
    # Several: all of them stay, one with the method of its own base.
    several = ("domain/repo.ts::OrderRepo", both, "implementation")
    assert leads("this.orders.save") == several
    assert leads("this.late.save") == several
    # An abstract class: what it does not have itself is in the class below it.
    assert leads("this.base.load") == ("infra/pg.ts::PgOrderRepo.load", (), None)
    assert leads("this.base.close") == ("domain/repo.ts::Base.close", (), None)
    assert leads("this.mailer.send") == ("infra/mail.ts::Mailer.send", (), None)
    assert leads("this.pool.query") == ("pg.Pool.query", (), None)
    # Only a mock implements it, the type says nothing, no class has the method.
    for name in ("this.clock.now", "this.anything.save", "this.users.gone"):
        assert leads(name) == ("local", (), None)


def test_code_of_tests_can_mean_the_classes_of_tests():
    files = {
        **REPOS,
        "tests/save.test.ts": """
import type { Clock, UserRepo } from "../domain/repo";
class Checks {
  constructor(private users: UserRepo, private clock: Clock) {}
  run() {
    this.users.save(1);
    this.clock.now();
  }
}
""",
    }
    refs = {r.ref.name: r.ref for r in linked(files).references if r.owner.endswith("Checks.run")}
    fake, real = "infra/fake.ts::FakeUserRepo.save", "infra/pg.ts::PgUserRepo.save"
    assert refs["this.users.save"].candidates == (fake, real)
    assert refs["this.clock.now"].target == "mocks/clock.ts::FixedClock.now"


def test_a_request_goes_through_a_field_with_the_type_of_a_class():
    files = {
        "api.ts": "export class Api { get(path: string) { return fetch(`/api${path}`); } }\n",
        "users.ts": 'import { Api } from "./api";\nexport class Users {\n'
        '  constructor(private api: Api) {}\n  list() { return this.api.get("/users"); }\n}\n',
    }
    assert (4, "GET", "/api/users", None) in calls(files)


# --- contexts of React ----------------------------------------------------------------------------

CONTEXTS = {
    # The context, its Provider, the hook and the component, each in a file of its own.
    "auth/context.ts": """
import { createContext } from "react";
import type { Auth } from "./types";
export const AuthContext = createContext<Auth | undefined>(undefined);
""",
    "auth/provider.tsx": """
import { useCallback, useMemo, useState } from "react";
import { api } from "../api";
import { AuthContext } from "./context";
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const login = async (name) => { setUser(await api.login(name)); };
  const logout = useCallback(async () => { await api.logout(); }, []);
  const value: Auth = { user, login, logout, refresh: api.refresh, setUser };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
""",
    "auth/use-auth.ts": """
import { useContext } from "react";
import { AuthContext } from "./context";
export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
export const useSession = () => ({ ...useAuth(), extra: true });
""",
    "api.ts": """
export const api = {
  login: (name) => fetch("/api/login", { method: "POST" }),
  logout: () => fetch("/api/logout", { method: "POST" }),
  refresh: () => fetch("/api/me"),
};
""",
    "login.tsx": """
import React, { use } from "react";
import { AuthContext } from "./auth/context";
import { useAuth, useSession } from "./auth/use-auth";
export function Login() {
  const { login, refresh: again, setUser, nothing } = useAuth();
  const auth = useAuth();
  const { logout } = React.useContext(AuthContext)!;
  const session = useSession();
  const inner = use(AuthContext);
  const submit = async () => {
    await login("a");
    again();
    setUser(null);
    nothing();
    auth.logout();
    logout();
    session.login("b");
    inner.refresh();
  };
  return <form onSubmit={submit} />;
}
""",
}


def refs_of(files, owner):
    """{name: (where it leads, candidates, how they were found)} of what one symbol uses."""
    return {
        r.ref.name: (r.ref.target or r.ref.external or r.ref.resolution, *r.ref.candidates)
        for r in linked(files).references
        if r.owner == owner
    }


def test_a_call_of_a_context_leads_to_what_its_provider_gives():
    found = refs_of(CONTEXTS, "login.tsx::Login")
    provider = "auth/provider.tsx::AuthProvider"

    # Functions written inside the component of the Provider are part of it.
    for name in ("login", "auth.logout", "logout", "session.login"):
        assert found[name] == (provider,), name
    # One that is only handed on is found where it is defined.
    assert found["again"] == found["inner.refresh"] == ("api.ts::api.refresh",)
    assert found["useAuth"] == ("auth/use-auth.ts::useAuth",)
    # What is no function of the project, or not in the context, stays open.
    assert found["setUser"] == found["nothing"] == ("instance",)


PROVIDERS = {
    "store.tsx": """
import { createContext, useContext, useReducer } from "react";
import { save as toServer } from "./server";
const Store = createContext(null);
const Other = createContext({ save: toServer });
const Inner = createContext(null);
export const StoreProvider = Store.Provider;
export const useStore = () => useContext(Store);
export const useOther = () => useContext(Other);
export const useInner = () => useContext(Inner);
""",
    "server.ts": "export function save() {}\nexport function open() {}\n",
    "one.tsx": """
import { StoreProvider } from "./store";
export function One() {
  const save = () => {};
  return <StoreProvider value={{ save, same: shared, pair: [save] }} />;
}
export function shared() {}
""",
    "two.tsx": """
import { shared } from "./one";
import { open, save } from "./server";
import { Store, StoreProvider } from "./store";
export const Two = ({ given }) => (
  <StoreProvider value={{ save, same: shared, open, given }} />
);
""",
    "page.tsx": """
import { useInner, useOther, useStore } from "./store";
export function Page() {
  const { save, same, open, given } = useStore();
  const other = useOther();
  const { deep } = useInner();
  save(); same(); open(); given(); other.save(); deep();
}
""",
}


def test_what_several_providers_give_are_all_candidates():
    found = refs_of(PROVIDERS, "page.tsx::Page")

    assert found["save"] == ("instance", "one.tsx::One", "server.ts::save")
    assert found["same"] == ("one.tsx::shared",)  # both give the same
    assert found["open"] == ("instance", "server.ts::open")  # the other one does not give it
    assert found["given"] == ("instance",)
    assert found["other.save"] == ("server.ts::save",)  # no Provider: what it is made with
    refs = {r.ref.name: r.ref for r in linked(PROVIDERS).references if r.owner == "page.tsx::Page"}
    assert refs["save"].through == refs["open"].through == "provider"
    assert refs["same"].through is None


def test_a_context_can_hold_a_list_a_function_or_what_another_context_gives():
    files = {
        "ctx.jsx": """
import * as React from "react";
import { add, run } from "./work";
export const Pair = React.createContext();
export const Run = React.createContext();
export const Outer = React.createContext();
export default React.createContext();
function usePair() { return { list: [1, add] }; }
export function App(props) {
  const pair = usePair();
  return (
    <Pair value={pair.list}>
      <Run.Provider value={run}>{props.children}</Run.Provider>
    </Pair>
  );
}
export function Shell() {
  const start = React.useContext(Run);
  return <Outer.Provider value={{ start }} />;
}
""",
        "work.js": "export function add() {}\nexport function run() {}\nexport function go() {}\n",
        "main.jsx": """
import Main from "./ctx";
import { go } from "./work";
export const Root = () => <Main.Provider value={{ go }} />;
""",
        "use.jsx": """
import { useContext } from "react";
import Main, { Outer, Pair, Run } from "./ctx";
export function Use() {
  const [first, second] = useContext(Pair);
  const run = useContext(Run);
  const outer = useContext(Outer);
  const main = useContext(Main);
  second(); first(); run(); outer.start(); main.go();
}
""",
    }
    found = refs_of(files, "use.jsx::Use")
    assert found["second"] == ("work.js::add",)
    assert found["run"] == found["outer.start"] == ("work.js::run",)
    assert found["main.go"] == ("work.js::go",)
    assert found["first"] == ("chained",)


def test_a_provider_of_tests_is_none_for_other_code():
    files = {
        **CONTEXTS,
        "test-utils/fake.tsx": """
import { AuthContext } from "../auth/context";
export function MockAuthProvider() {
  const login = () => {};
  return <AuthContext.Provider value={{ login }} />;
}
""",
        "login.test.tsx": """
import { useAuth } from "./auth/use-auth";
import { AuthContext } from "./auth/context";
function Probe() { const { login } = useAuth(); login(); }
function Around() { const login = () => {}; return <AuthContext.Provider value={{ login }} />; }
""",
    }
    real = "auth/provider.tsx::AuthProvider"
    fakes = ("login.test.tsx::Around", "test-utils/fake.tsx::MockAuthProvider")
    assert refs_of(files, "login.tsx::Login")["login"] == (real,)
    assert refs_of(files, "login.test.tsx::Probe")["login"] == ("instance", real, *fakes)


def test_contexts_that_lead_to_each_other_or_are_of_another_library_stay_open():
    files = {
        "a.tsx": """
import { createContext, useContext } from "react";
import { createContext as other } from "elsewhere";
export const A = createContext(null);
export const B = createContext(null);
export const C = other(null);
export const Self = createContext(useContext(Self));
export const Loop = () => <A.Provider value={useContext(B)} />;
export const Back = () => <B.Provider value={useContext(A)} />;
export const Foreign = () => { const go = () => {}; return <C.Provider value={{ go }} />; };
export function Use() {
  useContext(A).go();
  useContext(C).go();
  useContext(Self).go();
}
""",
    }
    found = refs_of(files, "a.tsx::Use")
    assert {name: end for name, end in found.items() if name.endswith(".go")} == {
        "useContext(A).go": ("instance",),
        "useContext(C).go": ("instance",),
        "useContext(Self).go": ("instance",),
    }


def test_a_context_changes_nothing_of_the_calls_to_an_api():
    """What comes out of a context is tied by its name only: no address is taken from there."""
    files = {
        **CONTEXTS,
        "client.tsx": """
import axios from "axios";
import { createContext, useContext } from "react";
const Api = createContext(null);
const api = axios.create({ baseURL: "/api" });
export const ApiProvider = () => <Api.Provider value={{ api, base: "/api" }} />;
export function Users() {
  const { api, base } = useContext(Api);
  api.get("/users");
  fetch(`${base}/orders`);
}
""",
    }
    assert sorted(calls(CONTEXTS)) == [
        (3, "POST", "/api/login", None),
        (4, "POST", "/api/logout", None),
        (5, "GET", "/api/me", None),
    ]
    assert sorted(calls(files))[3:] == [(9, "GET", "/users", None), (10, "GET", "/orders", None)]


# --- API calls ------------------------------------------------------------------------------------


def test_a_base_in_another_file_is_part_of_the_path():
    facts = linked(SAMPLE).facts
    host = "http://localhost:5000"
    found = {(c.location.path[8:], c.method, c.path.raw, c.host, c.client)
             for c in final_calls(facts) if c.path}  # fmt: skip

    assert found == {
        ("api/users.ts", "GET", "/api/users", host, "axios"),
        ("api/users.ts", "GET", "/api/users/{id}", host, "fetch"),
        ("api/users.ts", "PUT", "/api/users/{id}", host, "fetch"),
        ("pages/UserList.tsx", "GET", "/health", None, "fetch"),
        ("App.jsx", "GET", "/widgets/{name}", None, "unknown"),
    }
    save = next(c for c in final_calls(facts) if c.method == "PUT")
    others = [(a.method, a.path.raw, a.host, a.prefix_complete) for a in save.candidates]
    assert others == [("POST", "/api/users", host, True)]  # and no PUT /users
    mounts = {(f.target.name, f.prefix.raw) for f in facts if isinstance(f, Mount)}
    assert mounts == {("http", "/api"), ("local", "/local")}


def test_a_call_is_one_record_and_its_other_addresses_are_candidates():
    source = (
        f"{AXIOS}const save = edit ? axios.put : axios.post;\n"
        "save(edit ? `/a/${id}` : '/a');\naxios[edit ? 'put' : 'post']('/b');\n"
        "fetch(id ? `/c/${id}` : other ? `/c/${other}` : '/c', edit ? { method: how } : {});\n"
    )
    assert addresses({"a.js": source}) == [
        (3, "PUT /a/{}", "POST /a"),  # one condition turns out the same way for the whole call
        (4, "PUT /b", "POST /b"),
        # Each address once, and none that says less than another one does.
        (5, "None /c/{}", "GET /c/{}", "GET /c"),
    ]


@pytest.mark.parametrize(
    "base",
    [
        'typeof window === "undefined" ? "http://api:8000" : "/api"',
        'typeof window !== "undefined" ? "/api" : "http://api:8000"',
        '(!window ? "http://api:8000" : "/api")',
        'import.meta.env.SSR ? "http://api:8000" : "/api"',
        "onServer() ? 'http://api:8000' : '/api'",
    ],
)
def test_the_address_of_the_browser_comes_first(base):
    files = {
        "base.ts": 'const isServer = typeof window === "undefined";\n'
        f"export const onServer = () => isServer;\nexport const BASE = {base};\n",
        "use.ts": 'import { BASE } from "./base";\nfetch(`${BASE}/a`);\n',
    }
    assert addresses(files) == [(2, "GET /api/a", "GET http://api:8000/a")]


def test_the_default_of_a_parameter_is_not_all_a_function_asks_for():
    source = (
        'const load = (url = "/a") => fetch(url);\nload();\nload("/b");\n'
        'const send = (body, method = "POST") => fetch("/c", { method, body });\n'
        "const of = ({ id, kind = 'x' }) => fetch(`/d/${kind}/${id}`);\n"
    )
    assert addresses({"a.js": source}) == [
        (1, "GET /a"),  # and nothing for line 2, which does not say an address
        (3, "GET /b"),
        (4, "POST /c"),
        (5, "GET /d/x/{}", "GET /d/{}/{}"),
    ]


def test_a_method_that_is_handed_on_is_not_the_default():
    source = (
        "const api = (path, options = {}) => fetch(path, { method: options.method ?? 'GET' });\n"
        "api('/a');\n"
        "const save = ({ id, method }) => api(`/a/${id}`, { method });\n"
        "api('/b', { method: 'PUT' });\n"
    )
    assert addresses({"a.js": source})[1:] == [(2, "GET /a"), (3, "None /a/{}"), (4, "PUT /b")]


def test_a_state_is_not_its_first_value():
    source = f"""{AXIOS}export function Page() {{
  const [id, setId] = useState("");
  const [{{ kind }}, setForm] = useState({{ kind: "x" }});
  const [fixed] = useState("all");
  const [base, setBase] = useState("http://h:1/v1");
  const [api] = useState(() => axios.create({{ baseURL: "/b" }}));
  const [ready, setReady] = React.useState(false);
  const last = useRef(null);
  fetch(`/a/${{id}}/${{kind}}/b`);
  fetch(`/a/${{fixed}}`);
  fetch(`${{base}}/a`);
  api.get("/a");
  fetch(ready ? "/c" : "/d");
  fetch(`/e/${{last.current}}/f`);
}}
"""
    assert addresses({"a.jsx": source}) == [
        (10, "GET /a/{}/{}/b"),
        (11, "GET /a/all"),  # nothing sets it
        (12, "GET http://h:1/v1/a"),  # where the server is, at first
        (13, "GET /b/a"),
        (14, "GET /c", "GET /d"),
        (15, "GET /e/{}/f"),
    ]


@pytest.mark.parametrize(
    ("first", "path"),
    [("''", "/a/{}/b"), ("null", "/a/{}/b"), ("undefined", "/a/{}/b"), ("'/me'", "/a/me/b")],
)
@pytest.mark.parametrize(
    "code",
    [
        "let id = {first};\nexport const set = (v) => {{ id = v; }};\nfetch(`/a/${{id}}/b`);\n",
        "class A {{\n  id = {first};\n  set(v) {{ this.id = v; }}\n"
        "  go() {{ return fetch(`/a/${{this.id}}/b`); }}\n}}\n",
    ],
    ids=["a variable", "a field"],
)
def test_what_is_changed_at_another_time_is_not_its_first_value(code, first, path):
    """Unless that is an address: `let base = "/api"`."""
    said = [path for _, _, path, _ in calls({"a.js": code.format(first=first)})]
    assert [one.replace("//", "/") for one in said] == [path]


CLIENT = (
    "class Api {{ {body}\n  go(path) {{ return fetch(this.base + path); }} }}\n"
    "new Api({given}).go('/a');\n"
)


@pytest.mark.parametrize(
    ("body", "given", "path"),
    [
        ("base = ''; constructor(b) { this.base = b; }", "'/api'", "/api/a"),
        ("base = '/api'; constructor(b) { if (b) this.base = b; }", "", "/api/a"),
        ("base = '/api'; constructor(b) { if (b) this.base = b; }", "'/v2'", "/v2/a"),
        ("constructor(b) { if (b) this.base = b; else this.base = '/api'; }", "", "/api/a"),
        ("base = '/api'; use(b) { this.base = b; }", "", "/api/a"),
    ],
)
def test_the_constructor_runs_after_the_fields_got_their_values(body, given, path):
    source = CLIENT.format(body=body, given=given)
    assert calls({"a.js": source})[-1][1:] == ("GET", path, None)


def test_an_empty_address_means_no_request_where_there_is_another_one():
    source = (
        "const useApi = (path) => { if (path) fetch('/api/' + path); };\n"
        "const Page = ({ id, live }) => {\n"
        "  useApi(live ? 'games/' + id : '');\n"
        "  useApi(live ? null : 'teams');\n"
        "  useApi('');\n"
        "};\n"
    )
    assert addresses({"a.js": source})[1:] == [
        (3, "GET /api/games/{}"),
        (4, "GET /api/teams"),
        (5, "GET /api"),
    ]


@pytest.mark.parametrize("base", ["", "/api", "http://h:1"])
def test_a_path_with_something_behind_it_is_that_of_the_caller(base):
    source = (
        f"const BASE = '{base}';\n"
        "const save = (path, id) => fetch(`${BASE}${path}/${id}`);\n"
        "const all = (path) => fetch(`${BASE}${path}${path.includes('?') ? '&' : '?'}n=5`);\n"
        "save('/a', key);\nall('/b');\n"
    )
    facts = linked({"a.js": source}).facts
    found = {c.location.start_line: c for c in final_calls(facts) if c.path is not None}
    host = base if base.startswith("http") else None
    path = "" if host else base
    assert {line: (c.path.template, c.host) for line, c in found.items()} == {
        4: (f"{path}/a/{{}}", host),
        5: (f"{path}/b", host),
    }
    assert {f.open for f in facts if isinstance(f, ApiCall) and f.path is None} == {"parameter"}


def test_a_condition_stays_open_when_it_is_looked_at_twice():
    files = {
        "base.js": 'export const BASE = onServer() ? "http://api:8000" : "/api";\n',
        "a.js": 'import { BASE } from "./base";\n'
        "const go = (from, path) => fetch(path, { from });\ngo(BASE, `${BASE}/b`);\n",
    }
    assert addresses(files)[1:] == [(3, "GET http://api:8000/b", "GET /api/b")]


def test_what_a_call_is_given_is_looked_at_only_where_a_request_can_come_of_it(monkeypatch):
    looked_at = []
    given = Evaluator.given

    def counted(self, arguments, context):
        looked_at.append(len(arguments))
        return given(self, arguments, context)

    monkeypatch.setattr(Evaluator, "given", counted)
    sends_nothing = "const plain = (a) => a;\n" + "plain(b ? plain(c) : plain(d));\n" * 50
    calls({"a.js": sends_nothing})
    assert looked_at == []
    assert calls({"b.js": "const go = (p) => fetch(p);\ngo('/a');\n"})[-1][2] == "/a"
    assert looked_at


def test_a_client_of_another_file_that_is_called_axios_too():
    files = {
        "lib/axios.js": f'{AXIOS}const api = axios.create({{ baseURL: "/api/v1/" }});\n'
        "api.interceptors.request.use((c) => c);\nexport default api;\n",
        "a.js": 'import axios from "./lib/axios";\naxios.get("jobs");\n',
    }
    assert calls(files) == [(2, "GET", "/api/v1/jobs", None)]


def test_a_derived_call_names_the_call_and_the_function_it_goes_through():
    facts = linked(SAMPLE).facts
    inner = next(f for f in facts if isinstance(f, ApiCall) and f.open == "parameter")
    one = next(c for c in final_calls(facts) if c.path and c.path.params == ("id",))

    assert (inner.path, inner.confidence, inner.framework) == (None, "low", "fetch")
    assert (one.framework, one.base.name) == ("http-client", "request")
    assert one.base.target == "web/src/api/client.ts::request"
    assert one.owner == "web/src/api/users.ts::users.one"
    assert {inner.id, "web/src/api/client.ts::request"} <= set(one.derived_from)


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ('fetch("/a")', ("GET", "/a", None)),
        ('window.fetch("https://x.io/a/?q=1", { method: "post" })', ("POST", "/a", "https://x.io")),
        ("fetch(`/a/${id}/b?q=${q}`)", ("GET", "/a/{}/b", None)),
        ('fetch("/a/" + id + ".json")', ("GET", "/a/{}.json", None)),
        ('fetch(`/a${q ? `?q=${q}` : ""}`)', ("GET", "/a", None)),
        ("const q = params.toString();\nfetch(`/a${q}`)", ("GET", "/a", None)),
        ('let u = "/a"; if (q) u += "?q=" + q;\nfetch(u)', ("GET", "/a", None)),
        ("fetch(`${process.env.API}/a`)", ("GET", "/a", None)),
        ('const B = process.env.API ?? "http://h:1/v1";\nfetch(B + "/a")', ("GET", "/v1/a", "http://h:1")),
        ('const B = window.config?.API || "/v1";\nfetch(B + "/a")', ("GET", "/v1/a", None)),
        ('fetch(new URL("/a", "http://h/x"))', ("GET", "/a", "http://h")),
        ("fetch(`http://${host}:80/a`)", ("GET", "/a", None)),
        # A host that is whole ends there; what comes behind it is the path, or stands before it.
        ("fetch(`http://h:1${request.url}`)", ("GET", None, "http://h:1")),
        ("fetch(`https://x.io${where()}`)", ("GET", None, "https://x.io")),
        ("fetch(`http://localhost${x}/a`)", ("GET", "/a", None)),
        ("fetch(`https://x${n}.io/a`)", ("GET", "/a", None)),
        ("fetch(`https://p-${n}`)", ("GET", "/", None)),
        ("fetch(`http://h:1/${id}`)", ("GET", "/{}", "http://h:1")),
        ('const P = { A: { LIST: "/a" } } as const;\nfetch(P.A.LIST)', ("GET", "/a", None)),
        ("fetch(["'"/a", id].join("/"))', ("GET", "/a/{}", None)),
        ("fetch(encodeURI(`/a/${encodeURIComponent(id)}`))", ("GET", "/a/{}", None)),
        ('fetch("/a", { method: how })', (None, "/a", None)),
        ('fetch("/a", { method: request.method })', (None, "/a", None)),  # a proxy written by hand
        ('fetch("/a", { ...options, credentials: "include" })', ("GET", "/a", None)),
        ('fetch("/a", { method: options?.method || "GET" })', ("GET", "/a", None)),
        # What is given anew is made of what was there until then.
        ("let u = '/a';\nu = `${u}?q=${q}`;\nfetch(u)", ("GET", "/a", None)),
        ("let u = '/a';\nu = u + '/b';\nu += '/c';\nfetch(u)", ("GET", "/a/b/c", None)),
        ("let u;\nif (!u) u = '/a';\nfetch(u)", ("GET", "/a", None)),
        ("let o = { method: 'POST' };\no = { ...o, x };\nfetch('/a', o)", ("POST", "/a", None)),
        ("let o = { method: 'PUT' };\nif (x) o = { ...o };\nfetch('/a', o)", ("PUT", "/a", None)),
        # A count, and a sum with a number, is no text that is known.
        ("for (let i = 0; i < 3; i++) fetch(`/a/${i}`)", ("GET", "/a/{}", None)),
        ("let i = 0;\ni += 1;\nfetch(`/a/${i}`)", ("GET", "/a/{}", None)),
        ("let page = 1;\nfetch(`/a/${page + 1}/b`)", ("GET", "/a/{}/b", None)),
        ("fetch('/v' + 1 + '/a')", ("GET", "/v1/a", None)),
        # Nobody means `/a/undefined/b`.
        ("const s = { id: null };\nfetch(`/a/${s.id}/b`)", ("GET", "/a/{}/b", None)),
        ("const f = ({ id } = {}) => fetch(`/a/${id}`);\nf()", ("GET", "/a/{}", None)),
        ("fetch(`/a${undefined}`)", ("GET", "/a", None)),
        # What stands in for something that is not there says nothing of what is there.
        ("fetch(`/a/${id ?? ''}/b`)", ("GET", "/a/{}/b", None)),
        ("fetch(`/a/${user?.id || 'me'}`)", ("GET", "/a/{}", None)),
        ("fetch(`/a/${String(id) || ''}/b`)", ("GET", "/a/{}/b", None)),
        ("fetch(`/${process.env.VERSION || 'v1'}/a`)", ("GET", "/v1/a", None)),
        ("fetch(url)", ("GET", None, None)),
        ('const x = new XMLHttpRequest();\nx.open("PUT", "/a")', ("PUT", "/a", None)),
        (f'{AXIOS}axios({{ url: "/a", method: "patch" }})', ("PATCH", "/a", None)),
        (f'{AXIOS}axios.post("/a", {{}}, {{ baseURL: "/b" }})', ("POST", "/b/a", None)),
        (f'{AXIOS}axios.defaults.baseURL = "/v1";\naxios.get("/a")', ("GET", "/v1/a", None)),
        (f'{AXIOS}axios[how]("/a")', (None, "/a", None)),
        (f'{AXIOS}axios["put"]("/a")', ("PUT", "/a", None)),
        ('$.ajax({ url: "/a", type: "DELETE" })', ("DELETE", "/a", None)),
        ('$.getJSON("/a")', ("GET", "/a", None)),
        ('import ky from "ky";\nky.put("/a")', ("PUT", "/a", None)),
        # A placeholder that somebody fills in is a variable.
        ("fetch('/a/{id}/b'.replace('{id}', id))", ("GET", "/a/{}/b", None)),
        ("const at = (path, o) => path.replace(/:(\\w+)/g, (_, k) => o[k]);\n"
         "fetch(at('/a/:id/b', { id }))", ("GET", "/a/{}/b", None)),
        ("fetch('/a/b:run')", ("GET", "/a/b:run", None)),
        # `fetch` that is handed in, and what the grammar makes of `void` before a call with types
        ("const f = (get: typeof fetch) => get('/a')", ("GET", "/a", None)),
        ("const f = (get: typeof fetch = (...a) => fetch(...a)) => get('/a')", ("GET", "/a", None)),
        ("class A { constructor(private get: typeof fetch) {}\n go() { this.get('/a'); } }",
         ("GET", "/a", None)),
        ("class A { #get: typeof window.fetch;\n constructor(o) { this.#get = o.get; }\n"
         " go() { this.#get('/a'); } }", ("GET", "/a", None)),
        ("void fetch<User>('/a').then(done)", ("GET", "/a", None)),
    ],
)  # fmt: skip
def test_what_a_call_asks_for(source, said):
    assert one_call(f"{source};\n") == said


OPENAPI = """import createClient from "openapi-fetch";
import type { paths } from "./schema";

const base = import.meta.env.VITE_API ?? "http://h:1/v1";
const api = createClient<paths>({ baseUrl: base });
export const plain = createClient<paths>(custom ? { fetch: custom } : {});
api.use(middleware);
api.GET("/users/{user_id}/roles", { params: { path: { user_id: id } } });
api.request("put", "/users/{user_id}", { body });
void api.DELETE("/users");
api[how]("/users");
"""


def test_a_client_of_openapi_fetch():
    use = 'import { plain } from "./api";\n\nplain.POST("/login", { body });\n'
    assert calls({"api.ts": OPENAPI, "use.ts": use}) == [
        (8, "GET", "/v1/users/{}/roles", "http://h:1"),
        (9, "PUT", "/v1/users/{}", "http://h:1"),
        (10, "DELETE", "/v1/users", "http://h:1"),
        (11, None, "/v1/users", "http://h:1"),
        (3, "POST", "/login", None),
    ]


WRAPPERS = {
    "a function": "export const go = (path) => fetch(`/api${path}`);",
    "a method as a parameter": (
        "const send = (method, path) => fetch(`/api${path}`, { method });\n"
        'export const go = (path) => send("GET", path);'
    ),
    "a class": (
        "class Api { constructor(private base: string) {}\n"
        "  url(p) { return this.base + p; }\n  go(path) { return fetch(this.url(path)); } }\n"
        'const api = new Api("/api");\nexport const go = (path) => api.go(path);'
    ),
    "a path and a base that are put right first": (
        "class Api { constructor(base) { this.base = base; this.base = this.base.trim(); }\n"
        '  go(path) { path = path.startsWith("/") ? path : "/" + path;\n'
        "    return fetch(this.base + path); } }\n"
        'const api = new Api("/api");\nexport const go = (path) => api.go(path);'
    ),
    "a factory": (
        "const make = (base) => ({ go: (path) => fetch(base + path) });\n"
        'const api = make("/api");\nexport const go = api.go;'
    ),
    "a hook": (
        "const useApi = () => { const go = useCallback(async (path) => fetch(`/api${path}`), []);\n"
        "  return { go }; };\nexport const go = (p) => useApi().go(p);"
    ),
    "whole addresses let through": (
        'export const go = (url) => fetch(url.startsWith("http") ? url : `/api${url}`);'
    ),
}


@pytest.mark.parametrize("wrapper", WRAPPERS.values(), ids=WRAPPERS)
def test_the_call_that_says_the_path_is_found_through_the_functions_of_the_project(wrapper):
    use = 'import { go } from "./w";\n\ngo(`/a/${id}`);\n'
    found = calls({"use.ts": use, "w.ts": wrapper})
    assert (3, "GET", "/api/a/{}", None) in found
    assert all(path is None or path == "/api/a/{}" for _, _, path, _ in found)


FORM = """import { useState } from "react";
import { send } from "./send";

export function Form({ path, method = "POST", onSaved }: Props) {
  const [busy, setBusy] = useState(false);
  const submit = async (values) => {
    await send(path, method, values);
  };
  return <form onSubmit={submit}><Fields /></form>;
}
export const EditForm = ({ id, ...rest }) => <Form path={`/users/${id}`} method="PUT" {...rest} />;
export const Anything = (props) => <Form {...props} />;
"""
TOLD = """import { Route } from "react-router-dom";
import { Anything, EditForm, Form } from "./Form";

export const Page = () => (
  <>
    <Form path="/users" onSaved={() => fetch("/seen")} />
    <EditForm id={user.id} />
    <Anything path="/orders" method="DELETE" />
    <Route path="/users" element={<Page />} />
  </>
);
"""


def test_a_component_that_is_told_the_path_is_a_function_like_any_other():
    files = {
        "Form.tsx": FORM,
        "Page.tsx": TOLD,
        "send.ts": "export const send = (url, method, body) =>\n"
        "  fetch(`/api${url}`, { method, body });\n",
    }
    facts = linked(files).facts
    found = sorted(
        (c.location.path, c.location.start_line, c.method, c.path.template)
        for c in final_calls(facts)
        if c.path
    )
    assert found == [
        ("Form.tsx", 11, "PUT", "/api/users/{}"),
        ("Page.tsx", 6, "GET", "/seen"),  # in the same line, and not lost
        ("Page.tsx", 6, "POST", "/api/users"),
        ("Page.tsx", 8, "DELETE", "/api/orders"),
    ]
    told = next(c for c in final_calls(facts) if c.method == "DELETE")
    assert (told.base.name, told.base.target) == ("Anything", "Form.tsx::Anything")
    assert told.owner == "Page.tsx::Page"


def test_components_in_components_are_looked_into_once():
    parts = [
        f"const C{i} = ({{ url }}) => <><C{i + 1} url={{url}} /><C{i + 1} /></>;" for i in range(30)
    ]
    source = "\n".join([*parts, "const C30 = ({ url }) => { fetch(url); };", '<C28 url="/a" />;'])
    assert (32, "GET", "/a", None) in calls({"a.tsx": source})


def test_two_calls_in_one_line_are_two():
    files = {
        "base.ts": 'export const BASE = "/api";\n',
        "a.ts": 'import { BASE } from "./base";\n'
        'Promise.all([fetch("/a"), fetch(`${BASE}/b`), fetch(`${BASE}/c`)]);\n',
    }
    assert [path for _, _, path, _ in sorted(calls(files))] == ["/a", "/api/b", "/api/c"]


def test_an_address_is_whole_or_gets_the_base():
    source = (
        "const go = (url) => fetch(/^https?:/.test(url) ? url : `/api${url}`);\n"
        "go('https://x.io/a');\ngo('/b');\n"
    )
    assert calls({"a.ts": source})[1:] == [
        (2, "GET", "/a", "https://x.io"),
        (3, "GET", "/api/b", None),
    ]


def test_a_client_that_is_waited_for_in_parentheses():
    source = (
        "const client = async () => ({ get: (path) => fetch(`/api${path}`) });\n"
        'export const all = async () => (await (await client()).get("/users")).json();\n'
    )
    assert (2, "GET", "/api/users", None) in calls({"a.js": source})


def test_a_function_that_takes_an_object():
    source = (
        "export const go = ({ path, method = 'GET', ...rest }) =>\n"
        "  fetch(`/api${path}`, { method, ...rest });\n"
        "go({ path: `/a`, method: 'DELETE' });\ngo({ path: '/b' });\n"
    )
    assert calls({"a.ts": source})[1:] == [
        (3, "DELETE", "/api/a", None),
        (4, "GET", "/api/b", None),
    ]


def test_a_call_that_cannot_be_told_stays_with_its_reason():
    source = "export const go = (path) => fetch(path);\ngo(next.url);\nfetch(other());\n"
    facts = final_calls(linked({"a.ts": source}).facts)
    found = sorted((c.location.start_line, c.path, c.open) for c in facts)
    assert found == [(1, None, "parameter"), (2, None, "computed"), (3, None, "computed")]


@pytest.mark.parametrize(
    "source",
    [
        'const o = { ...p };\nconst p = { ...o };\nfetch("/a", o);\n',
        'const f = () => ({ ...g() });\nconst g = () => ({ ...f() });\nfetch("/a", f());\n',
        'let s = "/a";\n' + 's += "/b";\n' * 3000 + 'fetch(s);\nfetch("/a");\n',
        "let s = q;\n" + "s = s.x ? s.y : s;\n" * 60 + 'fetch(s);\nfetch("/a");\n',
    ],
    ids=["objects", "functions", "a long text", "a value out of itself"],
)
def test_what_is_made_of_itself_ends(source):
    assert calls({"a.js": source})[-1][1:] == ("GET", "/a", None)


def test_a_long_list_of_addresses_that_is_given_later():
    many = "".join(f'  p{number}: "/api/p{number}",\n' for number in range(400))
    source = f"let paths;\npaths = {{\n{many}}};\nfetch(paths.p399);\n"
    assert calls({"a.js": source})[-1][1:] == ("GET", "/api/p399", None)


def test_functions_that_call_each_other_end():
    source = "const a = (p) => b(p);\nconst b = (p) => (p ? a(p) : fetch(p));\na(`/x`);\n"
    assert (3, "GET", "/x", None) in calls({"a.ts": source})


@pytest.mark.parametrize(
    "source",
    [
        'const app = express();\napp.get("/users", (q, s) => s.json([]));\n',
        'import { Router } from "express";\nconst r = Router();\nr.get("/users", list);\n',
        'const cache = new Map();\ncache.get("/users");\n',
        'export default (server) => { server.get("/users", list); };\nfunction list() {}\n',
        'navigate("/users");\n',
        "getUsers();\n",
        'caches.open("v1").then((cache) => cache.put("/index.html", copy));\n',
        'const kept = await caches.open("v1");\nawait kept.put("/index.html", copy);\n',
        'await (await caches.open("v1")).delete("/index.html");\n',
        'this.userCache.get("/users");\n',
    ],
)
def test_what_is_no_request(source):
    assert calls({"a.js": source}) == []


# --- what stands between the browser and the server -----------------------------------------------

NEXT, VITE = "web/next.config.ts", "web/vite.config.ts"
PROXIES = {
    "a list that a function gives": (
        NEXT,
        "const nextConfig: NextConfig = {\n  async rewrites() {\n"
        '    const api = process.env.API ?? (isProd ? "http://api:1" : "http://localhost:5001");\n'
        '    return [{ source: "/api/:path*", destination: `${api}/:path*` }];\n  },\n};\n'
        "export default nextConfig;",
        [("/api", "http://api:1", "/", None)],
    ),
    "three lists, inside a plugin": (
        "web/next.config.js",
        "const config = { rewrites: async () => ({\n"
        '  beforeFiles: [{ source: "/login", destination: "/auth/login" }],\n'
        '  fallback: [{ source: "/v1/:id/(.*)", destination: "https://x.io/api/:id/$1" }],\n'
        '}) };\nmodule.exports = withPlugin({ option: 1 })(config, "x");',
        [("/login", None, "/auth/login", None), ("/v1/{id}", "https://x.io", "/api/{id}", None)],
    ),
    "only in development, and a page for everything else": (
        NEXT,
        'export default { rewrites() {\n  if (process.env.NODE_ENV !== "development") return [];\n'
        '  return [{ source: "/api/:path*", destination: "http://h:1/api/:path*" },\n'
        '    { source: "/:path*", destination: "/index.html" }];\n} };',
        [("/api", "http://h:1", "/api", None)],
    ),
    "a text, and options that keep the path": (
        VITE,
        'export default { server: { proxy: {\n  "/api": "http://h:1",\n'
        '  "/auth": { target: "http://h:2" },\n} } };',
        [("/api", "http://h:1", "/api", None), ("/auth", "http://h:2", "/auth", None)],
    ),
    "a prefix that is taken away or becomes another": (
        VITE,
        "export default defineConfig({ server: { proxy: {\n"
        '  "/api": { target: "http://h:1", rewrite: (path) => path.replace(/^\\/api/, "") },\n'
        '  "/old": { target: "http://h:1", rewrite: (p) => p.replace("/old", "/v2") },\n'
        '  "/odd": { target: "http://h:1", rewrite: changed },\n} } });',
        [
            ("/api", "http://h:1", "/", None),
            ("/old", "http://h:1", "/v2", None),
            ("/odd", "http://h:1", None, "computed"),
        ],
    ),
    "a function of the mode, a pattern and a base in the target": (
        VITE,
        "const common = { \"/files\": \"http://h:3\" };\n"
        "export default defineConfig(({ mode }) => {\n"
        "  const env = loadEnv(mode, process.cwd());\n  return { server: { proxy: { ...common,\n"
        '    "^/api/.*": { target: env.VITE_API || "http://h:1/base" },\n  } } };\n});',
        [("/files", "http://h:3", "/files", None), ("/api", "http://h:1", "/base/api", None)],
    ),
}  # fmt: skip


@pytest.mark.parametrize(("path", "source", "rules"), PROXIES.values(), ids=PROXIES)
def test_the_proxies_of_a_front_end(path, source, rules):
    facts = linked({path: f"{source}\n", "web/config.ts": f"{source}\n"}).facts
    found = [f for f in facts if isinstance(f, Proxy)]
    said = [(f.prefix.raw, f.host, f.target and f.target.raw, f.open) for f in found]
    assert (said, {f.location.path for f in found}) == (rules, {path})


def test_a_proxy_stands_where_its_rule_is_written():
    path, source, _ = PROXIES["a prefix that is taken away or becomes another"]
    found = [f for f in linked({path: source}).facts if isinstance(f, Proxy)]
    assert [(f.location.start_line, f.framework, f.confidence) for f in found] == [
        (2, "vite", "high"),
        (3, "vite", "high"),
        (4, "vite", "low"),
    ]
    assert all(f.owner == f"{path}::<module>" for f in found)


# --- components and routes ------------------------------------------------------------------------


def test_components_and_hooks():
    source = """
export const Card = memo(({ a }) => <p>{a}</p>);
export class Old extends React.Component { render() { return <Card />; } }
export default () => <Card />;
export const useThing = () => 1;
function helper() { return 1; }
function NotShown() { return 1; }
const user = () => <i />;
"""
    units = [
        (f.name, f.role.value)
        for f in linked({"ui/thing.jsx": source}).facts
        if isinstance(f, UiUnit)
    ]
    assert units == [
        ("Card", "component"),
        ("Old", "component"),
        ("thing", "component"),
        ("useThing", "hook"),
    ]


def routes(files, configs=None):
    return [
        (r.path.template, r.component and (r.component.target or r.component.name))
        for r in linked(files, configs).facts
        if isinstance(r, UiRoute)
    ]


def test_routes_written_as_elements_and_as_objects():
    files = {
        "App.jsx": APP.replace("@/pages/UserList", "./Users"),
        "Users.jsx": "export default function Users() { return <p />; }\n",
        "router.tsx": 'import { createBrowserRouter } from "react-router-dom";\n'
        'import Users from "./Users";\n'
        "export const router = createBrowserRouter([\n"
        '  { path: "/", element: <Layout><Users /></Layout>, children: [\n'
        "    { index: true, element: <Users /> },\n"
        '    { path: "files/*", lazy: () => import("./Users") },\n'
        '    { path: "u/:id?", children: [{ path: "edit", Component: Users }] },\n'
        "  ] },\n]);\n"
        'const notARoute = { path: "/x", size: 1 };\n',
    }
    users = "Users.jsx::Users"
    assert routes(files) == [
        ("/users", users),
        ("/users/{}", "Missing"),
        ("/", users),
        ("/", users),
        ("/files/{**}", users),
        ("/u/{}", None),
        ("/u/{}/edit", users),
    ]


def test_the_files_of_next_are_routes_only_where_next_is_used():
    files = {
        "app/(shop)/items/[id]/page.tsx": "export default function Item() { return <p />; }\n",
        "app/layout.tsx": "export default function Layout() { return <p />; }\n",
    }
    item = "app/(shop)/items/[id]/page.tsx::Item"
    assert routes(files, {"package.json": '{"dependencies": {"next": "15"}}'}) == [
        ("/items/{}", item)
    ]
    assert routes(files, {"package.json": '{"dependencies": {"react": "19"}}'}) == []


@pytest.mark.parametrize(
    ("path", "address"),
    [
        ("src/app/page.tsx", "/"),
        ("app/blog/[...slug]/page.jsx", "/blog/{**slug}"),
        ("app/@side/a/page.tsx", "/a"),
        ("app/feed/(.)photo/page.tsx", None),
        ("app/a/route.ts", None),
        ("pages/index.tsx", "/"),
        ("src/pages/users/[id].tsx", "/users/{id}"),
        ("pages/_app.tsx", None),
        ("pages/api/users.ts", None),
    ],
)
def test_the_address_of_a_file_of_next(path, address):
    assert next_path(path) == address


def test_the_variables_of_a_route():
    assert url_path("/a/:id/b/:rest*").template == "/a/{}/b/{}"
    assert url_path("*").template == "/{**}"


def test_linking_a_project_without_its_configuration_still_works():
    readings = read(SAMPLE)
    assert TYPESCRIPT.link(Project(readings)).facts
