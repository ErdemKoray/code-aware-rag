"""The adapter of C# (S29): the contract, and what it ties and finds in ASP.NET projects."""

import re

import pytest
from adapter_contract import OPTIONS, AdapterContract

from coderag.adapters.basic.adapter import BASIC
from coderag.adapters.basic.chunks import _CLOSERS
from coderag.adapters.contract import Project
from coderag.adapters.csharp.adapter import CSharpAdapter
from coderag.adapters.records import Binding, DataAccess, Endpoint, Operation, ReferenceKind

PROGRAM = """using Shop.Api;
using Shop.Data;
using Shop.Services;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddShop();
var app = builder.Build();
var api = app.MapGroup("/api");
api.MapOrders();
app.MapControllers();
app.MapGet("/health", () => "ok");
app.Run();
"""
SERVICES = """using Microsoft.Extensions.DependencyInjection;
using Shop.Data;

namespace Shop.Services;

public interface IUserService
{
    Task<User> CreateAsync(string name);
    Task<List<User>> AllAsync();
}

public class UserService : IUserService
{
    private readonly IRepository<User> _users;

    public UserService(IRepository<User> users)
    {
        _users = users;
    }

    public async Task<User> CreateAsync(string name)
    {
        var user = new User { Name = name };
        await _users.AddAsync(user);
        await _users.SaveAsync();
        return user;
    }

    public Task<List<User>> AllAsync() => _users.ListAsync();
}

public static class ShopServices
{
    public static IServiceCollection AddShop(this IServiceCollection services)
    {
        services.AddDbContext<ShopContext>(o => o.UseSqlite("x"));
        services.AddScoped(typeof(IRepository<>), typeof(Repository<>));
        services.AddScoped<IUserService, UserService>();
        services.AddSingleton<IClock>(Unknown.Clock);
        services.AddHttpClient();
        services.AddLogging();
        services.AddOptions();
        return services;
    }
}
"""
DATA = """using Microsoft.EntityFrameworkCore;

namespace Shop.Data;

public class User { public int Id { get; set; } public string Name { get; set; } }
public class Order { public int Id { get; set; } }

public class ShopContext : DbContext
{
    public DbSet<User> Users => Set<User>();
    public DbSet<Order> Orders { get; set; }
}

public interface IRepository<T> where T : class
{
    Task AddAsync(T entity);
    Task<List<T>> ListAsync();
    Task SaveAsync();
}

public class Repository<T> : IRepository<T> where T : class
{
    private readonly ShopContext _db;
    private readonly DbSet<T> _set;

    public Repository(ShopContext db)
    {
        _db = db;
        _set = db.Set<T>();
    }

    public async Task AddAsync(T entity) => await _set.AddAsync(entity);

    public Task<List<T>> ListAsync() => _set.AsNoTracking().ToListAsync();

    public Task SaveAsync() => _db.SaveChangesAsync();
}
"""
API = """using Microsoft.AspNetCore.Mvc;
using Shop.Data;
using Shop.Services;

namespace Shop.Api;

[ApiController]
[Route("api/[controller]")]
public class UsersController(IUserService service) : ControllerBase
{
    [HttpGet]
    public Task<List<User>> List() => service.AllAsync();

    [HttpPost("{name}")]
    public Task<User> Create(string name) => service.CreateAsync(name);
}

public static class OrderEndpoints
{
    public static void MapOrders(this IEndpointRouteBuilder routes)
    {
        var group = routes.MapGroup("orders");
        group.MapGet("/{id:int}", GetOrder);
        group.MapDelete("/{id:int}", async (int id, ShopContext db) =>
        {
            await db.Orders.Where(o => o.Id == id).ExecuteDeleteAsync();
        });
    }

    private static async Task<Order?> GetOrder(int id, ShopContext db)
        => await db.Orders.FirstOrDefaultAsync(o => o.Id == id);
}
"""
FILES = {
    "Program.cs": PROGRAM,
    "Services.cs": SERVICES,
    "Data.cs": DATA,
    "Api.cs": API,
}


def read(files, adapter=None):
    adapter = adapter or CSharpAdapter()
    return [
        adapter.read(text.encode(), path, OPTIONS)
        for path, text in files.items()
        if path.endswith(".cs")
    ]


def linked(files):
    adapter = CSharpAdapter()
    configs = {path: text for path, text in files.items() if adapter.configures(path)}
    return [adapter.link(unit) for unit in adapter.units(read(files, adapter), configs)]


def facts(files, kind):
    files = files if isinstance(files, dict) else {"A.cs": files}
    return [fact for links in linked(files) for fact in links.facts if isinstance(fact, kind)]


