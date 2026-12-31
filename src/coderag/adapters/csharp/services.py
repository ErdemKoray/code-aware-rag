"""What is put into the dependency injection container of ASP.NET Core (S29).

Every call that registers a type is one record: what can be asked for (`key`), what is built
(`provider`) and for how long. A key or a provider that the code does not name stays empty and says
why. The linker is told the pairs, so a call through an interface leads to the classes behind it.
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from typing import Any

from coderag.adapters.contract import Extraction
from coderag.adapters.csharp.evaluate import Held
from coderag.adapters.csharp.link import CSharpLinker, Supply
from coderag.adapters.csharp.model import (
    Argument,
    Await,
    Call,
    Cast,
    Choice,
    Expr,
    Lambda,
    Member,
    Name,
    New,
    Other,
    Site,
    Text,
    TypeOf,
    TypeRef,
)
from coderag.adapters.csharp.types import At, Type
from coderag.adapters.records import Binding, Concept, Confidence, Fact, Location, Ref, Role

SCAN = "scan"  # the types are found by looking through an assembly or a list
_ADD = re.compile(r"(?:Try)?Add(Keyed)?(Singleton|Scoped|Transient)")
_CONTEXTS = frozenset(
    "AddDbContext AddDbContextPool AddDbContextFactory AddPooledDbContextFactory".split()
)
_DESCRIBED = frozenset({"Add", "TryAdd", "TryAddEnumerable", "Replace"})
_DESCRIPTOR = "ServiceDescriptor"
_DESCRIBES = re.compile(r"(?:Keyed)?(Singleton|Scoped|Transient|Describe)")
_LIFETIMES = ("Singleton", "Scoped", "Transient")
_COLLECTIONS = frozenset({"IServiceCollection", "ServiceCollection"})


def location(path: str, site: Site) -> Location:
    return Location(path, site.first_line, max(site.first_line, site.last_line))


def shown(ref: TypeRef) -> str:
    """A type as written, without namespaces: `IRepository<User>`, `IRepository<>`."""
    simple = TypeRef(ref.name.rpartition(".")[2], tuple(_simple(arg) for arg in ref.args))
    return str(simple)


def _simple(ref: TypeRef) -> TypeRef:
    return TypeRef(ref.name.rpartition(".")[2], tuple(_simple(arg) for arg in ref.args))


class ServicesExtractor:
    name = "aspnet-services"
    version = 1
    capabilities = frozenset({Concept.BINDING})

    def extract(self, file: Any) -> Extraction:
        return Extraction()

    def link(self, linker: CSharpLinker) -> Iterator[Fact]:
        for path, site, at in linker.sites():
            if not isinstance(site.expr, Call):
                continue
            made = _Registration(linker, path, site, at).read()
            if made is not None:
                yield made


class _Registration:
    def __init__(self, linker: CSharpLinker, path: str, site: Site, at: At) -> None:
        assert isinstance(site.expr, Call)
        self._linker, self._path, self._site, self._at = linker, path, site, at
        self._call = site.expr
        self._lifetime: str | None = None
        self._key: tuple[str, Type] | None = None
        self._providers: list[tuple[str, Type]] = []
        self._open: str | None = None

    def read(self) -> Binding | None:
        call, name = self._call, self._call.name
        match = _ADD.fullmatch(name)
        if match is None and name not in _CONTEXTS | _DESCRIBED | {
            "AddHttpClient",
            "AddHostedService",
            "Scan",
        }:
            return None
        called = self._linker.evaluator.called(call, self._at)
        receiver = called.receiver
        if called.methods or not isinstance(call.function, Member):
            return None
        known = receiver is not None and receiver.name in _COLLECTIONS
        if match is not None:
            self._lifetime = match[2].lower()
            self._pair(call.types, call.arguments, bool(match[1]))
        elif name in _CONTEXTS and call.types:
            self._lifetime = self._said_lifetime(call.arguments) or "scoped"
            self._written(call.types[0], call.types[-1])
        elif name == "AddHttpClient" and call.types:
            self._lifetime = "transient"
            self._written(call.types[0], call.types[-1])
        elif name == "AddHostedService":
            self._lifetime = "singleton"
            self._key = ("IHostedService", Type("IHostedService"))
            if call.types:
                self._providers = [self._type(call.types[0])]
            elif call.arguments:
                self._built(call.arguments[0].value)
        elif name in _DESCRIBED and call.arguments:
            if not self._descriptor(call.arguments[0].value):
                return None
        elif name == "Scan" and (known or receiver is None):
            self._open = SCAN
        else:
            return None
        return self._record(known)

    # --- what is registered ----------------------------------------------------------------------

    def _type(self, ref: TypeRef) -> tuple[str, Type]:
        return shown(ref), self._linker.types.resolve(ref, self._at)

    def _written(self, key: TypeRef, provider: TypeRef) -> None:
        self._key, self._providers = self._type(key), [self._type(provider)]

    def _said_lifetime(self, arguments: Sequence[Argument]) -> str | None:
        for argument in arguments:
            value = argument.value
            if isinstance(value, Member) and value.of == Name("ServiceLifetime"):
                return value.name.lower() if value.name in _LIFETIMES else None
        return None

    def _pair(self, types: Sequence[TypeRef], arguments: Sequence[Argument], keyed: bool) -> None:
        """The usual forms: type arguments, `typeof`, a function that builds it, an object."""
        rest = [argument.value for argument in arguments]
        if types:
            if keyed:
                rest = rest[1:]
            self._key = self._type(types[0])
            if len(types) > 1:
                self._providers = [self._type(types[1])]
            elif rest:
                self._built(rest[0])
            else:
                self._providers = [self._key]
            return
        if not rest:
            self._open = "none"
            return
        first, rest = rest[0], rest[1:]
        if keyed:
            rest = rest[1:]
        if isinstance(first, TypeOf):
            self._key = self._type(first.type)
            if rest and isinstance(rest[0], TypeOf):
                self._providers = [self._type(rest[0].type)]
            elif rest:
                self._built(rest[0])
            else:
                self._providers = [self._key]
            return
        of = self._linker.evaluator.type_of(first, self._at)
        if of is not None and of.name in ("Type", "TypeInfo") or (of is None and rest):
            self._open = SCAN  # a type that is only known when the program runs
            return
        self._built(first)
        if len(self._providers) == 1 or isinstance(first, Lambda):
            self._key = self._providers[0] if self._providers else None
        elif of is not None:
            self._key = (str(of), of)
            self._providers = self._providers or []

    def _descriptor(self, value: Expr) -> bool:
        """`new ServiceDescriptor(...)` and `ServiceDescriptor.Scoped<I, T>()`."""
        if isinstance(value, New) and value.type is not None:
            if value.type.name.rpartition(".")[2] != _DESCRIPTOR:
                return False
            self._lifetime = self._said_lifetime(value.arguments)
            is_lifetime = Name("ServiceLifetime")
            rest = [
                a
                for a in value.arguments
                if not (isinstance(a.value, Member) and a.value.of == is_lifetime)
            ]
            self._pair((), rest, keyed=False)
            if self._lifetime is None:
                self._lifetime = "singleton" if len(value.arguments) == len(rest) else None
            return True
        if isinstance(value, Call) and isinstance(value.function, Member):
            match = _DESCRIBES.fullmatch(value.name)
            if match is None or value.function.of != Name(_DESCRIPTOR):
                return False
            if match[1] == "Describe":
                self._lifetime = self._said_lifetime(value.arguments)
            else:
                self._lifetime = match[1].lower()
            self._pair(value.types, value.arguments, value.name.startswith("Keyed"))
            return True
        return False

    # --- what builds it --------------------------------------------------------------------------

    def _built(self, value: Expr) -> None:
        """The class that a function makes or that an object is of."""
        found: dict[str, Type] = {}
        complete = True
        for one, at in self._results(value, self._at):
            of = self._class_of(one, at)
            if of is None:
                complete = False
            else:
                found.setdefault(of[0], of[1])
        self._providers = list(found.items())
        if not found or not complete:
            self._open = "factory"

    def _results(self, value: Expr, at: At, depth: int = 0) -> Iterator[tuple[Expr, At]]:
        """The values a function can give back; of anything else the value itself."""
        notes = self._linker.notes[at.path]
        returns: Sequence[tuple[int, Expr]] | None = None
        if isinstance(value, Lambda):
            returns = notes.scopes[value.scope].returns
        elif isinstance(value, Choice):
            for option in value.options:
                yield from self._results(option, at, depth)
            return
        elif isinstance(value, Name) and depth < 5:
            held = self._linker.evaluator.lookup(value.name, at)
            if isinstance(held, Held) and held.value.value is not None and held.local:
                inside = At(held.at.path, held.value.scope or held.at.scope, at.env)
                yield from self._results(held.value.value, inside, depth + 1)
                return
            if held is None:  # a method that builds it, given by its name
                around = next(self._linker.types.around(at.path, at.scope), None)
                own = self._linker.types.own_type(around) if around is not None else None
                for method in self._linker.types.methods(own, value.name)[:1] if own else ():
                    note = self._linker.types.note_of(method.key)
                    for scope, one in note.returns:
                        yield from self._results(one, At(method.key.path, scope), depth + 1)
                    return
        if returns is None:
            yield value, at
            return
        for scope, one in returns:
            if isinstance(one, Lambda):  # what is made is a function
                yield Other(), at
                continue
            yield from self._results(one, At(at.path, scope, at.env), depth + 1)

    def _class_of(self, value: Expr, at: At) -> tuple[str, Type] | None:
        while isinstance(value, Await):
            value = value.of
        if isinstance(value, Cast):
            inner = self._class_of(value.of, at)
            if inner is not None:
                return inner
        if isinstance(value, New) and value.type is not None:
            return shown(value.type), self._linker.types.resolve(value.type, at)
        if isinstance(value, Call) and value.name in (
            "GetRequiredService",
            "GetService",
            "CreateInstance",
        ):
            asked = value.types[0] if value.types else None
            if asked is None and value.arguments:
                first = value.arguments[-1].value
                asked = first.type if isinstance(first, TypeOf) else None
            if asked is not None:
                return shown(asked), self._linker.types.resolve(asked, at)
            return None
        if isinstance(value, Text):
            return "string", Type("string")
        of = self._linker.evaluator.type_of(value, at)
        if of is None or of.parameter:
            return None
        definition = self._linker.types.definition(of)
        if definition is not None and definition.note.kind == "interface":
            return None
        if definition is None and re.match(r"I[A-Z]", of.name):
            return None
        return str(of), of

    # --- the record ------------------------------------------------------------------------------

    def _record(self, known: bool) -> Binding:
        linker, site = self._linker, self._site
        key = linker.type_ref(self._key[1], self._key[0]) if self._key else None
        provider = None
        if self._providers:
            refs = [linker.type_ref(of, name) for name, of in self._providers]
            others = tuple(ref.target for ref in refs[1:] if ref.target is not None)
            first = refs[0]
            provider = Ref(
                first.name,
                first.resolution,
                first.target,
                first.external,
                others,
                "either" if others else None,
            )
        if self._key is not None:
            assembly = linker.assemblies.of(self._path)
            for _, of in self._providers or [("", None)]:
                linker.supplies.append(Supply(self._key[1], of, assembly.path, assembly.is_test))
        sources = [ref.target for ref in (key, provider) if ref is not None and ref.target]
        confidence = Confidence.HIGH if known else Confidence.MEDIUM
        if self._open is not None:
            confidence = Confidence.LOW
        return Binding(
            location=location(self._path, site),
            framework=ServicesExtractor.name,
            confidence=confidence,
            owner=site.owner,
            derived_from=tuple(dict.fromkeys(sources)) or (site.owner,),
            role=Role.PROVIDE,
            mechanism="aspnet.services",
            key=key,
            provider=provider,
            lifetime=self._lifetime,
            via=self._call.name,
            open=self._open,
        )


def bindings(facts: Iterable[Fact]) -> list[Binding]:
    return [fact for fact in facts if isinstance(fact, Binding)]
