"""Which tables a text of SQL uses (S30)."""

import pytest

from coderag.adapters.records import Operation
from coderag.adapters.sql import Gap, Piece, TableUse, read_sql, table_name, tables_of, unescaped

READ, WRITE, DELETE = Operation.READ, Operation.WRITE, Operation.DELETE


def cut(text: str) -> list[Piece | Gap]:
    """The parts of a text in which `<x>` is a gap."""
    parts: list[Piece | Gap] = []
    for piece in text.replace(">", "<").split("<"):
        parts.append(Gap(piece, 1) if len(parts) % 2 else Piece(piece, 1))
    return parts


def shown(use: TableUse) -> str:
    """`read users`, `write <table>`."""
    name = "".join(part if isinstance(part, str) else f"<{part.value}>" for part in use.name)
    return f"{use.operation.value} {name}"


def used(text: str) -> list[str]:
    return [shown(use) for _, use in tables_of([(None, read_sql(cut(text)))])]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("SELECT id FROM users WHERE id = %s", ["read users"]),
        ("SELECT * FROM users u JOIN orders o ON o.user = u.id", ["read users", "read orders"]),
        (
            "SELECT * FROM a, b c, d AS e WHERE f IN (1, 2) ORDER BY g, h",
            ["read a", "read b", "read d"],
        ),
        ("SELECT * FROM (a JOIN b ON a.x = b.x) JOIN c ON c.x = 1", ["read a", "read b", "read c"]),
        ("SELECT * FROM a UNION ALL SELECT * FROM b", ["read a", "read b"]),
        ("SELECT * FROM users WHERE id = 1 FOR UPDATE", ["read users"]),
        ("INSERT INTO t (a, b) VALUES (?, ?)", ["write t"]),
        ("INSERT INTO t (a) SELECT a FROM s", ["write t", "read s"]),
        ("INSERT OR IGNORE INTO kv (k) VALUES (?)", ["write kv"]),
        ("REPLACE INTO kv (k) VALUES (?)", ["write kv"]),
        ("UPDATE t SET a = s.a FROM s WHERE s.id = t.id", ["write t", "read s"]),
        ("UPDATE a SET x = (SELECT max(y) FROM b) WHERE z", ["write a", "read b"]),
        ("DELETE FROM a WHERE id IN (SELECT id FROM b)", ["delete a", "read b"]),
        ("DELETE FROM a USING b WHERE a.id = b.id", ["delete a", "read b"]),
        ("DELETE a FROM a JOIN b ON a.id = b.id", ["delete a", "read b"]),
        ("TRUNCATE TABLE a, b RESTART IDENTITY CASCADE", ["delete a", "delete b"]),
        ("EXPLAIN ANALYZE SELECT * FROM t", ["read t"]),
        ("select id from users", ["read users"]),
        ("select * from users where id = ?", ["read users"]),
        ("insert into users (a) values (?)", ["write users"]),
        ("delete from notes", ["delete notes"]),
    ],
)
def test_the_tables_of_a_statement(text: str, expected: list[str]) -> None:
    assert used(text) == expected


def test_an_upsert_is_one_write() -> None:
    assert used("INSERT INTO t (a) VALUES ($1) ON CONFLICT (a) DO UPDATE SET b = 1") == ["write t"]
    assert used("INSERT INTO t (a) VALUES (1) ON DUPLICATE KEY UPDATE a = VALUES(a)") == ["write t"]
    merge = (
        "MERGE INTO t USING s ON t.id = s.id WHEN MATCHED THEN UPDATE SET a = 1 "
        "WHEN NOT MATCHED THEN INSERT (a) VALUES (1)"
    )
    assert used(merge) == ["write t", "read s"]


def test_a_table_counts_once_for_each_operation_of_a_statement() -> None:
    text = "SELECT * FROM t WHERE id IN (SELECT id FROM t); DELETE FROM t; SELECT 1 FROM t"
    assert used(text) == ["read t", "delete t", "read t"]