def calls(files):
    """Where each call leads: text -> (target or why it is open, candidates, how they were found)"""
    files = files if isinstance(files, dict) else {"A.cs": files}
    # A definition is only a symbol of its own when it starts on a line of its own.
    files = {path: re.sub(r"(?<=[{};]) ", "\n", text) for path, text in files.items()}
    return {
        r.text: (
            r.ref.target.partition("::")[2] if r.ref.target else r.ref.resolution,
            [c.partition("::")[2] for c in r.ref.candidates],
            r.ref.through,
        )
        for links in linked(files)
        for r in links.references
        if r.kind is ReferenceKind.CALL
    }


def endpoints(files):
    return [(e.method, e.path.template, e.handler.name, e.open) for e in facts(files, Endpoint)]


def paths(files):
    return [(e.method, e.path.template) for e in facts(files, Endpoint)]


def registered(source):
    """(key, provider, lifetime, open) of the registrations in a method."""
    whole = f"class S {{ void Add(IServiceCollection services) {{ {source} }} }}"
    whole += " interface IA {} class A : IA {} class B : IA {} interface IR<T> {} class R<T> {}"
    return [
        (b.key and b.key.name, b.provider and b.provider.name, b.lifetime, b.open)
        for b in facts(whole, Binding)
    ]


def used(files):
    return [
        (d.operation.value, d.entity and d.entity.name, d.collection, d.via, d.open)
        for d in facts(files, DataAccess)
        if d.operation is not Operation.DECLARE
    ]


class TestCSharp(AdapterContract):
    make = CSharpAdapter
    files = FILES
    edit = ("Services.cs", SERVICES.replace("UserService>()", "OtherService>()"))
    derives = True

    def left_out(self, source):
        """Lines with nothing but closing brackets, as with the basic reader."""
        rows = enumerate(source.split("\n"), start=1)
        return {n for n, line in rows if line.strip() and _CLOSERS.fullmatch(line.encode())}

    def test_ids_do_not_change_when_lines_move(self):
        moved = {path: "\n\n\n" + text for path, text in self.files.items()}
        for before, after in zip(self.read_all(), self.read_all(moved), strict=True):
            assert [s.id for s in before.symbols] == [s.id for s in after.symbols]
            assert [r.owner for r in before.references] == [r.owner for r in after.references]
        first, second = self.linked(), self.linked(self.read_all(moved))
        assert [f.id for f in first.facts] == [f.id for f in second.facts]


@pytest.mark.parametrize("path", FILES)
def test_the_chunks_are_those_of_the_basic_reader(path):
    reader = next(reader for reader in BASIC if reader.claims(path))
    source = FILES[path].encode()
    mine = CSharpAdapter().read(source, path, OPTIONS)
    assert mine.chunks == reader.read(source, path, OPTIONS).chunks
    assert mine.notes["basic"].references == reader.read(source, path, OPTIONS).references


# --- calls ---------------------------------------------------------------------------------------


def test_a_call_leads_from_the_controller_to_the_database():
    found = calls(FILES)
    assert found["service.CreateAsync"] == (
        "IUserService.CreateAsync",
        ["UserService.CreateAsync"],
        "di",
    )
    assert found["_users.AddAsync"] == ("IRepository.AddAsync", ["Repository.AddAsync"], "di")
    assert found["builder.Services.AddShop"][0] == "ShopServices.AddShop"
    assert found["_set.AddAsync"][0] == "external"


def test_all_the_classes_a_container_can_give_are_candidates():
    source = """interface IA { void Go(); }
class A1 : IA { public void Go() {} }
class A2 : IA { public void Go() {} }
class A3 : IA { public void Go() {} }
class User { IA _a; void M() { _a.Go(); } }
class S { void Add(IServiceCollection s) { %s } }"""
    both = "s.AddScoped<IA, A1>(); s.AddScoped<IA, A2>();"
    assert calls(source % both)["_a.Go"] == ("IA.Go", ["A1.Go", "A2.Go"], "di")
    # Nothing is registered: whatever implements it.
    assert calls(source % "")["_a.Go"] == ("IA.Go", ["A1.Go", "A2.Go", "A3.Go"], "implementation")


def test_what_a_test_project_registers_does_not_count_for_the_program():
    files = {
        "app/App.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"></Project>',
        "app/A.cs": """public interface IA { void Go(); }
public class Real : IA { public void Go() {} }
class User { IA _a; void M() { _a.Go(); } }
class S { void Add(IServiceCollection s) { s.AddScoped<IA, Real>(); } }""",
        "tests/T.csproj": """<Project><IsTestProject>true</IsTestProject>
<ProjectReference Include="..\\app\\App.csproj" /></Project>""",
        "tests/T.cs": """class Fake : IA { public void Go() {} }
class T { IA _t; void M(IServiceCollection s) { s.AddScoped<IA, Fake>(); _t.Go(); } }""",
    }
    found = calls(files)
    assert found["_a.Go"] == ("IA.Go", ["Real.Go"], "di")
    assert found["_t.Go"] == ("IA.Go", ["Real.Go", "Fake.Go"], "di")


