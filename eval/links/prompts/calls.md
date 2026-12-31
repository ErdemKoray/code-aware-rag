WHAT TO LABEL
Every HTTP request that is written in a TypeScript or JavaScript file (.ts .tsx .js .jsx .mjs .cjs .mts .cts) of the whole repository, except files of tests, and for each one the ENDPOINT of this repository's server that answers it. One label for each CALL SITE: the place where the code says which request it wants.

- A call of fetch, axios, an instance made with axios.create or another HTTP client, with a URL of its own, is a call site.
- When the project has a function of its own that sends the request, such as request(path, method) or api.get(path), the call sites are the calls of that function that say the path. The call inside that function, whose URL is a parameter, is labelled with kind "wrapper".
- A component that is told the path as a property (<UserForm path="/users" />) is like such a function: the call site is the place that uses the component with the path, and the call inside the component is a "wrapper".
- A function that is not told a path, such as getUsers(), is no wrapper: the call site is inside it, and the calls of getUsers() are not labelled.
- Not a request: a route that a server registers (app.get("/x", handler)), a link, a navigation or window.open, the address of an image, an import, a query key, a database call. EventSource, WebSocket and sendBeacon are not labelled.

FIELDS
- "file": relative to the root of the repository, with "/".
- "line": the line on which the call expression starts, that is where the name of the called function or object stands (for `const r = await api\n  .get("/x")` the line of `api`); for a component the line of its name.
- "quote": a piece of that line, word for word, at least 6 characters.
- "kind": "call" or "wrapper".
- "method": upper case. GET when none is given to a client whose default it is. null when the code does not say it.
- "path": the path of the URL as the browser asks for it.
  * The base of the client is part of it when it is written in the code, also when it is written in another file (baseURL of axios.create, a constant), also when it is only the fallback of an environment variable (`env.X || "http://localhost:5000/api"` gives the base `/api`). When the base comes only from an environment variable, leave it out.
  * Every variable part is {} : `/users/${id}` is /users/{} and "/a/" + x + ".json" is /a/{}.json .
  * No query string, starts with "/", no "/" at the end.
  * null when the whole URL is a variable that is computed elsewhere, and always for kind "wrapper".
- "host": scheme and host when they are written (also as a fallback), such as "https://api.example.com" or "http://localhost:5000"; else null.
- "others": a list, mostly empty. One call site gets ONE label, also when it can ask for different addresses. Then "method", "path" and "host" are those of the browser (when the code has another base for the server, for example with `typeof window`), and otherwise those that are written first (of `a ? x : y` that is x, of a parameter with a default the default). The other addresses are listed here as "METHOD /path". Do not list the same address twice.
- "endpoints": the endpoints in this repository that answer the request, each as {"file": "...", "line": 12}. The line is that of the decorator or attribute with the HTTP method (@router.get("..."), [HttpGet("...")]), or the line on which the name MapGet, MapPost, ... stands. Follow the request the whole way: the proxy or the rewrites of the development server or of a web server that is configured in the repository, the base addresses, the prefixes of routers and groups. It is one endpoint, and more only when the request can go to different addresses. When two endpoints would fit, it is the one the server picks. Empty for a "wrapper" and when no endpoint of this repository answers.
- "why": null when there are endpoints. Else "external" (the request goes to a server whose code is not in this repository), "missing" (it goes to the server of this repository, and no endpoint there has this method and path) or "unknown" (the code does not say what is asked for; always for a "wrapper").
