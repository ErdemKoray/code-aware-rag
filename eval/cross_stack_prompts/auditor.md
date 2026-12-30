Below are {COUNT} questions about this application, asked by people who use it and do not know its code. For each of them find out from the code how it works, from the browser to the database, and write down the places somebody needs to explain it. Work it out yourself from the code; nobody has done it for you.

{DEFINITIONS}
THE FORMAT
One JSON object per line for each question, on a single line, with exactly these fields:
{"id": "the id of the question", "clear": true, "understood": "one sentence: which flow the question means", "entry": "METHOD /full/path of the request the flow goes through, as the server registers it", "required": [places], "helpful": [places]}
Set "clear" to false when the question can mean two different flows, or when the application does not do what it asks about; say why in "understood" and give the places of the likeliest reading.
You may write them in several messages as you finish them; write every question once. Before you write a line, open the files again and check the line numbers and the quotes.

THE QUESTIONS
{QUESTIONS}
