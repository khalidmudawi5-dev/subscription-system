from portal import db


def first_id(table):
    with db.session() as con:
        row = con.execute(f"SELECT MIN(id) FROM {table}").fetchone()
    return row[0]
