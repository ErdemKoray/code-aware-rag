Below are places in the front end of this application where it sends a request to a server. For every one of them find the ENDPOINT of the server in this repository that answers it. Work it out yourself from the code; nobody has done it for you.

HOW TO WORK
Read the place and what it uses to see which method and address the browser asks for. Follow the request the whole way: the base address of the client, the proxy or the rewrites of the development server or of a web server that is configured in the repository, the prefixes of routers and groups. Then find the place where the server declares the endpoint with this method and path. When two endpoints would fit, it is the one the server picks.

THE FORMAT
One JSON object per line for each item, on a single line, with exactly these fields:
{"item": 1, "endpoints": [{"file": "...", "line": 12}], "why": null}
- "endpoints": file and line of the endpoint. The line is that of the decorator or attribute with the HTTP method (@router.get("..."), [HttpGet("...")]), or the line on which the name MapGet, MapPost, ... stands. More than one only when this place really can ask for different addresses.
- "why": null when there is an endpoint. Else "external" (the request goes to a server whose code is not in this repository), "missing" (it goes to the server of this repository, and no endpoint there has this method and path) or "unknown" (the place does not say what is asked for, for example because the address is a parameter).
Every item must be answered once. You may write them in several messages. After the last one write one plain sentence that says how many items you answered.

THE ITEMS
{ITEMS}
