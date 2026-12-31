Two people independently labelled the HTTP requests that the code of this application writes. Below are the places where they differ: one of them has no label there, or their labels say different things. You decide by reading the code. You are not told who said what, and neither is right by default.

{DEFINITIONS}
WHAT TO DO
For every item under THE ITEMS open the file, read the place and what it uses, and give the right label or labels. When there should be no label at this place, give an empty list. Look only at these places.

THE FORMAT
One JSON object per line for each item, on a single line, with exactly these fields:
{"item": 1, "labels": [{"file": "...", "line": 12, "quote": "...", "kind": "call", "method": "POST", "path": "/api/users/{}", "host": null}], "reason": "a few words"}
Every item must be answered once.

THE ITEMS
{ITEMS}