def test_the_names_of_with_parts_are_no_tables() -> None:
    parts = "WITH a AS (SELECT * FROM t1), b (x) AS MATERIALIZED (SELECT * FROM a JOIN t2 ON 1=1) "
    assert used(parts + "SELECT * FROM a, b, t3") == ["read t1", "read t2", "read t3"]
    tree = "SELECT id FROM nodes UNION ALL SELECT n.id FROM nodes n JOIN tree ON 1 = 1"
    assert used(f"WITH RECURSIVE tree AS ({tree}) SELECT * FROM tree") == ["read nodes"]
    # Inside its own definition the name is still the table.
    assert used("WITH t AS (SELECT * FROM t WHERE a) SELECT * FROM t") == ["read t"]
    # The parts are in a variable: which names they have is not known.
    assert used("WITH <parts> SELECT * FROM ranked") == []


def test_a_with_part_can_stand_in_another_text() -> None:
    def tables(*texts: tuple[str | None, str]) -> list[str]:
        read = [(function, read_sql(cut(text))) for function, text in texts]
        return [shown(use) for _, use in tables_of(read)]

    part = "WITH recent AS (SELECT * FROM orders)"
    # Two texts of one function are put together, two constants of a module are not.
    assert tables(("f", part), ("f", " SELECT * FROM recent")) == ["read orders"]
    assert tables((None, part), (None, "SELECT * FROM recent")) == ["read orders", "read recent"]
    assert tables((None, part), ("f", "<parts> SELECT * FROM recent")) == ["read orders"]
    assert tables((None, part), ("f", "WITH <x> SELECT * FROM recent, users")) == [
        "read orders",
        "read users",
    ]
    assert tables(("f", part), ("f", "SELECT * FROM public.recent")) == [
        "read orders",
        "read recent",
    ]


def test_functions_that_give_rows_are_no_tables() -> None:
    assert used("SELECT * FROM unnest($1::int[]) AS u(id), users") == ["read users"]
    assert used("SELECT a FROM t x, LATERAL json_each(x.a) y, t2") == ["read t", "read t2"]


def test_from_has_other_meanings() -> None:
    text = "SELECT EXTRACT(EPOCH FROM made), TRIM(BOTH 'x' FROM name) FROM logs"
    assert used(text) == ["read logs"]
    assert used("SELECT * FROM a WHERE x IS DISTINCT FROM y") == ["read a"]
    assert used("SELECT DISTINCT REPLACE(a, 'x', 'y') FROM t") == ["read t"]


def test_statements_that_use_no_rows_are_left_out() -> None:
    trigger = (
        "CREATE TRIGGER x AFTER INSERT ON t BEGIN INSERT INTO log VALUES (1); DELETE FROM y; END"
    )
    assert used(f"CREATE TABLE t (id int); INSERT INTO t VALUES (1); {trigger}; DELETE FROM z") == [
        "write t",
        "delete z",
    ]
    assert used("CREATE VIEW v AS SELECT * FROM t") == []
    assert used("DROP TABLE t") == []


def test_a_name_loses_its_schema_and_quotes() -> None:
    assert used('SELECT * FROM public."Users" u') == ["read Users"]
    assert used("SELECT * FROM `project.data.events` WHERE a") == ["read events"]
    assert used("SELECT * FROM [dbo].[Orders]") == ["read Orders"]
    assert table_name(' public."Users" ') == "Users"
    assert table_name("users") == "users"
    assert table_name("users WHERE id = 1") is None


def test_a_name_can_stand_in_a_gap() -> None:
    assert used("SELECT * FROM <table> WHERE a") == ["read <table>"]
    assert used("UPDATE <table> SET a = 1") == ["write <table>"]
    assert used("INSERT INTO <table> (<columns>) VALUES (<values>)") == ["write <table>"]
    assert used("SELECT * FROM <schema>.users") == ["read users"]
    assert used('SELECT * FROM "<schema>"."<table>"') == ["read <table>"]
    assert used("SELECT * FROM <prefix>_users WHERE a") == ["read <prefix>_users"]
    assert used("SELECT * FROM events_<year> WHERE a") == ["read events_<year>"]
    assert used("SELECT * FROM orders<where>") == ["read orders"]  # the name is whole
    assert used("SELECT * FROM {table} WHERE a") == [
        "read <None>"
    ]  # filled in by a later .format()
    assert used("SELECT COUNT(*) FROM (<query>) AS sub") == []  # a whole query


