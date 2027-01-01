WHAT TO LABEL
Every endpoint that the FastAPI applications of this repository serve, in every Python file of the whole repository except files of tests. One label for each HTTP method and whole path.

- An endpoint is a decorator such as @app.get("/x"), @router.post("/x"), @router.api_route("/x", methods=["GET", "POST"]) or @router.websocket("/x"), or a call of add_api_route or add_api_websocket_route.
- Its path is what a client has to ask the server for: the prefix of every include_router and of every mounted application on the way, the prefix of the router itself (APIRouter(prefix="/x")) and the path of the route, in this order. Constants, settings with a default value (`API_PREFIX: str = "/api/v1"`) and loops over routers are followed. What a proxy in front of the server changes does not count.
- A router that is included twice with different prefixes serves its routes at both: one label for each.
- An endpoint on a router that is included nowhere is labelled with kind "unserved"; its path is the prefix of the router and the path of the route.
- Not an endpoint: static files, the pages FastAPI makes itself (/docs, /openapi.json), middleware, exception handlers, servers of other frameworks.

FIELDS
- "file": relative to the root of the repository, with "/".
- "line": the line of the decorator or call on which the name get, post, api_route, ... stands.
- "quote": a piece of that line, word for word, at least 6 characters.
- "kind": "endpoint" or "unserved".
- "method": upper case; "WEBSOCKET" for a websocket. For api_route one label for each method, GET when it names none.
- "path": starts with "/", no "/" at the end ("/" alone for the root). Every variable part is {} whatever its name or type ("/users/{user_id:int}" is /users/{}); a part that takes the rest of the path ({rest:path}) is {**}. null only when the code does not say it.
- "handler": the name of the function that answers.
