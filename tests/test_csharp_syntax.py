"""What the C# adapter reads from one file (S29)."""

import pytest

from coderag.adapters.basic.adapter import BASIC
from coderag.adapters.contract import ReadOptions
from coderag.adapters.csharp.model import (
    Await,
    Call,
    Cast,
    Choice,
    Item,
    Items,
    Join,
    Lambda,
    Member,
    Name,
    New,
    Query,
    Text,
    This,
    TypeOf,
    TypeRef,
)
from coderag.adapters.csharp.syntax import CSharpFile

READER = next(reader for reader in BASIC if reader.language == "csharp")


def read(source):
    return CSharpFile("a.cs", READER.parse(source.encode(), "a.cs", ReadOptions(1500)))


def notes(source):
    return read(source).notes


def value(expression):
    """An expression as it is read."""
    found = notes(f"class C {{ void M() {{ var it = {expression}; }} }}")
    return next(s.values["it"].value for s in found.scopes if "it" in s.values)


A, B = Name("a"), Name("b")


@pytest.mark.parametrize(
    ("written", "read_as"),
    [
        ("a.b", Member(A, "b")),
        ("this.b", Member(This(), "b")),
        ("base.b()", Call(Member(This(base=True), "b"))),
        ("a?.b", Member(A, "b")),
        ("a?.b?.c()", Call(Member(Member(A, "b"), "c"))),
        ("a?.b.c", Member(Member(A, "b"), "c")),
        ("a!.b", Member(A, "b")),
        ("(await a).b", Member(Await(A), "b")),
        ("a[0].b", Member(Item(A), "b")),
        ("a.Get<B>()", Call(Member(A, "Get", (TypeRef("B"),)))),
        ("a ?? b", Choice((A, B))),
        ("x ? a : b", Choice((A, B))),
        ("x switch { 1 => a, _ => b }", Choice((A, B))),
        ("(I)a", Cast(TypeRef("I"), A)),
        ("a as I", Cast(TypeRef("I"), A)),
        ('"x" + a', Join((Text("x"), A))),
        ('$"/{{id}}/{a}"', Join((Text("/{id}/"), A))),
        ('@"/x"', Text("/x")),
        ("[a, b]", Items((A, B))),
        ("new[] { a, b }", Items((A, B))),
        ("new B<int>()", New(TypeRef("B", (TypeRef("int"),)))),
        ("new()", New(None)),
        ("typeof(R<,>)", TypeOf(TypeRef("R", (TypeRef(""), TypeRef(""))))),
        ("global::N.T.M()", Call(Member(Member(Name("N"), "T"), "M"))),
    ],
)
def test_an_expression(written, read_as):
    assert value(written) == read_as


def test_types_are_written_as_they_stand():
    found = notes("class C { N.R<U?, int[]> A; (int, U) B; var C2; }").types[0].members
    assert [str(found[name].type) for name in "AB"] == ["N.R<U, int[]>", "(int, U)"]
    assert str(value("typeof(R<,>)").type) == "R<,>"


def test_definitions():
    file = read(
        """global using static N.Consts;
using R = N.Repo<N.User>;
namespace N.M;
[ApiController, Route("api/[controller]")]
public partial class C<T>(IS svc) : Base<T>, I where T : class, IEntity
{
    const string P = "x";
    public DbSet<User> Users => Set<User>();
    public string Q { get { return P; } }
    [HttpGet("a", Name = "n")]
    public async Task<T> Get<K>(this K a, int b = 1, params string[] rest) => await svc.Go(a);
    abstract void Open();
    class Inner { }
}
interface I { void Open(int a); void Open(); int R { get; } }
"""
    )
    said = file.notes
    outer, inner, contract = said.types
    assert (outer.namespace, outer.generics, outer.primary[0].name) == ("N.M", ("T",), "svc")
    assert [str(base) for base in outer.bases] == ["Base<T>", "I"]
    assert outer.constraints == {"T": (TypeRef("IEntity"),)}
    assert (inner.outer, contract.kind) == (0, "interface")
    assert [a.name for a in outer.attributes] == ["ApiController", "Route"]
    assert outer.members["Users"].value == Call(Name("Set", (TypeRef("User"),)))
    assert (outer.members["P"].fixed, outer.members["Q"].value) == (True, Name("P"))
    get = said.methods[0]
    assert (get.name, get.generics, str(get.returned)) == ("Get", ("K",), "Task<T>")
    assert [(p.name, p.this, p.optional, p.many) for p in get.params] == [
        ("a", True, False, False),
        ("b", False, True, False),
        ("rest", False, True, True),
    ]
    assert (get.attributes[0].first_line, get.name_line) == (10, 11)
    assert [(u.name, u.alias, u.static, u.everywhere) for u in said.usings] == [
        ("N.Consts", None, True, True),
        ("N.Repo", "R", False, False),
    ]
    # Methods without a body are symbols too, and stand in the chunk of their type.
    more = {s.id: s.held_in for s in file.symbols if s.held_in}
    assert list(more) == ["a.cs::C.Open", "a.cs::I.Open", "a.cs::I.Open#2"]
    assert all(more.values())


def test_the_names_of_a_block_a_lambda_and_a_query():
    said = notes(
        """class C { void M(User p) {
    foreach (var u in db.Users) { }
    if (p is Admin a && d.TryGetValue(1, out var v)) { }
    xs.Select(x => x.Name);
    var q = from o in db.Orders join c in db.Customers on o.Id equals c.Id select o;
} }"""
    )
    held = {name: (scope, v) for scope in said.scopes for name, v in scope.values.items()}
    assert (held["u"][1].each, held["p"][1].type) == (True, TypeRef("User"))
    assert held["a"][1].type == TypeRef("Admin") and "v" in held
    scope, x = held["x"]
    assert x.place == 0 and scope.is_lambda and scope.given_to[0].name == "Select"
    assert scope.returns[0][1] == Member(Name("x"), "Name")
    assert held["o"][1].value == Member(Name("db"), "Orders")
    assert held["c"][1].value == Member(Name("db"), "Customers")
    assert isinstance(held["q"][1].value, Query) and held["q"][1].value.selected == Name("o")
    assert isinstance(said.sites[1].expr.arguments[0].value, Lambda)


def test_places_know_what_follows_and_whether_they_are_only_stored():
    said = notes(
        """class C {
    DbSet<User> _set;
    C(Db db) { _set = db.Set<User>(); db.Entry(this).State = EntityState.Modified; }
    void M() {
        var local = db.Users;
        db.Users
            .Where(u => u.Ok)
            .ToList();
        db.Orders?.First();
    }
}"""
    )
    sites = {site.expr.name: site for site in said.sites}
    assert sites["Set"].kept and not sites["Entry"].kept
    assert sites["Entry"].after == ("State",)
    assert sites["Entry"].assigned == Member(Name("EntityState"), "Modified")
    assert (sites["ToList"].begin, sites["ToList"].first_line) == (6, 8)
    uses = [use for use in said.uses if use.expr == Member(Name("db"), "Users")]
    assert [(use.line, use.after, use.kept) for use in uses] == [
        (5, (), False),
        (6, ("Where", "ToList"), False),
    ]
    orders = next(use for use in said.uses if use.expr == Member(Name("db"), "Orders"))
    assert orders.after == ("First",)


def test_a_chain_or_a_nest_without_end_is_read():
    assert notes("class C { void M() { a" + ".b()" * 2000 + "; } }").sites
    assert notes("class C { int M() => " + "(" * 2000 + "1" + ")" * 2000 + "; }")