def test_a_part_of_a_statement_that_is_added_later() -> None:
    assert used(" LEFT JOIN customers c ON c.id = o.customer_id") == ["read customers"]
    assert used(" JOIN orders USING (id)") == ["read orders"]
    assert used(" FROM users WHERE a = 1") == ["read users"]
    assert used("<selected> FROM users WHERE a = 1") == ["read users"]
    assert used("AND EXISTS (SELECT 1 FROM members m WHERE m.id = u.id)") == ["read members"]
    assert used("SET a = s.a FROM s WHERE s.id = t.id") == ["read s"]
    assert used("ranked AS (SELECT * FROM t) SELECT * FROM ranked") == ["read t"]


@pytest.mark.parametrize(
    "text",
    [
        "Select a file from the list",
        "select one from the list",
        "select a file from disk",
        "Select items from cart",
        "Delete from cart",
        "Update the user set",
        "Update users",
        "Join us on Discord",
        "Insert into list",
        "FROM python:3.12-slim\nRUN pip install x",
        "FROM node AS build\nRUN npm ci",
        "FROM: <sender>",
        "FROM <sender>",
        "Use SELECT * FROM users to get all of them",
        "from now on",
        "From: Ann <a>, Bob <b>, Eve",
        "What they talk about, from what they say, the themes, the questions",
        "parts.join(', '); other.join(\", \")",
        "sha256('|'.join([space, *parts]))",
        "",
    ],
)
def test_other_texts_have_no_tables(text: str) -> None:
    assert used(text) == []


def test_values_and_comments_are_not_read() -> None:
    assert used("SELECT 1 FROM a WHERE b = 'it''s FROM c' AND d = (SELECT 1 FROM e)") == [
        "read a",
        "read e",
    ]
    assert used("SELECT 1 -- FROM x\nFROM y /* JOIN z ON 1 */") == ["read y"]
    function = (
        "CREATE FUNCTION f() RETURNS trigger AS $x$ BEGIN DELETE FROM a; END $x$ LANGUAGE sql"
    )
    assert used(function) == []


def test_a_block_runs_at_once() -> None:
    block = """
        DO $$ DECLARE name text; BEGIN
          FOR name IN SELECT c.name FROM pg_class c JOIN pg_namespace n ON n.oid = c.x
          LOOP EXECUTE format('DROP TABLE %I', name); END LOOP;
          IF EXISTS (SELECT 1 FROM a) THEN UPDATE b SET c = 1; END IF;
        END $$;
        DELETE FROM d
    """
    assert used(block) == [
        "read pg_class",
        "read pg_namespace",
        "read a",
        "write b",
        "delete d",
    ]
    lines = [use.line for use in read_sql([Piece(block, 1)]).uses]
    assert lines == [3, 3, 5, 5, 7]


def test_the_line_is_the_one_of_the_name() -> None:
    parts = [
        Piece("\n  SELECT *\n  FROM users u\n", 10),
        Piece("JOIN orders o ON o.id = ", 20),
        Gap("x", 20),
        Piece("\n JOIN ", 21),
        Gap("table", 22),
        Piece(" t USING (id)", 22),
    ]
    assert read_sql(parts).uses == (
        TableUse(READ, ("users",), 12),
        TableUse(READ, ("orders",), 20),
        TableUse(READ, (Gap("table", 22),), 22),
    )


def test_an_escaped_break_is_no_line_of_the_file() -> None:
    text = unescaped(r"SELECT 1 -- \"x\"\nFROM users\tu")
    assert text == 'SELECT 1 -- "x"\rFROM users u'
    assert read_sql([Piece(text, 7)]).uses == (TableUse(READ, ("users",), 7),)
    assert unescaped("a \\\n b") == "a \n b"
