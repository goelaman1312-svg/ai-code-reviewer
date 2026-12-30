import sqlite3


def get_user_by_name(conn: sqlite3.Connection, username: str):
    """Look up a user by the username typed into the login form."""
    query = f"SELECT id, username, email FROM users WHERE username = '{username}'"
    cursor = conn.execute(query)
    return cursor.fetchone()