@pytest.mark.parametrize(
    ("body", "call", "leads"),
    [
        ("var a = new A(); a.Go(1);", "a.Go", "A.Go"),
        ("var a = Make(); a.Go(1);", "a.Go", "A.Go"),
        ("var a = await Later(); a.Go(1);", "a.Go", "A.Go"),
        ("var all = new List<A>(); foreach (var x in all) x.Go(1);", "x.Go", "A.Go"),
        ("var all = new List<A>(); all.ForEach(x => x.Go(1));", "x.Go", "A.Go"),
        ("var all = new List<A>(); all.First().Go(1);", "all.First().Go", "A.Go"),
        ("var d = new Dictionary<int, A>(); d[1].Go(1);", "d[1].Go", "A.Go"),
        ("var a = Pick<A>(); a.Go(1);", "a.Go", "A.Go"),
        ("var a = Same(new A()); a.Go(1);", "a.Go", "A.Go"),
        ("if (o is A x) x.Go(1);", "x.Go", "A.Go"),
        ("sp.GetRequiredService<A>().Go(1);", "sp.GetRequiredService<A>().Go", "A.Go"),
        ("_options.Value.Go(1);", "_options.Value.Go", "A.Go"),
        ("_maybe?.Go(1);", "Go", "A.Go"),
        ("A.Static();", "A.Static", "A.Static"),
        ("Helper(1);", "Helper", "C.Helper"),
        ("this.Helper(1);", "this.Helper", "C.Helper"),
        ("Inherited();", "Inherited", "Base.Inherited"),
        ("new A().Go(1);", "newA().Go", "A.Go"),
        ("var a = new A(); a.Twice();", "a.Twice", "More.Twice"),
        ("int Local(int x) => x; Local(1);", "Local", "C.M"),
        # What does not lead anywhere says why.
        ("dynamic z = 1; z.Go(1);", "z.Go", "external"),
        ("unknown.Go(1);", "unknown.Go", "instance"),
        ("unknown.X().Go(1);", "unknown.X().Go", "chained"),
        ("Action f = null; f();", "f", "local"),
        ("Console.WriteLine();", "Console.WriteLine", "external"),
        ("var a = new A(); a.Missing();", "a.Missing", "unknown"),
        ("Gone();", "Gone", "unknown"),
    ],
)
def test_a_call_leads_where_the_type_says(body, call, leads):
    source = f"""class A {{ public void Go(int x) {{}} public static void Static() {{}} }}
static class More {{ public static void Twice(this A a) {{}} }}
class Base {{ protected void Inherited() {{}} }}
class C : Base {{
    IOptions<A> _options; A _maybe;
    void Helper(int x) {{}}
    A Make() => new A();
    Task<A> Later() => null;
    T Pick<T>() => default;
    T Same<T>(T x) => x;
    async void M(object o, IServiceProvider sp) {{ {body} }}
}}"""
    found = calls(source)
    key = next(text for text in found if text.replace("<A>", "") == call.replace("<A>", ""))
    assert found[key][0] == leads


def test_overloads_are_told_apart_by_number_and_type():
    source = """class U {}
class A {
    public void Go(int x) {} public void Go(string x) {} public void Go(U x) {}
    public void Go(int x, int y = 2, int z = 3) {}
}
class C { void One(A a) { a.Go(1); } void Two(A a) { a.Go("x"); } void Three(A a) { a.Go(new U()); }
          void Four(A a) { a.Go(1, 2); } void Five(A a, object o) { a.Go(o.X()); } }"""
    links = linked({"A.cs": re.sub(r"(?<=[{};]) ", "\n", source)})[0]
    ids = {r.owner[6:]: r.ref for r in links.references if r.text == "a.Go"}
    assert [ids[f"C.{n}"].target[6:] for n in ("Two", "Three", "Four")] == [
        "A.Go#2",
        "A.Go#3",
        "A.Go#4",
    ]
    open_one = ids["C.Five"]
    assert open_one.through == "overload" and len(open_one.candidates) == 2


def test_partial_classes_are_one_and_namespaces_are_kept_apart():
    files = {
        "a.cs": "namespace N; public partial class P { public void A() { B(); } }",
        "b.cs": "namespace N; public partial class P { void B() {} }",
        "c.cs": "namespace Other; class P { void B() {} }",
        "d.cs": "using N; class D { void M(P p) { p.A(); } }",
        "e.cs": "class E { void M(P q) { q.A(); } }",
    }
    found = calls(files)
    assert (found["B"][0], found["p.A"][0]) == ("P.B", "P.A")
    assert found["q.A"][0] == "external"  # N is not imported there


