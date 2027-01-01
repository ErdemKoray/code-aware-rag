WHAT TO LABEL
Every table that is used by SQL written as text, in the files listed under THE FILES, and in no other file. You may read other files to understand these. Many of the files have no SQL at all; that is expected.

A text of SQL is a string in the code that is given to the database, also when it is put together from pieces (an f-string or a template, "+", join, lines that are added in an if) and also when it is kept in a constant or handed to a function of the project.

One label for each table and operation of one statement:
- "read": a table named after FROM or JOIN, also in a subquery, in a WITH part, in the SELECT of an INSERT, in the FROM of an UPDATE and in the USING of a DELETE.
- "write": the table of INSERT INTO, UPDATE, MERGE INTO and REPLACE INTO. An INSERT with ON CONFLICT DO UPDATE is one "write".
- "delete": the table of DELETE FROM and TRUNCATE.
- A table that one statement uses twice with the same operation gets one label, at the first place. SELECT ... FOR UPDATE is a "read".
- Not labelled: the names of WITH parts; functions after FROM (unnest(...), generate_series(...), json_each(...)); CREATE, ALTER, DROP, PRAGMA and other statements that do not use rows of a table; SQL in comments and docstrings; queries made by an ORM or a query builder (session.query(User), select(User), db.from("users")).

FIELDS
- "file": relative to the root of the repository, with "/".
- "line": the line on which the name of the table stands (for a variable the line of the variable).
- "quote": a piece of that line, word for word, at least 6 characters.
- "kind": always "sql".
- "operation": "read", "write" or "delete".
- "table": the name of the table without schema and quotes: users for public."users". When the name is a variable or constant, the value it has in the code; null when the code does not say it.
