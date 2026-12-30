import os


def make_backup(name):
    """Create a compressed backup of the data folder. `name` is typed in by the admin user."""
    os.system(f"tar czf /backups/{name}.tar.gz /data")