def test_a_type_is_only_seen_through_a_project_reference():
    files = {
        "lib/Lib.csproj": "<Project></Project>",
        "lib/L.cs": "namespace L; public class T { public void Go() {} }",
        "app/App.csproj": """<Project>
  <!-- <ProjectReference Include="..\\none\\None.csproj" /> -->
  <ProjectReference Include="..\\Lib\\Lib.csproj" /></Project>""",
        "app/A.cs": "using L; class A { void M(T t) { t.Go(); } }",
        "apart/Apart.csproj": "<Project></Project>",
        "apart/B.cs": "using L; class B { void M(T u) { u.Go(); } }",
    }
    found = calls(files)
    assert (found["t.Go"][0], found["u.Go"][0]) == ("T.Go", "external")
    adapter = CSharpAdapter()
    configs = {path: text for path, text in files.items() if adapter.configures(path)}
    units = adapter.units(read(files), configs)
    assert [(u.manifest, len(u.readings)) for u in units] == [
        ("apart/Apart.csproj", 1),
        ("app/App.csproj", 2),
    ]


def test_usings_of_the_project_file_and_global_ones_count():
    files = {
        "A.csproj": '<Project><Using Include="N" /></Project>',
        "g.cs": "global using M;",
        "n.cs": "namespace N; class T { public void Go() {} }",
        "m.cs": "namespace M; class S { public void Go() {} }",
        "a.cs": "class A { void X(T t, S s) { t.Go(); s.Go(); } }",
    }
    found = calls(files)
    assert (found["t.Go"][0], found["s.Go"][0]) == ("T.Go", "S.Go")


MEDIATOR = """class Create : IRequest<int> {} class Lost : IRequest {} class Told : INotification {}
class CreateHandler : IRequestHandler<Create, int> {
    public Task<int> Handle(Create c, CancellationToken t) => null; }
class H1 : INotificationHandler<Told> { public Task Handle(Told n, CancellationToken t) => null; }
class H2 : INotificationHandler<Told> { public Task Handle(Told n, CancellationToken t) => null; }
class C { IMediator _m; ISender _s; IPublisher _p;
    void M(object any) { _m.Send(new Create()); _s.Send(new Lost()); _p.Publish(new Told());
        _m.Publish(any); } }"""


def test_what_is_sent_through_a_mediator_leads_to_its_only_handler():
    found = calls(MEDIATOR)
    assert found["_m.Send"] == ("CreateHandler.Handle", [], None)
    assert found["_s.Send"] == ("mediator", [], None)
    assert found["_p.Publish"] == ("mediator", ["H1.Handle", "H2.Handle"], "mediator")
    assert found["_m.Publish"] == ("mediator", [], None)


# --- registrations -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ("services.AddScoped<IA, A>();", ("IA", "A", "scoped", None)),
        ("services.AddTransient<A>();", ("A", "A", "transient", None)),
        ("services.TryAddSingleton<IA, A>();", ("IA", "A", "singleton", None)),
        ("services.AddScoped(typeof(IA), typeof(A));", ("IA", "A", "scoped", None)),
        ("services.AddScoped(typeof(A));", ("A", "A", "scoped", None)),
        ("services.AddScoped(typeof(IR<>), typeof(R<>));", ("IR<>", "R<>", "scoped", None)),
        ("services.AddScoped<IR<A>, R<A>>();", ("IR<A>", "R<A>", "scoped", None)),
        ("services.AddSingleton<IA>(sp => new A());", ("IA", "A", "singleton", None)),
        ("services.AddSingleton<IA>(_ => { return new A(); });", ("IA", "A", "singleton", None)),
        (
            "services.AddScoped<IA>(sp => sp.GetRequiredService<A>());",
            ("IA", "A", "scoped", None),
        ),
        ("services.AddSingleton<IA>(new A());", ("IA", "A", "singleton", None)),
        ("services.AddSingleton(new A());", ("A", "A", "singleton", None)),
        ("var a = new A(); services.AddSingleton<IA>(a);", ("IA", "A", "singleton", None)),
        ("services.AddSingleton(sp => new A());", ("A", "A", "singleton", None)),
        ("services.AddSingleton<IA>(sp => Lib.Make());", ("IA", None, "singleton", "factory")),
        ('services.AddKeyedScoped<IA, A>("k");', ("IA", "A", "scoped", None)),
        (
            'services.AddKeyedSingleton<IA>("k", (sp, k) => new B());',
            ("IA", "B", "singleton", None),
        ),
        ("services.AddDbContext<Db>(o => o.X());", ("Db", "Db", "scoped", None)),
        ("services.AddDbContextPool<IA, A>(o => o.X());", ("IA", "A", "scoped", None)),
        (
            'var a = config.GetSection("x").Get<A>(); services.AddSingleton(a);',
            ("A", "A", "singleton", None),
        ),
        (
            "services.AddSingleton<Func<IA>>(sp => () => new A());",
            ("Func<IA>", None, "singleton", "factory"),
        ),
        ("services.AddHttpClient<IA, A>();", ("IA", "A", "transient", None)),
        ("services.AddHostedService<A>();", ("IHostedService", "A", "singleton", None)),
        (
            "services.Add(new ServiceDescriptor(typeof(IA), typeof(A), ServiceLifetime.Scoped));",
            ("IA", "A", "scoped", None),
        ),
        ("services.Add(ServiceDescriptor.Transient<IA, A>());", ("IA", "A", "transient", None)),
        (
            "services.TryAddEnumerable(ServiceDescriptor.Scoped<IA, A>());",
            ("IA", "A", "scoped", None),
        ),
        ("services.Scan(s => s.FromAssemblyOf<A>());", (None, None, None, "scan")),
        (
            "foreach (var t in typeof(A).Assembly.GetTypes()) services.AddScoped(t.I(), t);",
            (None, None, "scoped", "scan"),
        ),
    ],
)
def test_a_registration(source, said):
    assert registered(source) == [said]


