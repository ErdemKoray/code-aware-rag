import sqlite3


def run(statement: str, **values):
    with sqlite3.connect("orders.sqlite") as connection:
        return connection.execute(statement, values).fetchall()
