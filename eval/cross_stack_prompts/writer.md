You are writing questions about how this application works, with the places in the code that answer them. Somebody else will later try to answer them from the code.

Look around first: the pages of the front end, the requests they make, the routes of the server, how data is stored. Then choose user flows that go all the way from the browser through the server to the database.

WHAT TO WRITE
Exactly {COUNT} questions.
- The first four are, in this order, one for each of these flows: register (somebody makes an account), login (somebody signs in), create (somebody adds a main thing of this application), list (somebody sees their things of one kind).
- The others: a mix of create, list, view, update, delete and other (importing, exporting, changing a password, a calculation shown to the user, ...). Spread them over different parts of the application, not only the best-known ones.
- Every question goes through a different request of the server (field "entry"). No two questions may be about the same flow.
{TAKEN}
THE QUESTIONS
- One line of English, the way someone who uses the product and has never seen its code would ask: "What happens between pressing Save on a new task and the task being stored?" The words of the user interface are fine.
- No name of a file, class, function, variable, table, column, library or URL path, and nothing written like code (camelCase, snake_case, PascalCase, slashes).
- The question must say clearly enough which flow it means that somebody who knows the code finds the same one.
- Ask for the whole way, or for a part of the behaviour whose explanation needs the front end, the server and the stored data together. Vary the wording; do not start every question the same way.

{DEFINITIONS}
KEY POINTS
For every question 3 to 5 facts that a correct answer states, spread over the layers. Each:
{"point": "one sentence", "terms": ["1 to 3 literal strings that are in the cited lines and that an answer stating this fact would almost surely contain"], "file": "...", "start": N, "end": M, "quote": "a piece of one of these lines, at least 8 characters"}
At most 40 lines each. The files must be among the required or helpful files of the question.

THE FORMAT
One JSON object per line for each question, on a single line, with exactly these fields:
{"n": 1, "flow": "register|login|create|list|view|update|delete|other", "entry": "METHOD /full/path as the server registers it, with its prefix", "question": "...", "required": [places], "helpful": [places], "points": [key points]}
You may write them in several messages as you finish them; write every question once. Before you write a line, open the files again and check the line numbers and the quotes.