@pytest.mark.parametrize(
    "source",
    [
        'services.AddHttpClient("x");',
        "services.AddControllers();",
        "services.Add(1);",
        "services.Configure<A>(x => {});",
        "services.AddMediatR(x => {});",
    ],
)
def test_what_is_no_registration(source):
    assert registered(source) == []


def test_a_factory_with_two_ways_keeps_both():
    source = """class S { void Add(IServiceCollection s, bool x) {
    s.AddScoped<IA>(sp => { if (x) return new A(); return new B(); }); } }
interface IA { void Go(); } class A : IA { public void Go() {} }
class B : IA { public void Go() {} }
class C { IA _a; void M() => _a.Go(); }"""
    (binding,) = facts(source, Binding)
    assert (binding.provider.name, binding.provider.candidates) == ("A", ("A.cs::B",))
    assert calls(source)["_a.Go"] == ("IA.Go", ["A.Go", "B.Go"], "di")


# --- endpoints -----------------------------------------------------------------------------------


def controller(inside, before='[Route("api/[controller]")]', name="UsersController"):
    return f"{before} public class {name} : ControllerBase {{ {inside} }}"


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (controller("[HttpGet] public int All() => 1;"), [("GET", "/api/Users")]),
        (controller('[HttpGet("{id:int?}")] public int A() => 1;'), [("GET", "/api/Users/{}")]),
        (controller('[HttpGet("/x")] public int A() => 1;'), [("GET", "/x")]),
        (controller('[HttpGet("~/x/{*r}")] public int A() => 1;'), [("GET", "/x/{**}")]),
        (controller('[HttpPut][Route("a")] public int A() => 1;'), [("PUT", "/api/Users/a")]),
        (controller('[Route("a")] public int A() => 1;'), [("ANY", "/api/Users/a")]),
        (
            controller('[HttpGet("a"), HttpGet("b")] public int A() => 1;'),
            [("GET", "/api/Users/a"), ("GET", "/api/Users/b")],
        ),
        (
            controller('[AcceptVerbs("get", "POST")] public int A() => 1;'),
            [("GET", "/api/Users"), ("POST", "/api/Users")],
        ),
        (
            controller("[HttpGet] public int A() => 1;", '[Route("a")][Route("b")]'),
            [("GET", "/a"), ("GET", "/b")],
        ),
        (
            controller('[HttpGet("[action]")] public int All() => 1;', "[ApiController]"),
            [("GET", "/All")],
        ),
        (
            controller("[HttpGet] public int A() => 1;", '[Area("Admin")][Route("[area]/x")]'),
            [("GET", "/Admin/x")],
        ),
        (
            controller("[HttpGet(R.One)] public int A() => 1;")
            + ' static class R { public const string Root = "r"; '
            'public const string One = Root + "/1"; }',
            [("GET", "/api/Users/r/1")],
        ),
        (controller("[HttpGet][NonAction] public int A() => 1;"), []),
        (controller("[HttpGet] private int A() => 1;"), []),
        (controller("public override void OnActionExecuting(X c) {}"), []),
        ("public class Other { [HttpGet] public int A() => 1; }", []),
    ],
)
def test_the_address_of_an_action(source, found):
    assert paths(source) == found


def test_a_controller_inherits_its_route_and_its_actions():
    source = """[Route("api/[controller]")] public abstract class Crud<T> : ControllerBase {
    [HttpGet] public virtual T All() => default;
    [HttpGet("{id}")] public T One(int id) => default; }
public class UsersController : Crud<User> { public override User All() => null; }
public class OrdersController : Crud<Order> { }"""
    assert sorted(paths(source)) == [
        ("GET", "/api/Orders"),
        ("GET", "/api/Orders/{}"),
        ("GET", "/api/Users"),
        ("GET", "/api/Users/{}"),
    ]


def test_an_action_without_a_route_is_conventional():
    source = "public class HomeController : Controller { public IActionResult Index() => View(); }"
    assert endpoints(source) == [("ANY", "/", "Index", "conventional")]


