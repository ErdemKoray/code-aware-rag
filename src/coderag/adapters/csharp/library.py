"""What the adapter knows of .NET itself: as much as a chain of calls needs to keep its type (S29).

`db.Users.Where(...).ToListAsync()` gives a list of users only to those who know `Where` and
`ToListAsync`. The tables are short on purpose: what is not in them has no type, and what is called
on it stays open.
"""

from coderag.adapters.csharp.model import ARRAY
from coderag.adapters.csharp.types import Type

PRIMITIVES = frozenset(
    "string String int long short byte bool char double float decimal uint ulong Guid DateTime "
    "DateTimeOffset DateOnly TimeOnly TimeSpan Int32 Int64 Boolean CancellationToken Uri".split()
)
NUMBERS = frozenset("int long short byte double float decimal uint ulong Int32 Int64".split())
QUERIES = frozenset(
    "DbSet IQueryable IOrderedQueryable IIncludableQueryable IAsyncEnumerable".split()
)
SEQUENCES = QUERIES | frozenset(
    "IEnumerable IOrderedEnumerable ICollection IList IReadOnlyList IReadOnlyCollection List "
    "HashSet ISet IReadOnlySet Queue Stack LinkedList SortedSet ConcurrentBag ConcurrentQueue "
    "BlockingCollection ImmutableList ImmutableArray Collection ObservableCollection Span "
    "ReadOnlySpan Memory ReadOnlyMemory IGrouping ILookup".split()
)
DICTIONARIES = frozenset(
    "Dictionary IDictionary IReadOnlyDictionary ConcurrentDictionary SortedDictionary "
    "ImmutableDictionary FrozenDictionary".split()
)
DELEGATES = frozenset(
    "Func Action Predicate Expression Delegate RequestDelegate Comparison Converter "
    "EventHandler".split()
)
_TASKS = frozenset({"Task", "ValueTask"})
# Wrappers whose `Value`, `CurrentValue` ... is what they are made for.
_HOLDERS = {
    "IOptions": ("Value",),
    "IOptionsSnapshot": ("Value",),
    "IOptionsMonitor": ("CurrentValue",),
    "Lazy": ("Value",),
    "Nullable": ("Value",),
    "Task": ("Result",),
    "ValueTask": ("Result",),
    "EntityEntry": ("Entity",),
    "ActionResult": ("Value",),
}
_ONE = frozenset(
    "First FirstOrDefault Single SingleOrDefault Last LastOrDefault Find ElementAt "
    "ElementAtOrDefault MaxBy MinBy Dequeue Pop Peek Aggregate".split()
)
_SAME = frozenset(
    "Where OrderBy OrderByDescending ThenBy ThenByDescending Include ThenInclude AsNoTracking "
    "AsNoTrackingWithIdentityResolution AsTracking AsSplitQuery AsSingleQuery AsQueryable "
    "IgnoreQueryFilters TagWith Skip Take SkipWhile TakeWhile Distinct DistinctBy Reverse Concat "
    "Union UnionBy Intersect Except ExceptBy Append Prepend DefaultIfEmpty FromSql FromSqlRaw "
    "FromSqlInterpolated AsAsyncEnumerable AsEnumerable TemporalAll TemporalAsOf".split()
)
_LISTS = {"ToList": "List", "ToArray": ARRAY, "ToHashSet": "HashSet"}
_SERVICES = frozenset(
    "GetRequiredService GetService GetRequiredKeyedService GetKeyedService CreateInstance "
    "GetServiceOrCreateInstance".split()
)
# Calls that turn something into the type that is named last: `mapper.Map<UserDto>(user)`,
# `configuration.GetSection("Jwt").Get<JwtSettings>()`.
_INTO = frozenset({"Map", "Adapt", "Deserialize", "Get", "GetValue"})
_MEMBERS = {
    ("WebApplicationBuilder", "Services"): "IServiceCollection",
    ("HostApplicationBuilder", "Services"): "IServiceCollection",
    ("IHostApplicationBuilder", "Services"): "IServiceCollection",
    ("WebApplication", "Services"): "IServiceProvider",
    ("IHost", "Services"): "IServiceProvider",
    ("HttpContext", "RequestServices"): "IServiceProvider",
    ("IApplicationBuilder", "ApplicationServices"): "IServiceProvider",
    ("IServiceScope", "ServiceProvider"): "IServiceProvider",
    ("AsyncServiceScope", "ServiceProvider"): "IServiceProvider",
    ("DbContext", "Database"): "DatabaseFacade",
    ("TimeProvider", "System"): "TimeProvider",
    ("DbContext", "ChangeTracker"): "ChangeTracker",
    ("ControllerBase", "HttpContext"): "HttpContext",
    ("Controller", "HttpContext"): "HttpContext",
}
_CALLS = {
    ("WebApplication", "CreateBuilder"): "WebApplicationBuilder",
    ("WebApplication", "CreateSlimBuilder"): "WebApplicationBuilder",
    ("WebApplication", "Create"): "WebApplication",
    ("WebApplicationBuilder", "Build"): "WebApplication",
    ("Host", "CreateApplicationBuilder"): "HostApplicationBuilder",
    ("Host", "CreateDefaultBuilder"): "IHostBuilder",
    ("HostApplicationBuilder", "Build"): "IHost",
    ("IHostBuilder", "Build"): "IHost",
}
_BY_NAME = {
    "CreateScope": "IServiceScope",
    "CreateAsyncScope": "AsyncServiceScope",
    "BuildServiceProvider": "ServiceProvider",
    "MapGroup": "RouteGroupBuilder",
}
# Calls that give back what they are called on.
_FLUENT = frozenset(
    "ConfigureAwait WithTags WithName WithOpenApi WithGroupName WithDescription WithSummary "
    "WithMetadata RequireAuthorization RequireCors RequireHost RequireRateLimiting AllowAnonymous "
    "DisableAntiforgery ExcludeFromDescription AddEndpointFilter AddEndpointFilterFactory "
    "ProducesProblem ProducesValidationProblem Produces CacheOutput WithApiVersionSet "
    "HasApiVersion MapToApiVersion DisableRateLimiting WithDisplayName WithOrder "
    "WithRequestTimeout FinallyConfigure".split()
)
# The sets a context of ASP.NET Core Identity brings along: what they hold when no type argument
# says it, and which argument would.
_IDENTITY = {
    "Users": ("IdentityUser", 0),
    "Roles": ("IdentityRole", 1),
    "UserRoles": ("IdentityUserRole", 4),
    "UserClaims": ("IdentityUserClaim", 3),
    "UserLogins": ("IdentityUserLogin", 5),
    "RoleClaims": ("IdentityRoleClaim", 6),
    "UserTokens": ("IdentityUserToken", 7),
}
IDENTITY_CONTEXTS = frozenset(
    {"IdentityDbContext", "IdentityUserContext", "ApiAuthorizationDbContext"}
)
IDENTITY_SETS = frozenset(_IDENTITY)


