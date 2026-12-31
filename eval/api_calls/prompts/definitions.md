WHAT TO LABEL
Every HTTP request that is written in a TypeScript or JavaScript file (.ts .tsx .js .jsx .mjs .cjs .mts .cts) of the whole repository, front end and back end, except files of tests. One label for each CALL SITE: the place where the code says which request it wants.

- A call of fetch, axios, an instance made with axios.create or another HTTP client, with a URL of its own, is a call site.
- When the project has a function of its own that sends the request, such as request(path, method) or api.get(path), the call sites are the calls of that function that say the path. The call inside that function, whose URL is a parameter, is labelled with kind "wrapper".
- A function that is not told a path, such as getUsers(), is no wrapper: the call site is inside it, and the calls of getUsers() are not labelled.
- Not a request: a route that a server registers (app.get("/x", handler)), a link or a navigation, an import, a query key, a database call.

FIELDS
- "file": relative to the root of the repository, with "/".
- "line": the line on which the call expression starts, that is where the name of the called function or object stands (for `const r = await api\n  .get("/x")` the line of `api`).
- "quote": a piece of that line, word for word, at least 6 characters.
- "kind": "call" or "wrapper".
- "method": upper case. GET when none is given to a client whose default it is. null when the code does not say it.
- "path": the path of the URL as the browser asks for it.
  * The base of the client is part of it when it is written in the code, also when it is written in another file (baseURL of axios.create, a constant), also when it is only the fallback of an environment variable (`env.X || "http://localhost:5000/api"` gives the base `/api`). When the base comes only from an environment variable, leave it out.
  * Every variable part is {} : `/users/${id}` is /users/{} and "/a/" + x + ".json" is /a/{}.json .
  * No query string, starts with "/", no "/" at the end.
  * null when the whole URL is a variable that is computed elsewhere, and always for kind "wrapper".
- "host": scheme and host when they are written (also as a fallback), such as "https://api.example.com" or "http://localhost:5000"; else null.

A call that can ask for two different paths or methods, depending on a condition, gets one label for each.
