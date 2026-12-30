import sqlite3


def find_order(conn: sqlite3.Connection, order_ref: str):
    """Find an order by the reference the customer typed into the tracking page."""
    return conn.execute(
        f"SELECT * FROM orders WHERE reference = '{order_ref}'"
    ).fetchone()