def element(of: Type | None) -> Type | None:
    """What a sequence is made of."""
    if of is None:
        return None
    if of.name in SEQUENCES or of.name == ARRAY:
        # The last argument of a grouping is what it holds; an include names two types.
        at = -1 if of.name in ("IGrouping", "ILookup") else 0
        return of.args[at] if of.args else None
    if of.name in DICTIONARIES:
        return Type("KeyValuePair", of.args)
    return None


def awaited(of: Type | None) -> Type | None:
    if of is not None and of.name in _TASKS and of.key is None:
        return of.args[0] if of.args else None
    return of


def _task(of: Type | None) -> Type:
    return Type("Task", (of,) if of is not None else ())


def member(of: Type, name: str) -> Type | None:
    """The type of a property of a type of the library."""
    if name in _HOLDERS.get(of.name, ()):
        return of.args[0] if of.args else None
    if of.name == "KeyValuePair" and len(of.args) == 2 and name in ("Key", "Value"):
        return of.args[name == "Value"]
    if of.name in DICTIONARIES and len(of.args) == 2 and name in ("Keys", "Values"):
        return Type("ICollection", (of.args[name == "Values"],))
    if of.name == "IGrouping" and name == "Key" and of.args:
        return of.args[0]
    if of.name in IDENTITY_CONTEXTS and name in _IDENTITY:
        plain, position = _IDENTITY[name]
        given = of.args[position] if position < len(of.args) else Type(plain)
        return Type("DbSet", (given,))
    found = _MEMBERS.get((of.name, name))
    if found is None and of.name in IDENTITY_CONTEXTS:
        found = _MEMBERS.get(("DbContext", name))
    return Type(found) if found else None


def call(
    of: Type | None,
    name: str,
    types: tuple[Type, ...],
    first: Type | None,
    made: Type | None,
) -> Type | None:
    """The type of what a call of the library gives. `types` are the type arguments, `first` is the
    type of the first argument, and `made` is what a function that is passed to it returns."""
    if name in _SERVICES:
        return types[0] if types else None
    if name == "GetServices" and types:
        return Type("IEnumerable", types[:1])
    if name in _BY_NAME:
        return Type(_BY_NAME[name])
    if name in _INTO and types and (name != "Get" or of is None or "Config" in of.name):
        return types[-1]
    if of is None:
        return None
    if name in _FLUENT:
        return of
    if (found := _CALLS.get((of.name, name))) is not None:
        return Type(found)
    if name == "Set" and len(types) == 1:
        return Type("DbSet", types)
    if name == "Entry":
        return Type("EntityEntry", (first,) if first is not None else ())
    if of.name in ("IDbContextFactory", "PooledDbContextFactory") and of.args:
        if name == "CreateDbContext":
            return of.args[0]
        if name == "CreateDbContextAsync":
            return _task(of.args[0])
    if of.name in _TASKS:
        if name == "GetAwaiter":
            return Type("TaskAwaiter", of.args)
        if name == "FromResult" and first is not None:
            return _task(first)
    if of.name == "TaskAwaiter" and name == "GetResult":
        return of.args[0] if of.args else None
    if name in ("GetValueOrDefault",) and len(of.args) == 2:
        return of.args[1]
    held = element(of)
    if held is None:
        return None
    if name in _SAME:
        return of
    plain = name.removesuffix("Async")
    is_async = plain != name
    result: Type | None
    if plain in _ONE:
        result = held
    elif plain in _LISTS:
        result = Type(_LISTS[plain], (held,))
    elif plain in ("Max", "Min"):
        result = made or held
    elif plain == "ToDictionary":
        result = Type("Dictionary", (made or Type("?"), held))
    elif name in ("Select", "SelectMany"):
        if made is None:
            return None
        kind = "IQueryable" if of.name in QUERIES else "IEnumerable"
        return Type(kind, (made if name == "Select" else element(made) or made,))
    elif name in ("OfType", "Cast") and types:
        return Type(of.name, types[:1])
    elif name == "GroupBy":
        return Type("IEnumerable", (Type("IGrouping", (made or Type("?"), held)),))
    elif name == "Chunk":
        return Type("IEnumerable", (Type(ARRAY, (held,)),))
    else:
        return None
    return _task(result) if is_async else result
