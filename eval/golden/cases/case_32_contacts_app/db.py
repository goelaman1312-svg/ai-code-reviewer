import sqlite3


def add_contact(conn: sqlite3.Connection, name: str, phone: str):
    """Save a contact typed into the form."""
    conn.execute("INSERT INTO contacts (name, phone) VALUES (?, ?)", (name, phone))
    conn.commit()