def mapped(inside, more=""):
    return f"""var builder = WebApplication.CreateBuilder(args);
var app = builder.Build();
{inside}
{more}"""


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (mapped('app.MapGet("/a", () => 1);'), [("GET", "/a")]),
        (mapped('app.MapGroup("/g").MapPost("a", () => 1);'), [("POST", "/g/a")]),
        (
            mapped(
                'var g = app.MapGroup("/g").WithTags("x"); g.MapGroup("/h").MapGet("", () => 1);'
            ),
            [("GET", "/g/h")],
        ),
        (
            mapped('app.MapMethods("/a", new[] { "GET", "PUT" }, () => 1);'),
            [("GET", "/a"), ("PUT", "/a")],
        ),
        (mapped('app.Map("/a", () => 1);'), [("ANY", "/a")]),
        (mapped('app.MapGet(pattern: "/a", handler: () => 1);'), [("GET", "/a")]),
        (mapped('const string R = "/r"; app.MapGet($"{R}/{{id}}", () => 1);'), [("GET", "/r/{}")]),
        (mapped('app.UseEndpoints(e => { e.MapGet("/a", H); });'), [("GET", "/a")]),
        (
            mapped(
                'app.MapGroup("/api").MapThings();',
                "static class T { public static void MapThings(this IEndpointRouteBuilder b) "
                '{ b.MapGet("/t", () => 1); } }',
            ),
            [("GET", "/api/t")],
        ),
        (
            mapped(
                'T.Crud(app, "/users"); T.Crud(app.MapGroup("/v2"), prefix: "/orders");',
                "static class T { public static void Crud(IEndpointRouteBuilder b, string prefix) "
                '{ var g = b.MapGroup(prefix); g.MapGet("/", () => 1); } }',
            ),
            [("GET", "/users"), ("GET", "/v2/orders")],
        ),
        (
            mapped(
                'app.Users().MapGet("/a", () => 1);',
                "static class T { public static RouteGroupBuilder Users("
                'this IEndpointRouteBuilder b) => b.MapGroup("/users"); }',
            ),
            [("GET", "/users/a")],
        ),
        (
            mapped(
                'app.MapGroup("/g").MapEndpoint<Create>().MapEndpoint<Remove>();',
                """interface IEndpoint { static abstract void Map(IEndpointRouteBuilder app); }
class Create : IEndpoint 
{ public static void Map(IEndpointRouteBuilder app) => app.MapPost("/c", H); }
class Remove : IEndpoint 
{ public static void Map(IEndpointRouteBuilder app) => app.MapDelete("/r", H); }
static class X { public static IEndpointRouteBuilder MapEndpoint<T>(this IEndpointRouteBuilder app)
    where T : IEndpoint { T.Map(app); return app; } }""",
            ),
            [("POST", "/g/c"), ("DELETE", "/g/r")],
        ),
        (
            mapped(
                'foreach (var m in modules) m.Add(app.MapGroup("/m"));',
                """interface IModule { void Add(IEndpointRouteBuilder app); }
class One : IModule { public void Add(IEndpointRouteBuilder app) { app.MapGet("/one", H); } }""",
            ).replace("foreach", "IEnumerable<IModule> modules = null; foreach"),
            [("GET", "/m/one")],
        ),
        ("class C { void M(IMapper _mapper) { _mapper.Map(a, b); } }", []),
        (mapped('app.MapControllers(); app.MapHub<H>("/h");'), []),
    ],
)
def test_the_address_of_a_map_call(source, found):
    assert paths(source) == found


def test_an_address_that_is_not_all_written_says_so():
    source = mapped('app.MapGet(Config["x"], () => 1); app.MapGet(flag ? "/a" : "/b", () => 1);')
    computed, either = facts(source, Endpoint)
    assert (computed.path.template, computed.open) == ("/{}", "computed")
    assert [either.path.template, *(p.template for p in either.candidates)] == ["/a", "/b"]
    source = """static class T { static void Add(this IEndpointRouteBuilder b) {
    b.MapGet("/t", H); } static int H() => 1; }"""
    (lost,) = facts(source, Endpoint)
    assert (lost.open, lost.prefix_complete, lost.handler.target) == (
        "uncalled",
        False,
        "A.cs::T.H",
    )


CLEAN = """public abstract class EndpointGroupBase { public abstract void Map(WebApplication app); }
public class Todos : EndpointGroupBase {
    public override void Map(WebApplication app) {
        app.MapGroup(this)
            .MapGet(All)
            .MapPost(Create, "x/{id}"); }
    public int All() => 1; public int Create() => 1; }
public static class X {
    public static RouteGroupBuilder MapGroup(this WebApplication app, EndpointGroupBase group) {
        var name = group.GetType().Name;
        return app.MapGroup($"/api/{name}").WithTags(name); }
    public static IEndpointRouteBuilder MapGet(
        this IEndpointRouteBuilder builder, Delegate handler, string pattern = "") {
        builder.MapGet(pattern, handler).WithName(handler.Method.Name); return builder; }
    public static IEndpointRouteBuilder MapPost(
        this IEndpointRouteBuilder builder, Delegate handler, string pattern = "") {
        builder.MapPost(pattern, handler); return builder; } }"""


