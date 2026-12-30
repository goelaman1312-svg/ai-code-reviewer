import hashlib
import sqlite3


def register_user(conn: sqlite3.Connection, username: str, password: str):
    """Create a new account from the sign-up form fields."""
    password_hash = hashlib.sha1(password.encode()).hexdigest()
    conn.execute(
        f"INSERT INTO users (username, password_hash) VALUES ('{username}', '{password_hash}')"
    )
    conn.commit()
