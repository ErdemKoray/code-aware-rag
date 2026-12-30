THE LAYERS
- ui: what runs in the browser: page, component, form, hook, client of the API.
- api: what receives the request on the server: route, handler, controller, request model, check of the session.
- service: what decides: rules, calculations, use cases, hashing, tokens.
- data: what reads or writes the store or says what is stored: repository, context, entity, query, SQL.

A PLACE
{"layer": "...", "file": "...", "symbol": "...", "start": N, "end": M, "quote": "..."}
- file: relative to the repository root, with "/". Only source files: no tests, no documentation (*.md), no generated files (*.Designer.cs, *ModelSnapshot.cs), no lock files.
- symbol: the name of the function, class, method, component or table that holds these lines, as the code writes it (for a method Class.method or the method's name alone).
- start, end: 1-based, inclusive, at most 60 lines: the core of what this file does in the flow.
- quote: a piece of ONE of these lines, copied character by character, at least 8 characters.
- A file may have one place in each of two layers when it really plays both parts, for example an endpoint that writes to the database itself. Otherwise one place per file.

REQUIRED OR HELPFUL
- required: when the file is taken away, there is a gap between what the user does and what is stored or shown, or a step of it cannot be explained. Usually 3 to 7 files.
- helpful: adds to the answer, but the chain is complete without it. At most 5 files; may be empty.
- Generic parts that every request shares (the start of the application, the general request helper, styles, translations) are helpful at most, unless the question asks about them.
- A file is required or helpful in one question, never both.
- Every question has at least one required place in each of ui, api and data. service only when the flow passes through a file of that kind.
