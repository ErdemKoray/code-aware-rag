WHAT TO LABEL
Two things, in every C# file (.cs) of the whole repository except files of tests and database migrations: the ENDPOINTS the server answers and the REGISTRATIONS in the dependency injection container.

ENDPOINTS
One label for each HTTP method and whole path that an action of a controller or a Map call answers.

- Controllers: every public action with an attribute route ([HttpGet], [HttpPost("x")], [Route("x")], ...). The path is made of the route of the controller (also when it is on a base class) and that of the action. A route of the action that starts with "/" or "~/" replaces the one of the controller. "[controller]" is the name of the class without "Controller", "[action]" the name of the method, "[area]" the area.
- Minimal API: every call of MapGet, MapPost, MapPut, MapPatch, MapDelete, MapMethods or Map with a handler. The path begins with the prefixes of all the groups (MapGroup) around it, also when the group is made in another method or file and passed in.
- An action or a Map call that is really served at two paths, or with two methods, gets one label for each (two [HttpGet("...")] on one action; two [Route] on the controller; a method with Map calls that is called for two groups). An address that only one of two cases can have (an if, a setting) is still labelled, one label for each case.
- An action of a controller that has no route attribute at all and is reached only through a pattern such as "{controller}/{action}" is labelled with kind "conventional" and path null.
- Not an endpoint: MapControllers, MapHub, MapGrpcService, MapRazorPages, MapHealthChecks, MapFallback, MapIdentityApi, static files, middleware, methods with [NonAction].

Fields of an endpoint:
- "file", "line": the line of the attribute with the HTTP method ([HttpGet...]; of the [Route] when there is no other; of the method name for "conventional"), or the line on which the name MapGet, MapPost, ... stands.
- "quote": a piece of that line, word for word, at least 6 characters.
- "kind": "endpoint" or "conventional".
- "method": upper case; "ANY" when the code allows every method ([Route] without a method, Map).
- "path": starts with "/", no "/" at the end ("/" alone for the root). Every variable part is {} whatever its name, type or "?" ("/users/{id:int}" is /users/{}); a catch-all ({*rest}, {**rest}) is {**}. Constants are followed to their value. null only when the code does not say it.
- "handler": the name of the method that answers, without its class; null for a lambda written in place.

REGISTRATIONS
One label for each call that puts a type into the container, wherever it is written (Program.cs, Startup, an extension method of IServiceCollection):
AddSingleton, AddScoped, AddTransient, the same with TryAdd or AddKeyed, AddDbContext (also Pool and Factory), AddHttpClient with a type argument, AddHostedService, Add(new ServiceDescriptor(...)), Add(ServiceDescriptor.Scoped<...>()).
Not a registration: AddControllers, AddCors, AddAuthentication, AddIdentity, AddMediatR, AddAutoMapper, AddValidatorsFromAssembly, Configure<T>, AddOptions, AddHttpClient without a type argument, and other calls that set up a library; the call of the project's own extension method (what is written inside it is labelled there).
Types of libraries count like those of the project.

Fields of a registration:
- "file", "line": the line on which the name AddScoped, AddSingleton, ... stands; "quote" as above.
- "kind": "registration", or "scan" when types are found by looking through an assembly or a list (Scan(...), a loop over types); key and provider are then null.
- "key": the type that can be asked for, as written, without its namespace: "IUserService", "IRepository<User>", "IRepository<>" for typeof(IRepository<>).
- "provider": the class that is built. With one type it is that type. For a factory or an object it is the class the code makes or fetches: X for `sp => new X(...)`, for `sp => sp.GetRequiredService<X>()` and for an object of the class X; null when the code does not say it.
- For AddDbContext<X> key and provider are X (AddDbContext<I, X>: I and X). For AddHttpClient<X> they are X (AddHttpClient<I, X>: I and X). For AddHostedService<X> the key is "IHostedService" and the provider X.
- "lifetime": "singleton", "scoped" or "transient"; "scoped" for AddDbContext, "transient" for AddHttpClient, "singleton" for AddHostedService; null when it is computed.