def test_an_endpoint_mapped_through_a_wrapper_is_where_its_handler_is_named():
    found = facts(CLEAN, Endpoint)
    assert [(e.path.template, e.handler.name, e.location.start_line) for e in found] == [
        ("/api/Todos", "All", 5),
        ("/api/Todos/x/{}", "Create", 6),
    ]


def test_an_address_from_constants_of_nested_classes():
    source = """namespace N.Meta { public static class Router {
    public const string Root = "api"; public const string Rule = Root + "/v1/";
    public static class Student {
        public const string Prefix = Rule + "student";
        public const string One = Prefix + "/{id}"; } } }
namespace N.Api { using N.Meta;
    public class StudentController : ControllerBase {
        [HttpGet(Router.Student.One)] public int One() => 1; } }"""
    assert paths(source) == [("GET", "/api/v1/student/{}")]


def test_an_address_in_a_startup_and_in_a_module_of_a_library():
    source = """public class Startup { public void Configure(IApplicationBuilder app) {
    app.UseEndpoints(endpoints => { endpoints.MapGet("/a", H); endpoints.MapThings(); }); } }
static class T { public static void MapThings(this IEndpointRouteBuilder e) {
    e.MapDelete("/t", H); } }
public class M : ICarterModule { public void AddRoutes(IEndpointRouteBuilder app) {
    app.MapGroup("api/m").MapGet("{id}", H); } }"""
    assert [(m, p, o) for m, p, _, o in endpoints(source)] == [
        ("GET", "/a", None),
        ("DELETE", "/t", None),
        ("GET", "/api/m/{}", None),
    ]


def test_controllers_on_a_group_and_the_place_of_an_action():
    source = """using X;
var app = WebApplication.CreateBuilder(args).Build();
app.MapGroup("/api").MapControllers();

[Route("users")]
public class UsersController : ControllerBase
{
    [Authorize]
    [HttpGet]
    public int All() => 1;
}"""
    (found,) = facts(source, Endpoint)
    assert found.path.template == "/api/users"
    assert (found.location.start_line, found.location.end_line) == (9, 10)


# --- data access ---------------------------------------------------------------------------------

CONTEXT = """class User { public List<Order> Orders { get; set; } } class Order { }
class Db : DbContext { public DbSet<User> Users { get; set; }
public DbSet<Order> Orders => Set<Order>(); }
"""


@pytest.mark.parametrize(
    ("body", "found"),
    [
        ("db.Users.Where(u => u.Ok).ToList();", [("read", "User", "Users", None, None)]),
        ("db.Users.Add(x);", [("write", "User", "Users", None, None)]),
        ("db.Users.RemoveRange(x);", [("delete", "User", "Users", None, None)]),
        ("db.Users.Where(u => u.Ok).ExecuteDelete();", [("delete", "User", "Users", None, None)]),
        ("db.Users.ToList().Add(x);", [("read", "User", "Users", None, None)]),
        ("db.Set<User>().Update(x);", [("write", "User", None, None, None)]),
        ("db.Add(new User());", [("write", "User", None, None, None)]),
        ("db.RemoveRange(new List<User>());", [("delete", "User", None, None, None)]),
        ("db.Add(what);", [("write", None, None, None, "untyped")]),
        ("db.Find<User>(1);", [("read", "User", None, None, None)]),
        (
            "db.Entry(new User()).State = EntityState.Deleted;",
            [("delete", "User", None, None, None)],
        ),
        ("db.SaveChanges();", [("write", None, None, "save", None)]),
        ("db.Update(mapper.Map<User>(x));", [("write", "User", None, None, None)]),
        ("db.Entry(new User()).CurrentValues.SetValues(x);", [("write", "User", None, None, None)]),
        (
            "db.Entry(new User()).Property(u => u.Id).IsModified = true;",
            [("write", "User", None, None, None)],
        ),
        (
            "await foreach (var u in db.Users.AsAsyncEnumerable()) { }",
            [("read", "User", "Users", None, None)],
        ),
        (
            "IQueryable<User> q = db.Users; q = q.Where(u => u.Ok);",
            [("read", "User", "Users", None, None)],
        ),
        ('db.Database.ExecuteSqlRaw("x");', [("write", None, None, "sql", None)]),
        (
            "var q = from u in db.Users join o in db.Orders on u.Id equals o.Id select u;",
            [("read", "User", "Users", None, None), ("read", "Order", "Orders", None, None)],
        ),
        (
            "var u = db.Users.First(); u.Orders.Add(y); nameof(db.Users);",
            [("read", "User", "Users", None, None)],
        ),
        (
            "using var c = factory.CreateDbContext(); c.Users.First();",
            [("read", "User", "Users", None, None)],
        ),
        (
            "var c = scope.ServiceProvider.GetRequiredService<Db>(); c.Users.First();",
            [("read", "User", "Users", None, None)],
        ),
    ],
)
def test_a_use_of_the_database(body, found):
    params = "Db db, IDbContextFactory<Db> factory, IServiceScope scope"
    source = f"class C {{ void M({params}) {{ {body} }} }}"
    assert used(CONTEXT + source) == found


