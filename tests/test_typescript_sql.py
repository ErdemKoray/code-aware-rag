"""The tables in SQL that a TypeScript project writes as text (S30)."""

from coderag.adapters.contract import Project, ReadOptions
from coderag.adapters.records import Confidence, DataAccess, Operation
from coderag.adapters.typescript.adapter import TypeScriptAdapter


def found(files: dict[str, str]) -> list[DataAccess]:
    adapter = TypeScriptAdapter()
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
        for fact in found({"app.ts": source})
    ]


def test_a_record_says_what_a_method_does_with_a_table() -> None:
    source = """import { Pool } from 'pg';

export class PostgresDebtRepository {
  constructor(private readonly pool: Pool) {}

  async save(debt: Debt): Promise<void> {
    await this.pool.query(
      `
      INSERT INTO public.debts (id, name)
      VALUES ($1, $2)
      ON CONFLICT (id) DO UPDATE SET name = $2
      `,
      [debt.id, debt.name],
    );
  }

  async all(): Promise<Debt[]> {
    const query = 'SELECT * FROM debts d JOIN users u ON u.id = d.user_id';
    return (await this.pool.query(query)).rows;
  }
}
"""
    write, debts, users = found({"app.ts": source})
    assert (write.operation, write.collection, write.location.start_line) == (
        Operation.WRITE,
        "debts",
        9,
    )
    assert write.owner == "app.ts::PostgresDebtRepository.save"
    assert (write.framework, write.via, write.confidence) == ("sql", "sql", Confidence.MEDIUM)
    assert write.derived_from == (write.owner,)
    assert [debts.collection, users.collection] == ["debts", "users"]
    assert debts.owner == users.owner == "app.ts::PostgresDebtRepository.all"


def test_the_ways_a_text_is_written() -> None:
    source = """
export async function f(db, where, limit) {
  await db.query('SELECT id ' +
    `FROM users WHERE ${where} ` + "AND a = 'b'");
  let query = "SELECT * FROM orders" + (
    limit ? " JOIN items i ON i.order_id = id" : ""
  ) + " WHERE a";
  query += " LEFT JOIN customers c ON c.id = 1";
  await db.query(["SELECT *", "FROM", "notes", "WHERE a"].join(" "));
  await db.query("SELECT 1\\nFROM a_table\\nWHERE x");
  const rows = await sql`DELETE FROM sessions WHERE id = ${limit}`;
  return `${await db.query('DELETE FROM inner_table')}`;
}
"""
    assert tables(source) == [
        "4 read users",
        "5 read orders",
        "6 read items",
        "8 read customers",
        "9 read notes",
        "10 read a_table",
        "11 delete sessions",
        "12 delete inner_table",
    ]


def test_comments_and_sentences_are_no_sql() -> None:
    source = """
/** The balance being transferred FROM. SELECT * FROM users */
// DELETE FROM users
import { from } from 'select';
export function Picker() {
  return <Menu title="Select one from the list" hint={'Join us on Discord'}>Select from here</Menu>;
}
"""
    assert [f.collection for f in found({"app.tsx": source})] == []


def test_a_name_in_a_variable_is_looked_up() -> None:
    names = "export const USERS = 'users';\nexport const LISTS = ['c', 'd'] as const;\n"
    source = """import { LISTS, USERS } from './names';

class Store {
  private readonly table = 'shop.events';

  async read(db: Db, unknown: string) {
    await db.query(`SELECT * FROM ${USERS}`);
    await db.query(`DELETE FROM ${this.table}`);
    await db.query(`DELETE FROM ${unknown}`);
  }
}

export async function clear(db: Db) {
  const tables = ['a', 'b'];
  for (const table of tables) {
    await db.query(`TRUNCATE TABLE ${table}`);
  }
  await Promise.all(LISTS.map(async (list) => db.query('DELETE FROM app_' + list)));
}
"""
    records = found({"names.ts": names, "app.ts": source})
    assert [(r.operation.value, r.collection, r.owner.partition("::")[2]) for r in records] == [
        ("read", "users", "Store.read"),
        ("delete", "events", "Store.read"),
        ("delete", None, "Store.read"),
        ("delete", "a", "clear"),
        ("delete", "b", "clear"),
        ("delete", "app_c", "clear"),
        ("delete", "app_d", "clear"),
    ]
    assert (records[2].open, records[2].confidence) == ("computed", Confidence.LOW)


def test_reading_twice_gives_the_same_and_other_files_have_no_notes() -> None:
    adapter = TypeScriptAdapter()
    source = b"const f = (db, t) => db.query(`SELECT * FROM ${t}`);\n"
    first, second = (adapter.read(source, "app.ts", ReadOptions(4_000)) for _ in range(2))
    assert first.notes["sql"] == second.notes["sql"]
    assert "sql" not in adapter.read(b"const x = 1;\n", "b.ts", ReadOptions(4_000)).notes
