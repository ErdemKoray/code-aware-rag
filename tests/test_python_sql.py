"""The tables in SQL that a Python project writes as text (S30)."""

from coderag.adapters.contract import Project, ReadOptions
from coderag.adapters.python.adapter import PythonAdapter
from coderag.adapters.records import Confidence, DataAccess, Operation


def found(files: dict[str, str]) -> list[DataAccess]:
    adapter = PythonAdapter()
    readings = [
        adapter.read(text.encode(), path, ReadOptions(4_000)) for path, text in files.items()
    ]
    assert not any(isinstance(fact, DataAccess) for reading in readings for fact in reading.facts)
    links = adapter.link(Project(readings))
    return [fact for fact in links.facts if isinstance(fact, DataAccess)]


def tables(source: str) -> list[str]:
    """`3 read users` for each record, with its line."""
    return [
        f"{fact.location.start_line} {fact.operation.value} {fact.collection}"
        for fact in found({"app.py": source})
    ]


def test_a_record_says_what_a_function_does_with_a_table() -> None:
    source = '''def rename(db, user_id, name):
    db.execute("UPDATE users SET name = %s WHERE id = %s", (name, user_id))


class Orders:
    async def all(self):
        return await self.db.fetch("""
            SELECT * FROM public.orders o
            JOIN users u ON u.id = o.user_id
        """)
'''
    write, orders, users = found({"app.py": source})
    assert (write.operation, write.collection, write.owner) == (
        Operation.WRITE,
        "users",
        "app.py::rename",
    )
    assert (write.framework, write.via, write.confidence) == ("sql", "sql", Confidence.MEDIUM)
    assert write.derived_from == ("app.py::rename",)
    assert (orders.collection, orders.location.start_line) == ("orders", 8)
    assert (users.collection, users.location.start_line) == ("users", 9)
    assert orders.owner == users.owner == "app.py::Orders.all"


def test_the_ways_a_text_is_written() -> None:
    source = """
def f(db, where, columns, limit):
    db.execute(
        "SELECT id "  # beside each other
        f"FROM users WHERE {where} "
        r"AND x ~ '\\d'"
    )
    query = "SELECT * FROM orders" + (
        " JOIN items i ON i.order_id = id" if limit else ""
    ) + " WHERE a"
    query += " LEFT JOIN customers c ON c.id = 1"
    db.execute("INSERT INTO logs (%s) VALUES (1)" % columns)
    db.execute("DELETE FROM {} WHERE id = {}".format("sessions", 1))
    db.execute(" ".join(["SELECT *", "FROM", "notes", "WHERE a"]))
    db.execute("SELECT 1\\nFROM a_table\\nWHERE x")
    f"{db.execute('DELETE FROM inner_table')}"
"""
    assert tables(source) == [
        "5 read users",
        "8 read orders",
        "9 read items",
        "11 read customers",
        "12 write logs",
        "13 delete sessions",
        "14 read notes",
        "15 read a_table",
        "16 delete inner_table",
    ]


def test_docstrings_and_sentences_are_no_sql() -> None:
    source = '''"""SELECT * FROM users"""


def f():
    """DELETE FROM users"""
    raise ValueError("Select one from the list", "Update the user set", "join us on monday")
'''
    assert tables(source) == []


def test_a_name_in_a_variable_is_looked_up() -> None:
    names = 'USERS = "users"\n\n\nclass Tables:\n    ORDERS = "shop.orders"\n'
    source = """from names import USERS, Tables

PREFIX = "app"


class Store:
    LOG = "logs"

    def __init__(self, table="events"):
        self.table = table

    def read(self, db, unknown):
        db.execute(f"SELECT * FROM {USERS}")
        db.execute(f"SELECT * FROM {Tables.ORDERS}")
        db.execute(f"SELECT * FROM {PREFIX}_items")
        db.execute(f"DELETE FROM {self.LOG}")
        db.execute(f"DELETE FROM {self.table}")
        db.execute(f"DELETE FROM {unknown}")


def clear(db):
    for table in ("a", "b"):
        db.execute(f"TRUNCATE TABLE {table}")
    return {t: db.execute(f"SELECT 1 FROM {t}") for t in ["c", "d"]}


def count(db, table):
    return db.execute(f"SELECT COUNT(*) FROM {table}")


def counts(db):
    return count(db, "e"), count(db, table="f")


def later(db, rows):
    tables = []
    for row in rows:
        tables.append(row[0])
    for table in tables:
        db.execute(f"DELETE FROM {table}")
"""
    records = found({"names.py": names, "app.py": source})
    assert [(r.operation.value, r.collection, r.owner.partition("::")[2]) for r in records] == [
        ("read", "users", "Store.read"),
        ("read", "orders", "Store.read"),
        ("read", "app_items", "Store.read"),
        ("delete", "logs", "Store.read"),
        ("delete", "events", "Store.read"),
        ("delete", None, "Store.read"),
        ("delete", "a", "clear"),
        ("delete", "b", "clear"),
        ("read", "c", "clear"),
        ("read", "d", "clear"),
        ("read", "e", "count"),
        ("read", "f", "count"),
        ("delete", None, "later"),
    ]
    unknown = [record for record in records if record.collection is None]
    assert {(record.open, record.confidence) for record in unknown} == {
        ("computed", Confidence.LOW)
    }


def test_identifiers_of_psycopg() -> None:
    source = """
def f(cur, table):
    cur.execute(sql.SQL("SELECT {} FROM {}").format(sql.Identifier("id"), sql.Identifier("users")))
    cur.execute(sql.SQL("DELETE FROM {t}").format(t=sql.Identifier("shop", "orders")))
    cur.execute("SELECT * FROM %(t)s" % {"t": AsIs("items")})
"""
    assert tables(source) == ["3 read users", "4 delete orders", "5 read items"]


def test_the_name_of_a_with_part_can_stand_in_another_text() -> None:
    source = """
def report(db, recent):
    query = "WITH ranked AS (SELECT * FROM orders)"
    if recent:
        query += ", late AS (SELECT * FROM ranked JOIN days d ON d.id = 1)"
    return db.execute(query + " SELECT * FROM ranked, late")
"""
    assert tables(source) == ["3 read orders", "5 read days"]


def test_reading_twice_gives_the_same_and_other_files_have_no_notes() -> None:
    adapter = PythonAdapter()
    source = b'def f(db, t):\n    db.execute(f"SELECT * FROM {t}")\n'
    first, second = (adapter.read(source, "app.py", ReadOptions(4_000)) for _ in range(2))
    assert first.notes["sql"] == second.notes["sql"]
    assert "sql" not in adapter.read(b"x = 1\n", "b.py", ReadOptions(4_000)).notes
