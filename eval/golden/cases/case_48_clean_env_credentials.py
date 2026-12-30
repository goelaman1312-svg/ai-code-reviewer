import os

import psycopg


def connect():
    """Open a connection to the shop database. All credentials come from the environment."""
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        dbname="shop",
    )
