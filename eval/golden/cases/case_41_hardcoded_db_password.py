import psycopg


def connect():
    """Open a connection to the shop database."""
    return psycopg.connect("host=db.internal user=app password=Tr0ub4dor&3 dbname=shop")