def test_the_sets_of_a_context():
    found = [f for f in facts(CONTEXT, DataAccess) if f.operation is Operation.DECLARE]
    assert [(f.entity.name, f.collection, f.location.start_line) for f in found] == [
        ("User", "Users", 2),
        ("Order", "Orders", 3),
    ]
    identity = """class AppUser : IdentityUser {} class Db : IdentityDbContext<AppUser> {}
class C { Db _db; void M() { _db.Users.First(); } }"""
    assert used(identity) == [("read", "AppUser", "Users", None, None)]


def test_a_context_behind_an_interface():
    source = (
        CONTEXT.replace(": DbContext", ": DbContext, IDb")
        + """
interface IDb { DbSet<User> Users { get; } Task<int> SaveChangesAsync(CancellationToken t); }
class C { IDb _db; async Task M() { _db.Users.Add(x); await _db.SaveChangesAsync(t); } }"""
    )
    assert used(source) == [
        ("write", "User", "Users", None, None),
        ("write", None, None, "save", None),
    ]


REPOSITORY = (
    CONTEXT
    + """interface IRepo<T> { T Get(int id); void Put(T t); void Drop(int id); }
class Repo<T> : IRepo<T> where T : class {
    protected readonly Db _db; private readonly DbSet<T> _set;
    public Repo(Db db) { _db = db; _set = db.Set<T>(); }
    public T Get(int id) => _set.Find(id);
    public void Put(T t) { _set.Add(t); _db.SaveChanges(); }
    public void Drop(int id) { var t = Get(id); _db.Remove(t); }
}
"""
)


def test_a_closed_generic_carries_its_entity_along_the_call():
    source = (
        REPOSITORY
        + """class S { IRepo<User> _users;
    void M() { _users.Get(1); _users.Put(x); _users.Drop(1); } }"""
    )
    found = facts(source, DataAccess)
    called = [(f.operation.value, f.entity.name) for f in found if f.via == "call"]
    assert called == [("read", "User"), ("write", "User"), ("delete", "User")]
    # Inside of the class the entity depends on who asks: open, with what it is used with.
    inside = [f for f in found if f.open is not None]
    assert [(f.operation.value, f.open) for f in inside] == [
        ("read", "type_parameter"),
        ("write", "type_parameter"),
        ("delete", "type_parameter"),
    ]
    assert all(f.entity is None and f.candidates == ("A.cs::User",) for f in inside)


def test_a_class_that_closes_a_generic_one_and_an_open_registration():
    source = (
        REPOSITORY
        + """class UserRepo : Repo<User> { public UserRepo(Db db) : base(db) {}
    public User Mine() => Get(1); }
class S { UserRepo _repo; IRepo<Order> _orders; void M() { _repo.Put(x); _orders.Get(1); }
    void Add(IServiceCollection s) { s.AddScoped(typeof(IRepo<>), typeof(Repo<>)); } }"""
    )
    called = [
        (f.operation.value, f.entity.name) for f in facts(source, DataAccess) if f.via == "call"
    ]
    assert sorted(called) == [("read", "Order"), ("read", "User"), ("write", "User")]
    assert calls(source)["_orders.Get"] == ("IRepo.Get", ["Repo.Get"], "di")


def test_a_repository_from_a_unit_of_work():
    source = (
        REPOSITORY
        + """interface IUow { IRepo<User> Users { get; } IRepo<TE> Of<TE>(); }
class Uow : IUow { Db _db; public IRepo<User> Users { get; set; }
    public IRepo<TE> Of<TE>() => new Repo<TE>(_db); }
interface IUserRepo : IRepo<User> { } class UserRepo : Repo<User>, IUserRepo { }
class S { IUow _uow; IUserRepo _own; void M() {
    _uow.Users.Get(1); _uow.Of<Order>().Put(x); _own.Drop(1); } }"""
    )
    assert [u[:2] for u in used(source) if u[3] == "call"] == [
        ("read", "User"),
        ("write", "Order"),
        ("delete", "User"),
    ]


def test_a_method_that_is_generic_itself_has_no_entity_of_its_own():
    source = CONTEXT + "class R { Db _db; public T Get<T>(int id) => _db.Set<T>().Find(id); }"
    assert used(source) == [("read", None, None, None, "type_parameter")]


def test_linking_an_empty_or_a_broken_project_gives_what_there_is():
    assert linked({"a.cs": "class A : A { A a = a.a; var b = b; void M() { b.b(); M(); } }"})
    assert linked({"a.cs": "class A<T> : A<A<T>> { void M() { M(); this.X.Y(); } }"})
    adapter = CSharpAdapter()
    assert adapter.link(Project(read({"a.cs": "using ;\nnamespace ;\nclass { void ( }"})))
