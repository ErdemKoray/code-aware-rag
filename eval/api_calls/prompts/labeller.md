Find every HTTP request that the code of this application writes, and label each one. Work it out yourself from the code; nobody has done it for you.

{DEFINITIONS}
HOW TO WORK
First find out how the application sends requests: search for fetch(, axios, XMLHttpRequest, other clients, and for the functions and objects of the project that wrap them. Then search for every use of each of them, file by file, and read each place. Do not leave out a file because it looks like the others: the labels must be complete.

THE FORMAT
One JSON object per line for each label, on a single line, with exactly these fields:
{"file": "...", "line": 12, "quote": "...", "kind": "call", "method": "POST", "path": "/api/users/{}", "host": null}
You may write them in several messages as you finish them; write every label once. After the last one write one plain sentence that says how many labels you gave.
